"""split.py 가 만든 parquet 폴더들과 TRX 이체 폴더(trx_tx, src/store/to_ids.py), USDT 서명자 폴더(usdt_signer), USDT 동결 이벤트 폴더(usdt_blacklist, src/store/collect/blacklist/build.py), 권한 기록 폴더(account_permission)와 계정 생성 기록 폴더(account_create; 둘 다 src/store/collect/permission)를 읽는 view 를 DuckDB 파일 하나에 만든다.

폴더는 여러 곳에 나뉘어 있어도 된다 (예: 자주 쓰는 창은 내장 디스크, 나머지는 SSD). --roots 로 준 곳마다
{root}/{표}/*.parquet 를 찾아 표마다 view 하나로 묶는다. 같은 이름의 파일이 두 곳에 있으면 행이 두 번 읽히므로 멈춘다.
이미 읽고 있는 폴더에 파일을 더하는 것은 그대로 읽힌다. 파일을 다른 곳으로 옮기거나 새 폴더를 쓰게 되면 다시 돌린다
(같은 이름의 파일이 두 곳에 놓이지 않았는지도 그때 확인된다). 만든 파일을 STAGE_0_DUCKDB_PATH 로 지정하면 파이프라인이 tron.db 대신 읽는다.
"""
import argparse
from pathlib import Path

import duckdb

TABLES = ["account_activation", "account_create", "account_permission", "address_identity", "blocks", "resource_tx", "resource_tx_hash", "resource_tx_multisig", "trx_tx", "trx_tx_hash",
          "usdt_blacklist", "usdt_signer", "usdt_signer_hash", "usdt_tx", "usdt_tx_hash"]

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- store: views over the parquet folders ---")
    parser.add_argument("--roots", type=Path, nargs="+", help="directories that hold the table folders")
    parser.add_argument("-o", "--output", type=Path, help="DuckDB file (made if missing; its views are replaced)")
    args = parser.parse_args()

    con = duckdb.connect(str(args.output))
    for table in TABLES:
        files = sorted((file for root in args.roots for file in (root / table).glob("*.parquet")), key=lambda file: file.name)
        seen = {}
        for file in files:
            assert file.name not in seen, f"{table}: {file.name} 이 두 곳에 있다 ({seen[file.name]}, {file})"
            seen[file.name] = file
        if not files:
            con.execute(f"DROP VIEW IF EXISTS {table}")
            print(f"{table}: no files, no view")
            continue
        # 파일이 있는 폴더마다 *.parquet 로 읽는다: 그 폴더에 파일을 더하면 view 를 다시 만들지 않아도 읽힌다
        folders = [(root / table).resolve() for root in args.roots if any((root / table).glob("*.parquet"))]
        listed = ", ".join(f"'{folder}/*.parquet'" for folder in folders)
        con.execute(f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM read_parquet([{listed}])")
        where = ", ".join(f"{root}: {sum(1 for file in files if root in file.parents)}" for root in args.roots)
        print(f"{table}: {len(files)} files ({where})")
    con.close()
