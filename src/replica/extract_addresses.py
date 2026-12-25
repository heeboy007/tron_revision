"""복제본(2a)에 나오는 주소 id 의 실제 주소 대응표를 뽑는다 (제한 공개 기록 2b 용).

2a 의 parquet 에 등장하는 모든 주소 id (일곱 표의 주소 열 전부)를 모아 address_identity 와 맞춘다.
출력: address_id, true_address (20바이트 주소 본체), address_id 순.

메모리를 적게 쓰도록 세 단계로 한다 (id 마다 1바이트짜리 표시 배열 하나, 약 2 GB 가 가장 큰 것이다):
  1. 표시   parquet 파일을 하나씩, 주소 열을 하나씩 읽어 나온 id 에 표시한다. --previous 로 준 예전 대응표의 id 도 표시한다.
  2. 거르기 address_identity 를 조금씩 읽어 표시된 id 의 줄만 임시 파일에 쓴다.
  3. 정렬   임시 파일이 이미 address_id 순이면 그대로 쓰고, 아니면 DuckDB 로 정렬해 쓴다.
끝으로 출력 파일을 다시 읽어, 줄 수가 표시된 id 수와 같고 address_id 가 빠짐없이 커지며(= 중복 없음) 주소가 모두 20바이트인지 확인한다.
"""
import argparse
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

# 표, 주소 id 가 든 열들
ADDRESS_COLUMNS = {"resource_tx": ["from_addr", "to_addr", "signer_id"], "resource_tx_multisig": ["signer_id"], "usdt_tx": ["from_addr", "to_addr"],
                   "trx_tx": ["from_addr", "to_addr"], "usdt_signer": ["owner", "signer_id"], "account_create": ["owner_address", "account_address"], "account_permission": ["account", "key"]}
BATCH_ROWS = 2_000_000

def mark(seen: np.ndarray, file: Path, column: str):
    """파일의 한 열에 나온 id 에 표시한다 (NULL 은 건너뛴다)."""
    values = pq.read_table(file, columns=[column]).column(column).drop_null().to_numpy()
    seen[values] = True

def increasing(ids: np.ndarray, last: int) -> bool:
    """last 다음에 ids 가 이어질 때 빠짐없이 커지는가."""
    return len(ids) == 0 or (ids[0] > last and bool((np.diff(ids) > 0).all()))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica 2b: address_id -> real address, for the ids that appear in 2a ---")
    parser.add_argument("--db", type=Path, help="database with the view address_identity (read only)")
    parser.add_argument("-i", "--input", type=Path, help="directory written by extract.py (2a parquet)")
    parser.add_argument("--previous", type=Path, help="mapping made earlier (address_identity.parquet): its ids are kept, so the tables it was made from need not be in --input")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="8GB", help="DuckDB memory limit (used only if the rows have to be sorted)")
    parser.add_argument("-o", "--output", type=Path, help="output parquet")
    args = parser.parse_args()

    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)
    largest = con.execute("SELECT max(address_id) FROM address_identity").fetchone()[0]
    seen = np.zeros(largest + 1, dtype=bool)

    # 1. 표시
    for table, columns in ADDRESS_COLUMNS.items():
        files = sorted((args.input / table).glob("*.parquet"))
        if not files:
            assert args.previous, f"{table}: parquet 파일이 없다 (이 표의 id 가 든 이전 대응표를 --previous 로 준다)"
            print(f"{table}: no files here, its ids come from --previous", flush=True)
            continue
        for file in files:
            for column in columns:
                mark(seen, file, column)
        print(f"{table}: {len(files)} files read, {int(seen.sum()):,} ids so far", flush=True)
    if args.previous:
        mark(seen, args.previous, "address_id")
    n_ids = int(seen.sum())
    print(f"{n_ids:,} ids in 2a", flush=True)

    # 2. 거르기
    args.output.parent.mkdir(parents=True, exist_ok=True)
    unsorted = args.output.with_name(args.output.name + ".unsorted")
    partial = args.output.with_name(args.output.name + ".partial")
    schema = pa.schema([("address_id", pa.int32()), ("true_address", pa.binary())])
    reader = con.execute("SELECT address_id, true_address FROM address_identity").to_arrow_reader(BATCH_ROWS)
    in_order, last, n_rows = True, -1, 0
    with pq.ParquetWriter(unsorted, schema, compression="zstd") as writer:
        for batch in reader:
            ids = batch.column("address_id").to_numpy()
            kept = batch.filter(pa.array(seen[ids]))
            kept_ids = kept.column("address_id").to_numpy()
            in_order = in_order and increasing(kept_ids, last)
            if len(kept_ids):
                last = int(kept_ids[-1])
            n_rows += len(kept_ids)
            writer.write_table(pa.Table.from_batches([kept]).cast(schema))
    print(f"{n_rows:,} rows found in address_identity", flush=True)
    assert n_rows >= n_ids, "2a 에 있는 id 가운데 address_identity 에 없는 것이 있다"
    assert n_rows == n_ids, "address_identity 에 같은 id 가 두 번 있다"

    # 3. 정렬
    if in_order:
        unsorted.rename(partial)
    else:
        print("rows are not in address_id order: sorting", flush=True)
        con.execute(f"COPY (SELECT * FROM read_parquet('{unsorted}') ORDER BY address_id) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)")
        unsorted.unlink()
    con.close()

    # 확인
    last, n_checked = -1, 0
    for batch in pq.ParquetFile(partial).iter_batches(BATCH_ROWS):
        ids = batch.column("address_id").to_numpy()
        assert increasing(ids, last), "출력의 address_id 가 순서대로가 아니거나 같은 id 가 두 번 있다"
        addresses = batch.column("true_address")
        assert addresses.null_count == 0 and pc.all(pc.equal(pc.binary_length(addresses), 20)).as_py(), "20바이트가 아닌 주소가 있다"
        last, n_checked = int(ids[-1]), n_checked + len(ids)
    assert n_checked == n_ids, "출력의 줄 수가 2a 의 id 수와 다르다"
    partial.rename(args.output)
    print(f"-> {args.output}")
