"""collect.py 가 받아 둔 거래(raw/w{창}.{종류}.jsonl)를 정수 id 의 표로 쓴다: 권한 변경 기록과 계정 생성 기록.

거래의 주소 (hex 42자: 41 + 본체 20바이트) 를 address_id 로 바꾼다.
address_identity 에 없는 주소는 새 id 를 준다 (src/store/append_addresses.py 의 append_missing).
--write 를 주지 않으면 세기만 한다 (새 id 도, 표도 쓰지 않는다).
--windows 의 창이 모두 받아져 있어야 한다 (w{창}.done.json 의 kinds 에 permission 과 account_create).
예전 스테이킹 방식의 위임 (stake1_delegation) 은 옮기지 않는다.

[권한 변경] 성공한 AccountPermissionUpdateContract 를 key 마다 한 줄로 쓴다. 형식은 from_block_scan.py 의 것과 같다.
출력: {permission-output} (account, block, kind, permission_id, key, weight, threshold, operations; account, block, kind, permission_id, key 순)
      저장소의 account_permission 폴더에 둔다 (view account_permission).
      한 계정이 한 블록에서 두 번 바꿨으면 어느 것이 나중인지 알 수 없으므로 멈춘다.

[계정 생성] ret 가 SUCCESS 인 AccountCreateContract: 누가 (owner_address) 어느 계정 (account_address) 을 만들었는가.
출력: {create-output} (block_number, owner_address, account_address, contract_ret; block_number, account_address 순)
      저장소의 account_create 폴더에 둔다 (view account_create; stage 0 의 p10 이 읽는다).
      ret 가 비어 있는 거래 (초기 블록에만 있다) 는 옮기지 않고 수만 센다.
      같은 계정을 만드는 성공한 거래가 둘 이상인 계정은 누가 만들었는지 정할 수 없으므로 옮기지 않고 수만 센다.
      이미 저장소의 account_create 에 있는 계정이 있으면 멈춘다.

원문 주소와 거래 해시는 출력에 넣지 않는다. 출력 파일이 이미 있으면 덮어쓰지 않고 멈춘다.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.store.append_addresses import append_missing

def completed_windows(raw: Path, first: int, last: int) -> list:
    """first ... last 의 창이 모두 받아졌는지 확인하고 창 번호들을 돌려준다."""
    for w in range(first, last + 1):
        done = raw / f"w{w:03d}.done.json"
        assert done.exists(), f"창 {w} 을 아직 받지 않았다"
        kinds = json.loads(done.read_text())["kinds"]
        assert {"permission", "account_create"} <= set(kinds), f"창 {w} 에 받지 않은 종류가 있다: {kinds}"
    return list(range(first, last + 1))

def is_address(text) -> bool:
    """hex 42자이고 41 로 시작하는가 (41 + 본체 20바이트)."""
    return isinstance(text, str) and len(text) == 42 and text[:2] == "41"

def body_hex(address: str) -> str:
    """주소에서 앞의 41 을 뗀 본체, hex 대문자 40자 (DuckDB 의 hex() 와 같은 꼴)."""
    return address[2:].upper()

def key_rows(record: dict) -> list:
    """권한 변경 한 건 -> key 마다 한 줄. account 와 key 는 본체 hex."""
    value = record["value"]
    account = value["owner_address"]
    rows = []
    single = [("owner", 0, value["owner"])]
    if value.get("witness"):
        single.append(("witness", 1, value["witness"]))
    permissions = [(kind, permission_id, permission, None) for kind, permission_id, permission in single]
    permissions += [("active", active.get("id"), active, active.get("operations")) for active in value.get("actives", [])]
    for kind, permission_id, permission, operations in permissions:
        for key in permission["keys"]:
            assert is_address(account) and is_address(key["address"]), "형식이 틀린 주소가 있다"
            rows.append({"account": body_hex(account), "block": record["block"], "kind": kind, "permission_id": permission_id,
                         "key": body_hex(key["address"]), "weight": key["weight"], "threshold": permission["threshold"], "operations": operations})
    return rows

def permission_rows(raw: Path, windows: list) -> pd.DataFrame:
    """성공한 권한 변경 전부를 key 마다 한 줄로. 열 : account, block, kind, permission_id, key, weight, threshold, operations (account, key 는 본체 hex)"""
    rows, updates, n_all = [], set(), 0
    for w in windows:
        with open(raw / f"w{w:03d}.permission.jsonl", encoding="utf-8") as f:
            for line in f:
                record = json.loads(line)
                n_all += 1
                if record["ret"] != "SUCCESS":
                    continue
                update = (record["value"]["owner_address"], record["block"])
                assert update not in updates, "한 계정이 한 블록에서 권한을 두 번 바꿨다 (어느 것이 나중인지 알 수 없다)"
                updates.add(update)
                rows += key_rows(record)
    table = pd.DataFrame(rows, columns=["account", "block", "kind", "permission_id", "key", "weight", "threshold", "operations"])
    print(f"permission: {n_all:,} updates, {len(updates):,} successful, of {table['account'].nunique():,} accounts; {len(table):,} key rows")
    return table

def load_creations(con, raw: Path, windows: list) -> int:
    """계정 생성 거래를 임시 표 created (block, ret, creator, account; 주소는 hex 42자) 로 읽는다. 반환 : 옮길 거래 수 (SUCCESS 이고 계정이 한 번만 나오는 것)"""
    files = [str(raw / f"w{w:03d}.account_create.jsonl") for w in windows if (raw / f"w{w:03d}.account_create.jsonl").stat().st_size > 0]
    con.execute("CREATE OR REPLACE TEMP TABLE created (block BIGINT, ret VARCHAR, creator VARCHAR, account VARCHAR)")
    if files:
        con.execute("""
            INSERT INTO created
            SELECT block, ret, value.owner_address, value.account_address
            FROM read_json(?, format = 'newline_delimited',
                           columns = {block: 'BIGINT', ret: 'VARCHAR', value: 'STRUCT(owner_address VARCHAR, account_address VARCHAR)'})
        """, [files])
    counts = con.execute("SELECT coalesce(ret, '(empty)') AS ret, count(*), min(block), max(block) FROM created GROUP BY 1 ORDER BY 1").fetchall()
    for ret, n, low, high in counts:
        print(f"account_create: ret {ret}: {n:,} transactions, blocks {low:,}..{high:,}")
    # 같은 계정을 만드는 성공한 거래가 둘 이상이면 누가 만들었는지 정할 수 없다. 그런 계정은 옮기지 않는다
    con.execute("""
        CREATE OR REPLACE TEMP TABLE repeated AS
        SELECT account, count(*) AS n, min(block) AS first_block, max(block) AS last_block
        FROM created WHERE ret = 'SUCCESS' GROUP BY account HAVING count(*) > 1
    """)
    n_repeated, n_rows, low, high = con.execute("SELECT count(*), sum(n), min(first_block), max(last_block) FROM repeated").fetchall()[0]
    if n_repeated:
        print(f"account_create: {n_repeated:,} accounts have more than one successful creation ({n_rows:,} transactions, blocks {low:,}..{high:,}): left out")
        con.execute("DELETE FROM created WHERE account IN (SELECT account FROM repeated)")
    n_success, n_accounts, n_bad = con.execute("""
        SELECT count(*), count(DISTINCT account),
               count(*) FILTER (WHERE length(creator) <> 42 OR creator[1:2] <> '41' OR length(account) <> 42 OR account[1:2] <> '41'
                                      OR creator IS NULL OR account IS NULL)
        FROM created WHERE ret = 'SUCCESS'
    """).fetchall()[0]
    assert n_bad == 0, f"형식이 틀린 주소가 {n_bad}개 있다"
    assert n_success == n_accounts
    print(f"account_create: {n_success:,} creations to write")
    return n_success

def write_creations(con, output: Path, n_success: int) -> None:
    """created 의 성공한 거래를 address_id 로 바꿔 쓴다. 임시 표 id_of (true_address, address_id) 를 쓴다."""
    partial = output.with_suffix(".partial")
    con.execute(f"""
        COPY (
            SELECT c.block::INTEGER AS block_number, o.address_id AS owner_address, a.address_id AS account_address, 'SUCCESS' AS contract_ret
            FROM created c
            JOIN id_of o ON o.true_address = unhex(substr(c.creator, 3))
            JOIN id_of a ON a.true_address = unhex(substr(c.account, 3))
            WHERE c.ret = 'SUCCESS'
            ORDER BY block_number, account_address
        ) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)
    """)
    n_file, n_accounts, first, last, n_known = con.execute(f"""
        SELECT count(*), count(DISTINCT account_address), min(block_number), max(block_number),
               count(*) FILTER (WHERE account_address IN (SELECT account_address FROM account_create))
        FROM read_parquet('{partial}')
    """).fetchall()[0]
    assert n_file == n_accounts == n_success, "쓴 파일의 행 수나 계정 수가 다르다"
    assert n_known == 0, f"이미 저장소의 account_create 에 있는 계정이 {n_known}개 있다"
    partial.rename(output)
    print(f"account_create: {n_file:,} creations, blocks {first:,}..{last:,} -> {output}")

def write_permission(con, table: pd.DataFrame, output: Path) -> None:
    """permission_rows 의 표를 address_id 로 바꿔 쓴다. 임시 표 id_of 와, 등록해 둔 permission_hex (hex: 표에 나오는 본체들) 를 쓴다."""
    ids = con.execute("SELECT p.hex, i.address_id FROM permission_hex p JOIN id_of i ON i.true_address = unhex(p.hex)").df()
    id_of = dict(zip(ids["hex"], ids["address_id"]))
    table = table.assign(account=table["account"].map(id_of), key=table["key"].map(id_of))
    assert table["account"].notna().all() and table["key"].notna().all(), "id 를 받지 못한 주소가 있다"
    table = table.astype({"account": "int32", "block": "int32", "permission_id": "Int32", "key": "int32", "weight": "int64", "threshold": "int64"})
    table = table.sort_values(["account", "block", "kind", "permission_id", "key"]).reset_index(drop=True)
    foreign = table[(table["key"] != table["account"]) & (table["kind"] != "witness")]
    print(f"permission: blocks {table['block'].min():,}..{table['block'].max():,}; "
          f"{foreign['account'].nunique():,} accounts list a key other than their own in owner or active ({foreign['key'].nunique():,} such keys)")
    table.to_parquet(output, compression="zstd", engine="pyarrow")
    print(f"permission: {len(table):,} key rows -> {output}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- collected permission updates and account creations -> tables of integer ids ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the views address_identity and account_create (made by src/store/views.py)")
    parser.add_argument("--raw", type=Path, help="directory of the collected transactions")
    parser.add_argument("--windows", type=int, nargs=2, default=[0, 299], help="first and last window (default: 0 299 = blocks 0 .. 59,999,999)")
    parser.add_argument("--address-output", type=Path, help="the address_identity folder of the store (gets a new file if addresses are missing)")
    parser.add_argument("--log", type=Path, help="directory for the record of appended addresses")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("--write", action="store_true", help="append the missing addresses and write the tables (without it: count only)")
    parser.add_argument("--permission-output", type=Path, help="output parquet in the account_permission folder of the store")
    parser.add_argument("--create-output", type=Path, help="output parquet in the account_create folder of the store")
    args = parser.parse_args()

    for output in (args.permission_output, args.create_output):
        assert not output.exists(), f"{output} 가 이미 있다"
    windows = completed_windows(args.raw, *args.windows)
    print(f"windows {windows[0]}..{windows[-1]} ({len(windows)} completed)")

    permission = permission_rows(args.raw, windows)
    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)
    # 다른 질의보다 먼저 등록한다 (다 읽지 않은 결과가 남아 있는 연결에는 등록할 수 없다)
    con.register("permission_hex", pd.DataFrame({"hex": sorted(set(permission["account"]) | set(permission["key"]))}))
    n_success = load_creations(con, args.raw, windows)

    # 두 기록에 나오는 서로 다른 주소 본체
    con.execute("""
        CREATE TEMP TABLE body AS
        SELECT unhex(hex) AS true_address FROM permission_hex
        UNION SELECT unhex(substr(creator, 3)) FROM created WHERE ret = 'SUCCESS'
        UNION SELECT unhex(substr(account, 3)) FROM created WHERE ret = 'SUCCESS'
    """)
    left = append_missing(con, output=args.address_output, log=args.log,
                          source={"source": "permission scan", "raw": str(args.raw), "windows": [windows[0], windows[-1]]}, write=args.write)
    if left or not args.write:
        print("no table written" + ("" if args.write else " (give --write)"))
        raise SystemExit(0)

    con.execute("CREATE TEMP TABLE id_of AS SELECT a.true_address, a.address_id FROM body b JOIN address_identity a ON a.true_address = b.true_address")
    n_body, n_ids = con.execute("SELECT (SELECT count(*) FROM body), (SELECT count(*) FROM id_of)").fetchall()[0]
    assert n_body == n_ids, "id 를 받지 못한 주소가 있다"

    for output in (args.permission_output, args.create_output):
        output.parent.mkdir(parents=True, exist_ok=True)
    write_permission(con, permission, args.permission_output)
    write_creations(con, args.create_output, n_success)
