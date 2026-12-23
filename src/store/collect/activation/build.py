"""collect.py 가 받아 둔 응답(raw/trongrid.jsonl)에서, 주소마다 누가 언제 활성화했는지를 가려 정수 id 의 표로 쓴다.

주소 하나의 활성화 주체 (activator):
  getaccount 의 create_time (계정이 만들어진 시각, ms) 이 있고,
  그 주소로 들어온 거래 가운데 (오래된 것부터) 처음 나오는, 다음을 모두 만족하는 거래를 낸 계정이다:
    성공한 TransferContract / TransferAssetContract / AccountCreateContract 이고,
    받는 쪽 (to_address, 계정 생성이면 account_address) 이 그 주소이고,
    거래 시각이 create_time 의 앞뒤 60초 안이다.
status : ok          활성화 주체를 찾았다
         no_account  create_time 이 없다 (활성화된 적이 없거나 조회되지 않은 주소)
         no_tx       create_time 은 있으나 위 조건의 거래가 받아 둔 20건 안에 없다

활성화 주체의 주소가 address_identity 에 없으면 새 id 를 준다 (src/store/append_addresses.py 의 append_missing).
--write 를 주지 않으면 세기만 한다 (표도 쓰지 않는다).
출력: {output} (account, activator, block, kind, status; account 순). activator 와 block 은 status 가 ok 일 때만 있다.
      저장소의 account_activation 폴더에 all.parquet 로 둔다 (src/store/views.py 의 view account_activation; stage 0 의 p13 이 읽는다).
      원문 주소는 출력에 넣지 않는다.
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.store.append_addresses import append_missing

KINDS = {"TransferContract": "trx_transfer", "TransferAssetContract": "trc10_transfer", "AccountCreateContract": "account_create"}
AROUND_CREATE_MS = 60_000

def activation_of(record: dict, own_hex: str) -> dict:
    """응답 한 줄에서 활성화 주체를 가린다. own_hex 는 그 주소의 hex (41 + 본체 20바이트).

    반환 : status, 그리고 ok 이면 activator_hex (41 + 본체), block, kind
    """
    account = record["getaccount"] if isinstance(record["getaccount"], dict) else {}
    create_time = account.get("create_time")
    if not create_time:
        return {"status": "no_account"}
    transactions = record["transactions"] if isinstance(record["transactions"], list) else []
    for tx in transactions:
        contract = tx["contract"]
        if contract.get("type") not in KINDS or tx.get("ret") != "SUCCESS":
            continue
        value = contract["parameter"]["value"]
        receiver = value.get("account_address") if contract["type"] == "AccountCreateContract" else value.get("to_address")
        if receiver != own_hex or abs(int(tx["block_timestamp"]) - int(create_time)) > AROUND_CREATE_MS:
            continue
        return {"status": "ok", "activator_hex": value["owner_address"], "block": int(tx["blockNumber"]), "kind": KINDS[contract["type"]]}
    return {"status": "no_tx"}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- activation records: collected responses -> table of integer ids ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the view address_identity (made by src/store/views.py)")
    parser.add_argument("--raw", type=Path, help="directory of the response cache (trongrid.jsonl)")
    parser.add_argument("--address-output", type=Path, help="the address_identity folder of the store (gets a new file if activators are missing)")
    parser.add_argument("--log", type=Path, help="directory for the record of appended addresses")
    parser.add_argument("--write", action="store_true", help="append the missing activators and write the table (without it: count only)")
    parser.add_argument("-o", "--output", type=Path, help="output parquet")
    args = parser.parse_args()

    with open(args.raw / "trongrid.jsonl", encoding="utf-8") as f:
        records = [json.loads(line) for line in f if line.strip()]
    accounts = pd.DataFrame({"account": [int(r["key"]) for r in records]})
    assert accounts["account"].is_unique, "같은 주소의 응답이 두 줄 있다"

    con = get_duckdb_connection(args.db)
    con.register("accounts", accounts)
    own = con.execute("SELECT account, hex(true_address) AS body FROM accounts JOIN address_identity ON address_id = account").df()
    assert len(own) == len(accounts), "address_identity 에 없는 address_id 의 응답이 있다"
    own_hex = dict(zip(own["account"], "41" + own["body"].str.lower()))

    rows = [{"account": int(r["key"]), **activation_of(r, own_hex[int(r["key"])])} for r in records]
    table = pd.DataFrame(rows, columns=["account", "status", "activator_hex", "block", "kind"])
    print(f"{len(table):,} addresses: " + ", ".join(f"{name} {n:,}" for name, n in table["status"].value_counts().items()))
    print("kinds: " + ", ".join(f"{name} {n:,}" for name, n in table["kind"].value_counts().items()))

    # 활성화 주체의 주소 -> address_id (없는 주소는 새 id 를 받는다)
    found = table["activator_hex"].dropna()
    assert (found.str.len() == 42).all() and found.str.startswith("41").all(), "41 로 시작하는 21바이트가 아닌 활성화 주체 주소가 있다"
    bodies = pd.DataFrame({"hex": sorted(found.str[2:].str.upper().unique())})
    con.register("bodies", bodies)
    con.execute("CREATE TEMP TABLE body AS SELECT unhex(hex) AS true_address FROM bodies")
    left = append_missing(con, output=args.address_output, log=args.log, source={"source": "activation", "raw": str(args.raw)}, write=args.write)
    if left or not args.write:
        print("no table written" + ("" if args.write else " (give --write)"))
        raise SystemExit(0)

    ids = con.execute("SELECT hex(a.true_address) AS hex, a.address_id AS activator FROM body b JOIN address_identity a ON a.true_address = b.true_address").df()
    activator_of = dict(zip(ids["hex"], ids["activator"]))
    table["activator"] = table["activator_hex"].str[2:].str.upper().map(activator_of).astype("Int64")
    assert table["activator"].notna().equals(table["status"] == "ok"), "id 를 받지 못한 활성화 주체가 있다"
    table["block"] = table["block"].astype("Int64")
    table = table[["account", "activator", "block", "kind", "status"]].sort_values("account").reset_index(drop=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(args.output, compression="zstd", engine="pyarrow")
    print(f"{table['activator'].nunique():,} activators -> {args.output}")
