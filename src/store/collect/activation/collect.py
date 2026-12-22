"""쌍 표에 나오는 주소가 언제, 누구에 의해 활성화됐는지를 TronGrid 에서 받아 온다.

대상 : --pairs 로 준 e12 parquet 들에서 kind 가 --kinds 에 든 줄의 provider 와 recipient. 이미 받아 둔 주소는 건너뛴다.
       --first-window-only 를 주면 논문의 표가 재는 줄(쌍이 처음 나온 창의 case 와 그 control)만 대상이다.
주소마다 두 번 묻는다 (주소는 --db 의 view address_identity 에서 base58 로 바꾼다):
  1. POST /wallet/getaccount                    -> create_time (계정이 만들어진 시각, ms). 없으면 활성화된 적이 없는 주소다
  2. GET  /v1/accounts/{주소}/transactions       -> create_time 의 60초 전부터, 그 주소로 들어온 거래를 오래된 것부터 20건
     (only_to, order_by=block_timestamp,asc)       그 가운데 첫 TRX 이체 / TRC-10 이체 / 계정 생성 거래를 낸 계정이 활성화 주체다
받은 응답은 {raw}/trongrid.jsonl 에 주소마다 한 줄로 덧붙인다 (key = address_id). 이 파일에는 원문 주소가 들어 있으므로 공개하지 않는다.
활성화 주체를 가려내 address_id 로 바꾸는 일은 build.py 가 한다.

요청이 실패한 주소는 적지 않으므로 다시 돌리면 그 주소만 다시 묻는다. 키는 .env 의 STAGE_0_TRONGRID_API.
무료 키의 한도는 하루 100,000 요청이다: --max-requests 로 이번 실행의 요청 수를 막을 수 있다.
"""
import argparse
import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

TRONGRID = "https://api.trongrid.io"
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BEFORE_CREATE_MS = 60_000

def to_base58(body: bytes) -> str:
    """주소 본체 20바이트 -> base58check 주소 (앞에 0x41, 뒤에 sha256 두 번의 앞 4바이트)."""
    payload = b"\x41" + bytes(body)
    number = int.from_bytes(payload + hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4], "big")
    text = ""
    while number:
        number, remainder = divmod(number, 58)
        text = BASE58[remainder] + text
    return text

def target_addresses(pair_files: list, kinds: list, first_window_only: bool = False) -> list:
    """쌍 표들에서 kind 가 kinds 에 든 줄의 provider 와 recipient (정렬된 고유값).

    first_window_only: 논문의 표가 재는 줄만 고른다. 휴리스틱(파일 이름 e12_{rdh,sdh}_...)마다 창(폴더 이름 w{번호}) 순서로 읽어,
    쌍 (provider, recipient) 이 처음 나온 창의 case 줄과, 그 창에서 그 case 에 뽑힌 control 줄만 남긴다
    (src/paper/make_numbers_two_layer.py 의 pair_numbers 와 같은 고르기). 준 파일들 안에서 처음인지를 보므로,
    개발 창과 확인 창은 따로 실행한다.
    """
    addresses = set()
    by_heuristic = {}
    for file in pair_files:
        by_heuristic.setdefault(Path(file).name.split("_")[1], []).append(Path(file))
    for files in by_heuristic.values():
        seen_pairs = set()
        for file in sorted(files, key=lambda f: int(f.parent.name[1:])):
            table = pd.read_parquet(file, columns=["kind", "case", "provider", "recipient"], engine="pyarrow")
            if first_window_only:
                cases = table[table["kind"] == "case"]
                pairs = list(zip(cases["provider"].tolist(), cases["recipient"].tolist()))
                new_cases = [case for case, pair in zip(cases["case"].tolist(), pairs) if pair not in seen_pairs]
                seen_pairs.update(pairs)
                table = table[table["case"].isin(new_cases)]
            table = table[table["kind"].isin(kinds)]
            addresses.update(table["provider"].tolist())
            addresses.update(table["recipient"].tolist())
    return sorted(int(a) for a in addresses)

def collected_keys(raw_file: Path) -> set:
    """이미 받아 둔 주소의 address_id."""
    if not raw_file.exists():
        return set()
    with open(raw_file, encoding="utf-8") as f:
        return {int(json.loads(line)["key"]) for line in f if line.strip()}

class RateLimit:
    """요청 사이를 1/rate 초 이상 띄우고, 요청 수를 센다. 한도를 넘으면 allow 가 False 를 돌려준다."""
    def __init__(self, rate: float, max_requests: int):
        self.interval, self.max_requests = 1.0 / rate, max_requests
        self.lock, self.next_time, self.n_requests = threading.Lock(), 0.0, 0

    def allow(self) -> bool:
        with self.lock:
            if self.max_requests and self.n_requests >= self.max_requests:
                return False
            self.n_requests += 1
            now = time.monotonic()
            start = max(now, self.next_time)
            self.next_time = start + self.interval
        time.sleep(max(0.0, start - now))
        return True

