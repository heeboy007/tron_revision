"""extract_usdt_signers.py 가 서명자를 복원하지 못한 거래가 왜 실패했는지 센다.

대상 : {parts} 의 done.json 가운데 not_recovered 가 0 이 아닌 블록 파일들
출력 : 화면에 개수만 찍는다. 파일을 쓰지 않고, 주소도 찍지 않는다.

거래 하나의 실패 사유 (서명이 여럿이면 실패한 서명마다 센다):
  no signature      서명이 없다
  length=N          서명이 65바이트보다 짧다
  v=N               65번째 바이트 v 에서 복원 번호(0~3)가 나오지 않는다
  recover error     v 는 맞는데 공개 키 복원이 실패했다
"""
import argparse
import hashlib
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

from src.store.collect.signer.extract_usdt_signers import file_stem
from src.store.collect.signer.recover import calls_usdt, parse_transaction, records, signer_address

def recovery_id(v: int) -> int:
    """recover.signer_address 가 v 를 읽는 방식 그대로."""
    if v < 27:
        v += 27
    if v >= 31:
        v -= 4
    return v - 27

def count_failures(blocks_dir: Path, first_block: int) -> Counter:
    n = Counter()
    for _, tx in records(blocks_dir / f"{file_stem(first_block)}.bin.zst"):
        parsed = parse_transaction(tx)
        if not calls_usdt(parsed):
            continue
        digest = hashlib.sha256(parsed["raw_data"]).digest()
        signatures = parsed["signatures"]
        failed = [s for s in signatures if signer_address(digest, s) is None]
        if signatures and not failed:
            continue

        n["transactions not recovered"] += 1
        n[f"  with {len(signatures)} signature(s)"] += 1
        if not signatures:
            n["reason: no signature"] += 1
        for signature in failed:
            if len(signature) < 65:
                n[f"reason: length={len(signature)}"] += 1
            elif recovery_id(signature[64]) not in (0, 1, 2, 3):
                n[f"reason: v={signature[64]}"] += 1
            else:
                n["reason: recover error"] += 1
    return n

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- USDT signers: why were some transactions not recovered ---")
    parser.add_argument("--blocks", type=Path, help="directory of the block files (block_<S>_<E>.bin.zst)")
    parser.add_argument("--parts", type=Path, help="directory with the done.json files of extract_usdt_signers.py")
    parser.add_argument("--jobs", type=int, default=4, help="number of processes (one block file each)")
    args = parser.parse_args()

    done = [json.loads(file.read_text()) for file in sorted(args.parts.glob("block_*.done.json"))]
    todo = [d["first_block"] for d in done if d["not_recovered"] > 0]
    print(f"{len(todo)} block files with transactions not recovered ({sum(d['not_recovered'] for d in done):,} transactions)", flush=True)

    total = Counter()
    with Pool(args.jobs) as pool:
        for n in pool.starmap(count_failures, [(args.blocks, first) for first in todo]):
            total += n
    for name in sorted(total, key=lambda name: (not name.startswith("transactions"), name.strip())):
        print(f"{name:60s} {total[name]:>10,}")
