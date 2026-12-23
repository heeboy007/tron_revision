"""USDT 거래의 서명자가 거래를 낸 계정과 다른 경우가 얼마나 되는지 센다 (파일 하나로 먼저 보는 확인용).

입력 : blocks/ 의 .bin.zst 하나
출력 : 화면에 개수만 찍는다. 파일을 쓰지 않고, 주소도 찍지 않는다.
"""
import argparse
import hashlib
from collections import Counter, defaultdict
from pathlib import Path

from src.store.collect.signer.recover import calls_usdt, parse_transaction, records, signer_address

def count_signers(path: Path, every: int) -> dict:
    """USDT 를 직접 부른 거래 가운데 every 번째마다 하나씩 서명자를 복원해 센다."""
    n = Counter()
    owners_by_key = defaultdict(set)     # 남의 거래에 서명한 키 -> 그 키가 서명해 준 계정들

    for _, tx in records(path):
        n["records"] += 1
        parsed = parse_transaction(tx)
        n[f"signatures={min(len(parsed['signatures']), 2)}{'+' if len(parsed['signatures']) >= 2 else ''}"] += 1
        if not calls_usdt(parsed):
            continue
        n["usdt"] += 1
        if parsed["permission_id"] != 0:
            n["usdt, Permission_id != 0"] += 1
        if n["usdt"] % every != 0:
            continue

        n["sampled"] += 1
        digest = hashlib.sha256(parsed["raw_data"]).digest()
        signers = [signer_address(digest, s) for s in parsed["signatures"]]
        if not signers or any(s is None for s in signers):
            n["sampled, not recovered"] += 1
            continue
        others = [s for s in signers if s != parsed["owner"]]
        if not others:
            n["sampled, signed by own key only"] += 1
            continue
        n["sampled, signed by another key"] += 1
        for key in others:
            owners_by_key[key].add(parsed["owner"])

    shared = {key: owners for key, owners in owners_by_key.items() if len(owners) >= 2}
    n["accounts signed by another key"] = len(set().union(*owners_by_key.values())) if owners_by_key else 0
    n["other keys"] = len(owners_by_key)
    n["other keys signing for 2+ accounts"] = len(shared)
    n["accounts under such keys"] = len(set().union(*shared.values())) if shared else 0
    n["largest number of accounts under one key"] = max((len(o) for o in owners_by_key.values()), default=0)
    return dict(n)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- USDT signer check (one file) ---")
    parser.add_argument("path", type=Path, help="blocks/block_<S>_<E>.bin.zst")
    parser.add_argument("--every", type=int, default=10, help="USDT 거래 몇 개마다 하나씩 서명자를 복원할지 (1 이면 전부)")
    args = parser.parse_args()

    for name, value in count_signers(args.path, args.every).items():
        print(f"{name:45s} {value:>14,}")
