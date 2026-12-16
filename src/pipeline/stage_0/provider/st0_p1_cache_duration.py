import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.db_query import filtered_delegation
from src.pipeline.stage_0.provider.pairing import pair_fifo_arrays

def cache_window(
        window, 
        con,
        window_size: int        = 200_000, 
        warmup_window_blocks: int = 403_200
    ):
    """
    ENERGY delegation graph 가져오기(FIFO paring용)
    """
    assert con != None

    # with warm-up and horizon matching
    # 14 days, converted to seconds divided by 3 seconds per block, so 14 days amount of blocks.
    start = window * window_size
    end = start + window_size
    c_start = start - warmup_window_blocks
    c_end = end

    print(f"[stage_0] Pairing D/U graph of {start} ~ {end} (horizon {c_start} ~ {c_end})")

    ev = filtered_delegation(con, 
        warmup_start=c_start,
        warmup_end=c_end,
        group_start=start,
        group_end=end,
        cutoff=end)

    d_idx, u_bn, concurrent = pair_fifo_arrays(**ev, start_bn=start, end_bn=end)
    bn = ev["bn"][d_idx]
    dur = np.where(u_bn >= 0, u_bn - bn, -1)

    paired = pd.DataFrame({
        "src": ev["src"][d_idx], 
        "dst": ev["dst"][d_idx], 
        "amt": ev["amt"][d_idx],
        "bn": bn,
        "dur": dur,
        "concurrent": concurrent
    })

    del ev, d_idx, u_bn
    assert (paired["src"] == paired["dst"]).sum() == 0

    return paired

def cache_window_lagged(
        window, 
        con,
        window_size: int          = 200_000, 
        warmup_window_blocks: int = 432_000,
        lag_window_blocks: int    = 432_000
    ):
    """ENERGY delegation graph 가져오기(FIFO paring용)
    limit_lookahead: 이것을 활용하면 창 이후의 delegation, undelegation정보를 가져오지 않음. review받은 옵션중 하나이지 유의할 것.
    warmup_open: 이걸하면 
    """
    assert con != None

    # with warm-up and horizon matching
    # 14 days, converted to seconds divided by 3 seconds per block, so 14 days amount of blocks.
    start = window * window_size
    end = start + window_size
    c_start = start - warmup_window_blocks
    c_end = end

    start   -= lag_window_blocks
    end     -= lag_window_blocks
    c_start -= lag_window_blocks

    print(f"[stage_0] Pairing [L] D/U graph of {start} ~ {end} (horizon {c_start} ~ {c_end})")

    ev = filtered_delegation(con, 
            warmup_start=c_start,
            warmup_end=c_end,
            group_start=start,
            group_end=end,
            cutoff=end)
    
    d_idx, u_bn, concurrent = pair_fifo_arrays(**ev, start_bn=c_start, end_bn=start - 1)
    undelegate_timing_keep = u_bn >= start
    bn = ev["bn"][d_idx][undelegate_timing_keep]
    u_bn = u_bn[undelegate_timing_keep]
    dur = np.where(u_bn >= 0, (u_bn - bn).astype(np.int32), -1)
    warmup = pd.DataFrame({
        "src": ev["src"][d_idx][undelegate_timing_keep], 
        "dst": ev["dst"][d_idx][undelegate_timing_keep], 
        "amt": ev["amt"][d_idx][undelegate_timing_keep],
        "bn": bn, 
        "dur": dur,
        "concurrent": concurrent[undelegate_timing_keep]
    })

    del ev, d_idx, u_bn
    assert (warmup["src"] == warmup["dst"]).sum() == 0
    return warmup

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- Pair-duration generator ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-l", "--lagged", action="store_true", help="to generate lagged version")
    args = parser.parse_args()

    window_no = args.window
    is_lagged = args.lagged

    alterable_conf = read_json("pipeline/stage_0_dataset/common_alterable_config.json")
    conf = read_json("pipeline/stage_0_dataset/p1_frozen_config.json")

    #is window_no sane(in the range of dev windows)?
    assert (
            not is_lagged and 
                conf["dev_start_window_no"] <= window_no and window_no <= conf["dev_end_window_no"]
        ) or (
            is_lagged and 
                conf["dev_lag_start_window_no"] <= window_no and window_no <= conf["dev_lag_end_window_no"]
        ), f"window_no {window_no} should stay inbound, conditions suggested is_lagged: {is_lagged}"

    output_path = Path(alterable_conf["pipeline"]) / 'stage_0_dataset'
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    # can be at max settings, it's expected to be run alone
    con = get_duckdb_connection(
        db_path=db_path, 
        memory_limit="1GB",
        threads=1,                    
        temp_directory=db_tmp_path
    )
    create_dir(output_path / f'w{window_no}')

    if is_lagged:
        lagged_path = output_path / f'w{window_no}' / 'p1_dur_cache_lagged.parquet'

        df = cache_window_lagged(
            window_no, 
            con,
            window_size=conf["window_block_size"],
            warmup_window_blocks=conf["warmup_window_block_size"],
            lag_window_blocks=conf["lag_window_block_size"]
        ).to_parquet(
            path=lagged_path,
            compression="zstd",
            engine="pyarrow"
        )
    else:
        normal_path = output_path / f'w{window_no}' / 'p1_dur_cache.parquet'

        df = cache_window(
            window_no, 
            con,
            window_size=conf["window_block_size"],
            warmup_window_blocks=conf["warmup_window_block_size"]
        ).to_parquet(
            path=normal_path,
            compression="zstd",
            engine="pyarrow"
        )