"""블록을 처음부터 훑어, 처음부터 받아야만 온전해지는 세 가지 거래를 모은다.

permission        AccountPermissionUpdateContract. 바뀐 뒤의 권한 전체 (owner, witness, active 들: 어느 key 가 어떤 작업에 서명할 수 있는가) 가 들어 있다.
                  계정의 어느 시점 권한은 그 시점 이전의 마지막 변경으로 정해지고, 변경이 한 번도 없으면 기본값 (자기 key 하나) 이다.
account_create    AccountCreateContract. 누가 어느 계정을 만들었는가.
stake1_delegation 예전 스테이킹 방식의 위임과 회수: receiver_address 가 있는 FreezeBalanceContract / UnfreezeBalanceContract.
                  (받는 계정을 지정하지 않은 것은 자기 자신을 위한 스테이킹이라 남기지 않는다.)

받는 법: TronGrid 의 POST /wallet/getblockbylimitnext 로 100 블록씩 ([startNum, endNum), visible = false 라 주소는 hex).
          응답의 블록 번호가 그 구간과 정확히 같지 않으면 다시 받는다.
저장    : 창(200,000 블록)마다 {raw}/w{창 번호 3자리}.{종류}.jsonl 세 개와 w{창}.done.json.
          jsonl 은 거래마다 한 줄 (block, time_ms, tx_hash, ret, type, value), 블록 순. value 는 거래의 내용 그대로다.
          실패한 거래도 ret 와 함께 남긴다. 창의 모든 구간을 받은 뒤에만 쓰므로, done.json 이 있는 창은 빠진 블록이 없다.
          이 파일들에는 원문 주소가 들어 있으므로 공개하지 않는다 (정수 id 로 바꾸는 일은 build.py 가 한다).
다시 돌리면 세 종류를 모두 받은 창 (done.json 의 kinds) 은 건너뛰고, 그렇지 않은 창은 그 창의 처음부터 다시 받는다.
요청이 끝내 실패하거나 --max-requests 에 걸리면 그 창은 쓰지 않고 멈춘다. 키는 .env 의 STAGE_0_TRONGRID_API.
"""
import argparse
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

from src.store.collect.activation.collect import RateLimit, request_json

TRONGRID = "https://api.trongrid.io"
BLOCKS_PER_REQUEST = 100
# 종류 -> 그 종류로 남기는 거래 유형
KINDS = {"permission": {"AccountPermissionUpdateContract"},
         "account_create": {"AccountCreateContract"},
         "stake1_delegation": {"FreezeBalanceContract", "UnfreezeBalanceContract"}}

def kind_of(contract_type: str, value: dict) -> str | None:
    """이 거래를 어느 종류로 남기는가 (남기지 않으면 None)."""
    for kind, types in KINDS.items():
        if contract_type in types:
            if kind == "stake1_delegation" and not value.get("receiver_address"):
                return None
            return kind
    return None

def kept_transactions(blocks: list, first: int, end: int) -> dict | None:
    """블록 목록에서 남길 거래를 종류별로 뽑는다. 블록 번호가 [first, end) 와 정확히 같지 않으면 None."""
    numbers = sorted(block.get("block_header", {}).get("raw_data", {}).get("number", 0) for block in blocks)      # 블록 0 의 응답에는 number 가 없다
    if numbers != list(range(first, end)):
        return None
    rows = {kind: [] for kind in KINDS}
    for block in blocks:
        header = block["block_header"]["raw_data"]
        for tx in block.get("transactions", []):
            contract = tx["raw_data"]["contract"][0]
            value = contract.get("parameter", {}).get("value", {})
            kind = kind_of(contract.get("type"), value)
            if kind is None:
                continue
            rows[kind].append({"block": header.get("number", 0), "time_ms": header.get("timestamp"), "tx_hash": tx["txID"],
                               "ret": (tx.get("ret") or [{}])[0].get("contractRet"), "type": contract["type"], "value": value})
    return rows

