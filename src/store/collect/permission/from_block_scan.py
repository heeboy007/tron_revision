"""블록 스캔 저장소 (블록 60,000,000 ~ 84,999,999) 의 두 표를 저장소의 형식으로 옮긴다: 권한 변경 기록과 계정 생성 기록.
두 표의 주소는 이미 address_id 다. 그대로 쓴다.

[권한 변경] perm_updates 를 key 마다 한 줄인 표로 쓴다.

권한 변경 (AccountPermissionUpdateContract) 은 그 계정의 권한 전체를 새로 쓴다. 그래서 한 계정의 어느 시점 권한은
그 시점 이전의 마지막 변경 하나로 정해진다. 이 범위 안에서 변경한 적이 없는 계정의 권한은 이 표로는 알 수 없다
(기본값인 자기 key 하나이거나, 범위 이전에 정한 것이다).

출력: {permission-output} (account, block, kind, permission_id, key, weight, threshold, operations; account, block, kind, permission_id, key 순)
      kind          : owner / witness / active. witness 는 블록 생산에 서명하는 권한으로, 계정의 거래에 서명하는 권한이 아니다
      permission_id : owner 는 0, witness 는 1. active 는 기록에 id 가 있으면 그 값, 없으면 비워 둔다
      key           : 그 권한에 올라 있는 key 의 주소 (address_id). 자기 자신일 수 있다
      weight, threshold : 그 key 의 가중치와 그 권한의 문턱값 (가중치의 합이 문턱값 이상이어야 서명이 성립한다)
      operations    : active 권한이 허용하는 작업 (hex 64자)
      저장소의 account_permission 폴더에 둔다 (src/store/views.py 의 view account_permission 이 읽는다).

[계정 생성] account_create 의 성공한 AccountCreateContract: 누가 (owner_address) 어느 계정 (account_address) 을 만들었는가.
출력: {create-output} (block_number, owner_address, account_address, contract_ret; block_number, account_address 순)
      저장소의 account_create 폴더에 둔다 (view account_create; stage 0 의 p10 이 읽는다). 거래 해시는 옮기지 않는다.

출력 인자를 준 표만 옮긴다.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

def key_rows(update: dict) -> list:
    """권한 변경 한 건 (account, block, owner_json, witness_json, actives_json) -> key 마다 한 줄."""
    rows = []
    single = [("owner", 0, update["owner_json"])]
    if isinstance(update["witness_json"], str):          # 없으면 None 이나 NaN 이다
        single.append(("witness", 1, update["witness_json"]))
    for kind, permission_id, text in single:
        permission = json.loads(text)
        for key in permission["keys"]:
            rows.append({"account": update["account"], "block": update["block"], "kind": kind, "permission_id": permission_id,
                         "key": key["address"], "weight": key["weight"], "threshold": permission["threshold"], "operations": None})
    for active in json.loads(update["actives_json"]):
        for key in active["keys"]:
            rows.append({"account": update["account"], "block": update["block"], "kind": "active", "permission_id": active.get("id"),
                         "key": key["address"], "weight": key["weight"], "threshold": active["threshold"], "operations": active.get("operations")})
    return rows

def write_account_create(con, output: Path) -> None:
    n_all, n_success, n_accounts = con.execute("""
        SELECT count(*), count(*) FILTER (WHERE contract_ret = 'SUCCESS'), count(DISTINCT account_address) FILTER (WHERE contract_ret = 'SUCCESS') FROM account_create
    """).fetchone()
    assert n_success == n_accounts, "같은 계정이 두 번 만들어졌다"
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_suffix(".partial")
    con.execute(f"""
        COPY (
            SELECT block_number::INTEGER AS block_number, owner_address, account_address, contract_ret::VARCHAR AS contract_ret
            FROM account_create WHERE contract_ret = 'SUCCESS' ORDER BY block_number, account_address
        ) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)
    """)
    n_file, first, last = con.execute(f"SELECT count(*), min(block_number), max(block_number) FROM read_parquet('{partial}')").fetchone()
    assert n_file == n_success, "쓴 파일의 행 수가 다르다"
    partial.rename(output)
    print(f"{n_all:,} account creations, {n_success:,} successful, blocks {first:,}..{last:,}")
    print(f"-> {output}")

def write_permission(con, output: Path) -> None:
    updates = con.execute("""
        SELECT owner_address AS account, block_number AS block, contract_ret, owner_json, witness_json, actives_json
        FROM perm_updates ORDER BY owner_address, block_number
    """).df()
    assert (updates["contract_ret"] == "SUCCESS").all(), "성공하지 않은 권한 변경이 있다"
    assert not updates.duplicated(["account", "block"]).any(), "한 계정이 한 블록에서 권한을 두 번 바꿨다 (어느 것이 나중인지 알 수 없다)"

    table = pd.DataFrame([row for update in updates.to_dict("records") for row in key_rows(update)])
    table = table.astype({"account": "int32", "block": "int32", "permission_id": "Int32", "key": "int32", "weight": "int64", "threshold": "int64"})
    table = table.sort_values(["account", "block", "kind", "permission_id", "key"]).reset_index(drop=True)
    foreign = table[(table["key"] != table["account"]) & (table["kind"] != "witness")]
    print(f"{len(updates):,} updates of {updates['account'].nunique():,} accounts, blocks {updates['block'].min():,}..{updates['block'].max():,}")
    print(f"{len(table):,} key rows; {foreign['account'].nunique():,} accounts list a key other than their own in owner or active ({foreign['key'].nunique():,} such keys)")

    output.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(output, compression="zstd", engine="pyarrow")
    print(f"-> {output}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- block scan store -> permission keys and account creations in the format of the store ---")
    parser.add_argument("--db", type=Path, help="block scan store (DuckDB file with the tables perm_updates and account_create; read only)")
    parser.add_argument("--permission-output", type=Path, help="output parquet in the account_permission folder of the store; omit to skip")
    parser.add_argument("--create-output", type=Path, help="output parquet in the account_create folder of the store; omit to skip")
    args = parser.parse_args()

    con = get_duckdb_connection(args.db)
    if args.permission_output:
        write_permission(con, args.permission_output)
    if args.create_output:
        write_account_create(con, args.create_output)