def request_json(limit: RateLimit, method: str, url: str, timeout: float = 30, **kwargs):
    """JSON 응답을 돌려준다. 한도에 걸렸거나 여섯 번 다시 해도 실패하면 None. timeout 은 요청 하나를 기다리는 초."""
    for attempt in range(7):
        if not limit.allow():
            return None
        try:
            response = requests.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException:
            time.sleep(2 ** attempt)
            continue
        if response.status_code == 200:
            return response.json()
        if response.status_code not in (429, 500, 502, 503, 504):
            return None
        time.sleep(2 ** attempt)
    return None

def fetch_activation(address: str, ask) -> dict | None:
    """주소 하나의 응답을 모은다. ask(method, url, **kwargs) 는 JSON 이나 None(실패)을 돌려준다. 실패하면 None."""
    account = ask("POST", f"{TRONGRID}/wallet/getaccount", json={"address": address, "visible": True})
    if account is None:
        return None
    create_time = account.get("create_time")
    transactions = []
    if create_time:
        listed = ask("GET", f"{TRONGRID}/v1/accounts/{address}/transactions",
                     params={"only_to": "true", "order_by": "block_timestamp,asc", "min_timestamp": int(create_time) - BEFORE_CREATE_MS, "limit": 20})
        if listed is None:
            return None
        transactions = [{"txID": t.get("txID"), "block_timestamp": t.get("block_timestamp"), "blockNumber": t.get("blockNumber"),
                         "ret": (t.get("ret") or [{}])[0].get("contractRet"), "contract": t["raw_data"]["contract"][0]}
                        for t in listed.get("data", [])]
    return {"address": address, "ga_provider": "trongrid", "getaccount": {"create_time": create_time, "address": account.get("address")},
            "transactions": transactions}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- activation records of the addresses in the pair tables (TronGrid) ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the view address_identity (made by src/store/views.py)")
    parser.add_argument("--pairs", type=Path, nargs="+", help="e12 parquets (kind, provider, recipient)")
    parser.add_argument("--kinds", nargs="+", default=["case"], help="kinds of rows whose addresses are collected (case, control_provider, control_recipient)")
    parser.add_argument("--first-window-only", action="store_true",
                        help="only the rows the paper measures: each distinct pair in the first window it appears in (among --pairs), with its controls")
    parser.add_argument("--raw", type=Path, help="directory of the response cache (trongrid.jsonl)")
    parser.add_argument("--rate", type=float, default=12.0, help="requests per second")
    parser.add_argument("--max-requests", type=int, default=0, help="stop asking after this many requests (0: no limit)")
    args = parser.parse_args()

    load_dotenv()
    key = os.environ.get("STAGE_0_TRONGRID_API")
    assert key, ".env 에 STAGE_0_TRONGRID_API 가 없다"
    headers = {"TRON-PRO-API-KEY": key, "Content-Type": "application/json"}

    args.raw.mkdir(parents=True, exist_ok=True)
    raw_file = args.raw / "trongrid.jsonl"
    targets = target_addresses(args.pairs, args.kinds, args.first_window_only)
    done = collected_keys(raw_file)
    todo = [a for a in targets if a not in done]
    print(f"{len(args.pairs)} pair tables, kinds {args.kinds}: {len(targets):,} addresses, already collected {len(targets) - len(todo):,}, to ask {len(todo):,}", flush=True)
    if not todo:
        raise SystemExit(0)

    con = get_duckdb_connection(args.db)
    con.register("todo", pd.DataFrame({"address_id": todo}))
    known = con.execute("SELECT address_id, true_address FROM address_identity JOIN todo USING (address_id)").fetchall()
    con.close()
    address_of = {int(address_id): to_base58(body) for address_id, body in known}
    assert len(address_of) == len(todo), "address_identity 에 없는 address_id 가 있다"

    limit = RateLimit(args.rate, args.max_requests)
    write_lock = threading.Lock()
    n_written = 0

    def ask(method, url, **kwargs):
        return request_json(limit, method, url, headers=headers, **kwargs)

    with open(raw_file, "a", encoding="utf-8") as out:
        def collect_one(address_id: int):
            global n_written
            record = fetch_activation(address_of[address_id], ask)
            if record is None:
                return
            with write_lock:
                out.write(json.dumps({"key": str(address_id), **record}) + "\n")
                n_written += 1
                if n_written % 500 == 0:
                    out.flush()
                    print(f"{time.strftime('%H:%M:%S')} {n_written:,} / {len(todo):,}", flush=True)

        with ThreadPoolExecutor(12) as pool:
            list(pool.map(collect_one, todo))

    left = len(todo) - n_written
    print(f"written {n_written:,}, requests {limit.n_requests:,}, left {left:,}" + (" (run again to ask the rest)" if left else ""), flush=True)
