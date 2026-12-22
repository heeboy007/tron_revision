"""USDT 컨트랙트의 동결 관련 이벤트를 모은다.

AddedBlackList      주소를 동결했다 (그 주소는 USDT 를 보낼 수 없게 된다).
RemovedBlackList    동결을 풀었다.
DestroyedBlackFunds 동결된 주소의 잔액을 없앴다 (주소와 금액).

받는 법: TronGrid 의 GET /v1/contracts/{USDT}/events 를 이벤트 이름별로, 시각 순으로 200 건씩.
          다음 쪽은 앞 쪽 마지막 이벤트의 시각에서 다시 시작하고, 겹쳐 온 이벤트는 (transaction_id, event_index) 로 걸러 낸다.
          한 시각에 한 쪽을 넘는 이벤트가 있어 더 나아갈 수 없으면 실패로 본다.
저장    : {raw}/{이벤트 이름}.jsonl 에 이벤트마다 한 줄 (응답 그대로, 시각 순) 과 {raw}/done.json.
          세 이벤트를 모두 끝까지 받은 뒤에만 쓴다. 다시 돌리면 처음부터 새로 받아 덮어쓴다 (수천 건이다).
          이 파일들에는 원문 주소가 들어 있으므로 공개하지 않는다 (정수 id 로 바꾸는 일은 build.py 가 한다).
키는 .env 의 STAGE_0_TRONGRID_API.
"""
import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv

from src.store.collect.activation.collect import RateLimit, request_json

TRONGRID = "https://api.trongrid.io"
USDT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"            # src/signer/recover.py 의 USDT 와 같은 컨트랙트
EVENTS = ["AddedBlackList", "RemovedBlackList", "DestroyedBlackFunds"]
PAGE = 200

def collect_events(name: str, ask, page_size: int = PAGE) -> list | None:
    """이벤트 name 전부를 시각 순으로. ask(method, url, **kwargs) 는 JSON 이나 None(실패)을 돌려준다. 실패하면 None."""
    events, seen, since = [], set(), 0
    while True:
        answer = ask("GET", f"{TRONGRID}/v1/contracts/{USDT}/events",
                     params={"event_name": name, "only_confirmed": "true", "order_by": "block_timestamp,asc", "min_block_timestamp": since, "limit": page_size})
        if answer is None or not answer.get("success", True):
            return None
        page = answer.get("data", [])
        if any(event.get("event_name") != name for event in page):
            print(f"{name}: the answer holds other events; the event_name filter did not apply", flush=True)
            return None
        new = [event for event in page if (event["transaction_id"], event["event_index"]) not in seen]
        seen.update((event["transaction_id"], event["event_index"]) for event in new)
        events.extend(new)
        if len(page) < page_size:
            return events
        if not new:
            print(f"{name}: more than {page_size} events at one timestamp ({since}); cannot page past it", flush=True)
            return None
        since = page[-1]["block_timestamp"] - 1          # 경계 시각의 이벤트를 다시 받아, 그 시각에 남은 것을 놓치지 않는다

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- freeze events of the USDT contract (TronGrid) ---")
    parser.add_argument("--raw", type=Path, help="output directory")
    parser.add_argument("--rate", type=float, default=5.0, help="requests per second")
    parser.add_argument("--max-requests", type=int, default=0, help="stop asking after this many requests (0: no limit)")
    args = parser.parse_args()

    load_dotenv()
    key = os.environ.get("STAGE_0_TRONGRID_API")
    assert key, ".env 에 STAGE_0_TRONGRID_API 가 없다"
    limit = RateLimit(args.rate, args.max_requests)

    def ask(method, url, **kwargs):
        return request_json(limit, method, url, timeout=60, headers={"TRON-PRO-API-KEY": key}, **kwargs)

    collected = {}
    for name in EVENTS:
        events = collect_events(name, ask)
        if events is None:
            raise SystemExit(f"{name}: a request failed or hit the request limit; nothing written.")
        collected[name] = events
        blocks = [event["block_number"] for event in events]
        fields = sorted({field for event in events for field in event.get("result", {})})
        print(f"{name}: {len(events):,} events, blocks {min(blocks, default=None)}..{max(blocks, default=None)}, result fields {fields}", flush=True)

    args.raw.mkdir(parents=True, exist_ok=True)
    for name, events in collected.items():
        partial = args.raw / f"{name}.partial"
        with open(partial, "w", encoding="utf-8") as f:
            for event in events:
                f.write(json.dumps(event) + "\n")
        partial.rename(args.raw / f"{name}.jsonl")
    done = {"contract": USDT, "rows": {name: len(events) for name, events in collected.items()}, "done_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    (args.raw / "done.json").write_text(json.dumps(done, indent=2))
    print(f"written to {args.raw}; {limit.n_requests:,} requests", flush=True)
