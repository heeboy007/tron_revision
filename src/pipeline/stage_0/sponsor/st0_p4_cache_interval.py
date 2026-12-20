import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.db_query import filtered_delegation
from src.pipeline.stage_0.provider.pairing import pair_fifo_arrays
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window

def mark_overlapped(intervals: pd.DataFrame) -> pd.Series:
    """같은 수령자(dst)의 다른 구간과 한 블록이라도 겹치면 True. 구간은 양 끝 블록을 포함한다.

    수령자별로 시작 순으로 세운 뒤 두 가지를 본다:
      - 앞선 구간들 중 가장 늦게 끝나는 것이 내 시작 이후까지 이어지는가
      - 바로 다음 구간이 내가 끝나기 전에 시작하는가
    """
    ordered = intervals.sort_values(["dst", "start_bn", "end_bn"])
    same_dst_as_prev = ordered["dst"].eq(ordered["dst"].shift())
    same_dst_as_next = ordered["dst"].eq(ordered["dst"].shift(-1))

    latest_end_before = ordered.groupby("dst")["end_bn"].cummax().shift().where(same_dst_as_prev)
    next_start = ordered["start_bn"].shift(-1).where(same_dst_as_next)

    overlapped = (ordered["start_bn"] < latest_end_before) | (next_start < ordered["end_bn"])
    return overlapped.reindex(intervals.index)

def cache_intervals(
        window_no,
        con,
        window_size: int          = 200_000,
        warmup_window_blocks: int = 403_200
    ):
    """창과 겹치는 ENERGY 위임 구간을 가져온다 (FIFO pairing).

    warm-up 시작부터 창 끝까지의 위임을 FIFO pairing 하고, 창과 한 블록이라도 겹치는 구간만 남긴다.
    창 끝까지 회수되지 않은 위임은 창의 마지막 블록까지 열려 있는 것으로 본다.
    반환 : src (제공자), dst (수령자), start_bn, end_bn (양 끝 포함), reclaimed,
           overlapped (전체 구간끼리 따진 겹침), overlapped_reclaimed (회수된 구간끼리만 따진 겹침)
    """
    assert con is not None

    start = window_no * window_size
    end = (window_no + 1) * window_size
    c_start = start - warmup_window_blocks
    last = end - 1                                       # 창의 마지막 블록

    print(f"[stage_0] Delegation intervals overlapping {start} ~ {end} (pairing from {c_start})")

    # db_query 는 범위의 양 끝을 포함해서 읽으므로 끝은 last 로 준다
    ev = filtered_delegation(con,
            warmup_start=c_start,
            warmup_end=last,
            group_start=c_start,
            group_end=last,
            cutoff=last)

    d_idx, u_bn, _ = pair_fifo_arrays(**ev, start_bn=c_start, end_bn=end)
    reclaimed = u_bn >= 0

    intervals = pd.DataFrame({
        "src": ev["src"][d_idx],
        "dst": ev["dst"][d_idx],
        "start_bn": ev["bn"][d_idx],
        "end_bn": np.where(reclaimed, u_bn, last),
        "reclaimed": reclaimed
    })
    del ev, d_idx, u_bn

    # 창이 시작하기 전에 끝난 구간은 버린다
    intervals = intervals[intervals["end_bn"] >= start].reset_index(drop=True)

    # 겹침 두 가지: 전체 구간끼리 / 회수된 구간끼리만
    intervals["overlapped"] = mark_overlapped(intervals)
    reclaimed_only = intervals[intervals["reclaimed"]]
    intervals["overlapped_reclaimed"] = False            # 회수가 없는 구간은 엄격한 정의에서 쓰지 않으므로 False 로 둔다
    intervals.loc[reclaimed_only.index, "overlapped_reclaimed"] = mark_overlapped(reclaimed_only)
    return intervals

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- delegation interval cache ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    window_no = args.window
    output_path = Path(args.output)
    config_path = Path(args.config)

    #make parent dir just incase
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    conf = read_json(config_path)

    #is window_no sane(in the range of dev windows)? same window set as the (not lagged) p1 cache
    assert check_if_in_dev_window(
        window_no,
        config=conf
    ), f"window_no {window_no} should stay inbound"

    con = get_duckdb_connection(
        db_path=db_path,
        memory_limit="2GB",
        threads=2,
        temp_directory=db_tmp_path
    )

    cache_intervals(
        window_no,
        con,
        window_size=conf["window_block_size"],
        warmup_window_blocks=conf["warmup_window_block_size"]
    ).to_parquet(
        path=output_path,
        compression="zstd",
        engine="pyarrow"
    )