"""collect.py 가 받아 둔 이벤트(raw/*.jsonl)를 정수 id 의 표로 쓴다.

이벤트의 주소 (result 의 '0': 0x + 본체 20바이트) 를 address_id 로 바꾼다.
address_identity 에 없는 주소는 새 id 를 준다 (src/store/append_addresses.py 의 append_missing).
--write 를 주지 않으면 세기만 한다 (표도 쓰지 않는다).
출력: {output} (block, time_ms, event, account, amount; block, account, event 순).
      저장소의 usdt_blacklist 폴더에 all.parquet 로 둔다 (src/store/views.py 의 view usdt_blacklist 가 읽는다).
      event  : added (동결), removed (해제), destroyed (동결된 잔액을 없앰)
      amount : destroyed 일 때만, 없앤 금액 (USDT 의 최소 단위, 10^-6 USDT)
      원문 주소와 거래 해시는 출력에 넣지 않는다.
한 주소의 어느 블록 시점 상태는 그 블록까지의 added / removed 가운데 마지막 것으로 정해진다
(한 주소에 한 블록 안에서 둘이 함께 있으면 순서를 알 수 없으므로 멈춘다).
"""
import argparse
import json
from pathlib import Path

import pandas as pd

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.store.append_addresses import append_missing

EVENTS = {"AddedBlackList": "added", "RemovedBlackList": "removed", "DestroyedBlackFunds": "destroyed"}

def event_rows(raw: Path) -> pd.DataFrame:
    """raw 의 세 파일 -> (block, time_ms, event, body, amount). body 는 주소 본체의 hex 대문자 40자."""
    rows = []
    for name, event in EVENTS.items():
        with open(raw / f"{name}.jsonl", encoding="utf-8") as f:
            for line in f:
                record = json.loads(line)
                assert record["event_name"] == name, f"{name}.jsonl 에 다른 이벤트가 있다"
                address = record["result"]["0"]
                assert len(address) == 42 and address.startswith("0x"), "0x + 20바이트가 아닌 주소가 있다"
                amount = int(record["result"]["1"]) if event == "destroyed" else None
                rows.append({"block": int(record["block_number"]), "time_ms": int(record["block_timestamp"]), "event": event,
                             "body": address[2:].upper(), "amount": amount})
    table = pd.DataFrame(rows, columns=["block", "time_ms", "event", "body", "amount"])
    table["amount"] = table["amount"].astype("Int64")
    state = table[table["event"] != "destroyed"]
    assert not state.duplicated(["body", "block"]).any(), "한 주소에 한 블록 안에서 added / removed 가 둘 이상 있다"
    return table

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- USDT freeze events: collected responses -> table of integer ids ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the view address_identity (made by src/store/views.py)")
    parser.add_argument("--raw", type=Path, help="directory of the collected events")
    parser.add_argument("--address-output", type=Path, help="the address_identity folder of the store (gets a new file if addresses are missing)")
    parser.add_argument("--log", type=Path, help="directory for the record of appended addresses")
    parser.add_argument("--write", action="store_true", help="append the missing addresses and write the table (without it: count only)")
    parser.add_argument("-o", "--output", type=Path, help="output parquet (all.parquet in the usdt_blacklist folder of the store)")
    args = parser.parse_args()

    table = event_rows(args.raw)
    print(f"{len(table):,} events: " + ", ".join(f"{name} {n:,}" for name, n in table["event"].value_counts().items()))
    last = table[table["event"] != "destroyed"].sort_values("block").groupby("body")["event"].last()
    print(f"{table['body'].nunique():,} addresses; {len(last):,} ever frozen, {(last == 'added').sum():,} frozen after the last event")

    con = get_duckdb_connection(args.db)
    con.register("bodies", pd.DataFrame({"hex": sorted(table["body"].unique())}))
    con.execute("CREATE TEMP TABLE body AS SELECT unhex(hex) AS true_address FROM bodies")
    left = append_missing(con, output=args.address_output, log=args.log, source={"source": "blacklist", "raw": str(args.raw)}, write=args.write)
    if left or not args.write:
        print("no table written" + ("" if args.write else " (give --write)"))
        raise SystemExit(0)

    ids = con.execute("SELECT hex(a.true_address) AS hex, a.address_id AS account FROM body b JOIN address_identity a ON a.true_address = b.true_address").df()
    table["account"] = table["body"].map(dict(zip(ids["hex"], ids["account"])))
    assert table["account"].notna().all(), "id 를 받지 못한 주소가 있다"
    table["account"] = table["account"].astype("int32")
    table = table[["block", "time_ms", "event", "account", "amount"]].sort_values(["block", "account", "event"]).reset_index(drop=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(args.output, compression="zstd", engine="pyarrow")
    print(f"{table['account'].nunique():,} accounts -> {args.output}")