def fetch_kept(first: int, end: int, ask) -> dict | None:
    """[first, end) 의 남길 거래. ask(method, url, **kwargs) 는 JSON 이나 None(실패)을 돌려준다. 세 번 받아도 블록이 맞지 않으면 None."""
    for _ in range(3):
        answer = ask("POST", f"{TRONGRID}/wallet/getblockbylimitnext", json={"startNum": first, "endNum": end, "visible": False})
        if answer is None:
            return None
        rows = kept_transactions(answer.get("block", []), first, end)
        if rows is not None:
            return rows
    return None

def is_done(raw: Path, window: int) -> bool:
    """그 창을 지금의 세 종류로 다 받았는가."""
    path = raw / f"w{window:03d}.done.json"
    return path.exists() and json.loads(path.read_text()).get("kinds") == sorted(KINDS)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- permission updates, account creations and Stake 1.0 delegations of a block range (TronGrid) ---")
    parser.add_argument("--first-block", type=int, default=0, help="first block (a multiple of --window-size)")
    parser.add_argument("--end-block", type=int, help="end block, exclusive (a multiple of --window-size)")
    parser.add_argument("--window-size", type=int, default=200_000, help="blocks per window (one set of output files per window)")
    parser.add_argument("--raw", type=Path, help="output directory")
    parser.add_argument("--rate", type=float, default=10.0, help="requests per second")
    parser.add_argument("--jobs", type=int, default=8, help="requests in flight")
    parser.add_argument("--max-requests", type=int, default=0, help="stop asking after this many requests (0: no limit)")
    args = parser.parse_args()
    assert args.first_block % args.window_size == 0 and args.end_block % args.window_size == 0, "범위는 창의 경계에서 시작하고 끝나야 한다"

    load_dotenv()
    key = os.environ.get("STAGE_0_TRONGRID_API")
    assert key, ".env 에 STAGE_0_TRONGRID_API 가 없다"
    headers = {"TRON-PRO-API-KEY": key, "Content-Type": "application/json"}
    limit = RateLimit(args.rate, args.max_requests)

    def ask(method, url, **kwargs):
        return request_json(limit, method, url, timeout=120, headers=headers, **kwargs)

    args.raw.mkdir(parents=True, exist_ok=True)
    windows = range(args.first_block // args.window_size, args.end_block // args.window_size)
    todo = [w for w in windows if not is_done(args.raw, w)]
    print(f"windows {windows[0]}..{windows[-1]}: {len(windows) - len(todo)} done, {len(todo)} to collect", flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        for w in todo:
            first, end = w * args.window_size, (w + 1) * args.window_size
            chunks = [(start, min(start + BLOCKS_PER_REQUEST, end)) for start in range(first, end, BLOCKS_PER_REQUEST)]
            results = list(pool.map(lambda chunk: fetch_kept(chunk[0], chunk[1], ask), chunks))
            if any(rows is None for rows in results):
                failed = sum(rows is None for rows in results)
                print(f"window {w}: {failed} of {len(chunks)} requests failed or hit the request limit; nothing written for this window. Run again to continue.", flush=True)
                break
            counts = {}
            for kind in KINDS:
                rows = [row for result in results for row in result[kind]]         # 구간 순 = 블록 순
                partial = args.raw / f"w{w:03d}.{kind}.partial"
                with open(partial, "w", encoding="utf-8") as f:
                    for row in rows:
                        f.write(json.dumps(row) + "\n")
                partial.rename(args.raw / f"w{w:03d}.{kind}.jsonl")
                counts[kind] = len(rows)
            done = {"window": w, "first_block": first, "end_block": end, "kinds": sorted(KINDS), "rows": counts, "done_at": time.strftime("%Y-%m-%d %H:%M:%S")}
            (args.raw / f"w{w:03d}.done.json").write_text(json.dumps(done, indent=2))
            print(f"{time.strftime('%H:%M:%S')} window {w} ({first:,}..{end - 1:,}): " + ", ".join(f"{kind} {n:,}" for kind, n in counts.items())
                  + f"; {limit.n_requests:,} requests so far", flush=True)
