"""extract.py 가 만든 parquet 묶음을 DuckDB 파일 하나로 불러온다.

만든 파일을 STAGE_0_DUCKDB_PATH 로 지정하면 파이프라인(main.py)이 tron.db 대신 이 파일을 읽는다.
표와 열의 이름은 tron.db 와 같다 (extract.py 의 설명 참고: 읽지 않는 열은 없고, tx_id 는 블록 안 순번이다).
"""
import argparse
from pathlib import Path

import duckdb

TABLES = ["resource_tx", "resource_tx_multisig", "usdt_tx"]

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica: parquet files -> one DuckDB file ---")
    parser.add_argument("-i", "--input", type=Path, help="directory written by extract.py")
    parser.add_argument("-o", "--output", type=Path, help="DuckDB file to create")
    parser.add_argument("--as-views", action="store_true", help="do not copy the rows: make views that read the parquet files in place (small file, slower queries; the parquet files must stay where they are)")
    args = parser.parse_args()

    assert not args.output.exists(), f"{args.output} 가 이미 있다"
    con = duckdb.connect(str(args.output))
    for table in TABLES:
        files = sorted((args.input / table).glob("*.parquet"))      # 파일 이름 순 = 블록 순
        assert files, f"{table}: parquet 파일이 없다"
        if args.as_views:
            listed = ", ".join(f"'{file.resolve()}'" for file in files)
            con.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet([{listed}])")
        else:
            for i, file in enumerate(files):
                verb = f"CREATE TABLE {table} AS" if i == 0 else f"INSERT INTO {table}"
                con.execute(f"{verb} SELECT * FROM read_parquet('{file}')")
        rows, first, last = con.execute(f"SELECT count(*), min(block_number), max(block_number) FROM {table}").fetchone()
        print(f"{table}: {rows:,} rows, blocks {first} ~ {last}", flush=True)
    con.close()
