"""extract.py 가 만든 parquet 묶음을 DuckDB 파일 하나로 불러온다.

만든 파일을 STAGE_0_DUCKDB_PATH 로 지정하면 파이프라인(main.py)이 tron.db 대신 이 파일을 읽는다.
trx_tx, usdt_signer, account_create, account_permission 폴더가 있으면 같이 불러온다 (파이프라인은 이 표들도 같은 파일에서 읽는다).
표와 열의 이름은 tron.db 와 같다 (extract.py 의 설명 참고: 읽지 않는 열은 없고, tx_id 는 블록 안 순번이다).
"""
import argparse
from pathlib import Path

import duckdb

TABLES = ["resource_tx", "resource_tx_multisig", "usdt_tx"]
FURTHER_TABLES = ["trx_tx", "usdt_signer", "account_create", "account_permission"]      # 추가 온체인 기록 (p9, p11, p10, p12 가 읽는다). 폴더가 있는 것만 불러온다

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica: parquet files -> one DuckDB file ---")
    parser.add_argument("-i", "--input", type=Path, nargs="+", help="directory written by extract.py (several: each table is read from the first directory that has its folder)")
    parser.add_argument("-o", "--output", type=Path, help="DuckDB file to create")
    parser.add_argument("--tables", nargs="+", help="load only these tables (default: the three main tables, and the further tables whose folders exist)")
    parser.add_argument("--as-views", action="store_true", help="do not copy the rows: make views that read the parquet files in place (small file, slower queries; the parquet files must stay where they are)")
    args = parser.parse_args()

    assert not args.output.exists(), f"{args.output} 가 이미 있다"
    con = duckdb.connect(str(args.output))
    for table in args.tables or TABLES + FURTHER_TABLES:
        files = next((found for root in args.input if (found := sorted((root / table).glob("*.parquet")))), [])      # 파일 이름 순 = 블록 순
        if not files and table in FURTHER_TABLES and not args.tables:
            print(f"{table}: no files, skipped", flush=True)
            continue
        assert files, f"{table}: parquet 파일이 없다"
        if args.as_views:
            listed = ", ".join(f"'{file.resolve()}'" for file in files)
            con.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet([{listed}])")
        else:
            for i, file in enumerate(files):
                verb = f"CREATE TABLE {table} AS" if i == 0 else f"INSERT INTO {table}"
                con.execute(f"{verb} SELECT * FROM read_parquet('{file}')")
        block = "block" if table == "account_permission" else "block_number"
        rows, first, last = con.execute(f"SELECT count(*), min({block}), max({block}) FROM {table}").fetchone()
        print(f"{table}: {rows:,} rows, blocks {first} ~ {last}", flush=True)
    con.close()
