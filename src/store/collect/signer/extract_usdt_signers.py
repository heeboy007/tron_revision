"""블록 파일에서, USDT 컨트랙트를 직접 부른 거래 가운데 거래를 낸 계정이 아닌 키가 서명한 거래의 서명자를 뽑는다.

입력 : {blocks}/block_{첫 블록, 12자리}_{끝 블록, 12자리}.bin.zst (10만 블록마다 파일 하나)
출력 : {parts}/block_{첫 블록}_{끝 블록}.parquet    서명자마다 한 줄. 주소는 아직 21바이트 원문이다
           block_number, tx_hash, owner, signer_idx (1부터), signer, n_signers, permission_id
       {parts}/block_{첫 블록}_{끝 블록}.done.json  그 파일에서 센 수와 걸린 시간 (주소는 적지 않는다)
자기 키로만 서명한 거래는 적지 않는다. 다른 키가 낀 거래는 서명자 전원(자기 키 포함)을 적는다.
원문 주소가 든 parquet 은 중간 산출물이다: src/signer/to_ids.py 가 address_id 로 바꿔 저장소에 넣고 지운다.
done.json 은 남는다. 그것이 있는 파일은 건너뛰므로, 창 범위를 넓혀 다시 돌리면 새 파일만 처리한다.
"""
import argparse
import hashlib
import json
import time
from multiprocessing import Pool
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from src.store.collect.signer.recover import calls_usdt, parse_transaction, records, signer_address

WINDOW_BLOCKS = 200_000
FILE_BLOCKS = 100_000

SCHEMA = pa.schema([
    ("block_number", pa.int32()), ("tx_hash", pa.binary()), ("owner", pa.binary()),
    ("signer_idx", pa.int8()), ("signer", pa.binary()), ("n_signers", pa.int8()), ("permission_id", pa.int32()),
])

def file_stem(first_block: int) -> str:
    return f"block_{first_block:012d}_{first_block + FILE_BLOCKS:012d}"

def first_blocks(first_window: int, last_window: int) -> list[int]:
    """창 first_window ~ last_window 를 덮는 블록 파일들의 첫 블록."""
    return list(range(first_window * WINDOW_BLOCKS, (last_window + 1) * WINDOW_BLOCKS, FILE_BLOCKS))

def extract_file(blocks_dir: Path, parts_dir: Path, first_block: int) -> dict:
    """블록 파일 하나를 처리해 parquet 과 done.json 을 쓴다. 센 수를 돌려준다."""
    started = time.time()
    stem = file_stem(first_block)
    columns = {name: [] for name in SCHEMA.names}
    n = {"records": 0, "usdt": 0, "own_key_only": 0, "another_key": 0, "not_recovered": 0}

    for block_number, tx in records(blocks_dir / f"{stem}.bin.zst"):
        assert first_block <= block_number < first_block + FILE_BLOCKS, f"{stem}: 블록 {block_number} 이 파일 범위 밖이다"
        n["records"] += 1
        parsed = parse_transaction(tx)
        if not calls_usdt(parsed):
            continue
        n["usdt"] += 1
        tx_hash = hashlib.sha256(parsed["raw_data"]).digest()
        signers = [signer_address(tx_hash, signature) for signature in parsed["signatures"]]
        if not signers or any(signer is None for signer in signers):
            n["not_recovered"] += 1
            continue
        if all(signer == parsed["owner"] for signer in signers):
            n["own_key_only"] += 1
            continue
        n["another_key"] += 1
        for index, signer in enumerate(signers, start=1):
            columns["block_number"].append(block_number)
            columns["tx_hash"].append(tx_hash)
            columns["owner"].append(parsed["owner"])
            columns["signer_idx"].append(index)
            columns["signer"].append(signer)
            columns["n_signers"].append(len(signers))
            columns["permission_id"].append(parsed["permission_id"])

    out = parts_dir / f"{stem}.parquet"
    partial = out.with_name(out.name + ".partial")
    pq.write_table(pa.table(columns, schema=SCHEMA), partial, compression="zstd")
    partial.rename(out)
    done = {"first_block": first_block, "end_block": first_block + FILE_BLOCKS, **n, "rows": len(columns["signer"]), "seconds": round(time.time() - started)}
    (parts_dir / f"{stem}.done.json").write_text(json.dumps(done, indent=2))
    return done

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- USDT signers: block files -> raw parts ---")
    parser.add_argument("--blocks", type=Path, help="directory of the block files (block_<S>_<E>.bin.zst)")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window")
    parser.add_argument("--parts", type=Path, help="directory for the parts and their done.json")
    parser.add_argument("--jobs", type=int, default=4, help="number of processes (one block file each)")
    args = parser.parse_args()

    args.parts.mkdir(parents=True, exist_ok=True)
    wanted = first_blocks(*args.windows)
    absent = [first for first in wanted if not (args.blocks / f"{file_stem(first)}.bin.zst").exists()]
    assert not absent, f"블록 파일이 없다: {[file_stem(first) for first in absent[:5]]} 등 {len(absent)}개"
    todo = [first for first in wanted if not (args.parts / f"{file_stem(first)}.done.json").exists()]
    print(f"windows {args.windows[0]}..{args.windows[1]}: {len(wanted)} block files, already done {len(wanted) - len(todo)}, to do {len(todo)}", flush=True)

    with Pool(args.jobs) as pool:
        jobs = [pool.apply_async(extract_file, (args.blocks, args.parts, first)) for first in todo]
        for job in jobs:
            done = job.get()
            print(f"{file_stem(done['first_block'])}: usdt {done['usdt']:,}, another key {done['another_key']:,}, "
                  f"not recovered {done['not_recovered']:,}, rows {done['rows']:,}, {done['seconds']}s", flush=True)
