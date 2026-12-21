"""복제본으로 stage 0 을 다시 계산해, tron.db 로 만들어 둔 캐시와 같은지 창별로 비교한다.

stage 0 의 함수들을 복제본 연결로 직접 부른다 (설정 파일이나 기존 캐시는 건드리지 않는다).
stage 0 이 같으면 그 뒤 단계는 입력이 같으므로 결과도 같다.
"""
import argparse
from pathlib import Path

import pandas as pd

from src.util.json_as_config import read_json
from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.st0_p1_cache_duration import cache_window
from src.pipeline.stage_0.sender.st0_p3_cache_usdt import cache_usdt_transfers
from src.pipeline.stage_0.controller.st0_p6_cache_signer import signer_relations, window_delegation_counts
from src.pipeline.stage_0.sponsor.st0_p7_initial_balance import balance_change
from src.pipeline.stage_0.sponsor.st0_p8_cache_standing import balance_change_by_block, standing_pairs

def same(new: pd.DataFrame, cached_path: Path, any_order: bool = False) -> bool:
    """행의 순서와 값이 모두 같은가 (정수 폭 같은 자료형 차이는 보지 않는다).
    any_order = True 이면 행의 순서는 보지 않는다: 질의의 정렬 기준이 같은 행들 사이의 순서는 DB 가 정하지 않기 때문이다."""
    cached = pd.read_parquet(cached_path, engine="pyarrow")
    if list(new.columns) != list(cached.columns) or len(new) != len(cached):
        return False
    if any_order:
        columns = list(new.columns)
        new, cached = new.sort_values(columns), cached.sort_values(columns)
    return all((new[c].to_numpy() == cached[c].to_numpy()).all() for c in new.columns)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica: recompute stage 0 on the replica and compare with the caches ---")
    parser.add_argument("--db", type=Path, help="replica DuckDB file made by load.py")
    parser.add_argument("--windows", type=int, nargs="+", help="windows to compare")
    parser.add_argument("--config", type=str, default="configs/stage_0_dataset/p1_frozen_config.json")
    parser.add_argument("--cache-root", type=Path, default=Path("data/pipeline/stage_0_dataset"))
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    args = parser.parse_args()

    conf = read_json(args.config)
    size, warmup, lag = conf["window_block_size"], conf["warmup_window_block_size"], conf["lag_window_block_size"]
    base_bn = conf["dev_start_window_no"] * size
    con = get_duckdb_connection(args.db, memory_limit="8GB", threads=4, temp_directory=args.temp)

    results = []
    def report(window, name, ok):
        results.append(ok)
        print(f"w{window} {name:28s} {'same' if ok else 'DIFFERENT'}", flush=True)

    initial = balance_change(con, first_bn=None, end_bn=base_bn)
    report("-", "p7_initial_balance", same(initial, args.cache_root / "initial_balance" / "p7_initial_balance.parquet"))

    for w in args.windows:
        cache = args.cache_root / f"w{w}"
        start, end = w * size, (w + 1) * size
        report(w, "p1_dur_cache", same(cache_window(w, con, size, warmup, 0), cache / "p1_dur_cache.parquet"))
        report(w, "p1_dur_cache_lagged", same(cache_window(w, con, size, warmup, lag), cache / "p1_dur_cache_lagged.parquet"))
        report(w, "p3_usdt_transfers", same(cache_usdt_transfers(w, con, size), cache / "p3_usdt_transfers.parquet", any_order=True))   # ORDER BY src, bn 뿐이라 dst 의 순서는 정해져 있지 않다
        report(w, "p6_signer_relations", same(signer_relations(con, first_bn=start - warmup, end_bn=end), cache / "p6_signer_relations.parquet"))
        report(w, "p6_window_delegation_counts", same(window_delegation_counts(con, start_bn=start, end_bn=end), cache / "p6_window_delegation_counts.parquet"))

        since_base = balance_change(con, first_bn=base_bn, end_bn=start)
        at_start = pd.concat([initial, since_base]).groupby(["src", "dst"], as_index=False)["amt"].sum()
        standing = standing_pairs(at_start, balance_change_by_block(con, first_bn=start, end_bn=end))
        report(w, "p8_standing_pairs", same(standing, cache / "p8_standing_pairs.parquet"))

    print(f"{sum(results)} of {len(results)} the same")
    assert all(results), "복제본의 결과가 캐시와 다른 항목이 있다"
