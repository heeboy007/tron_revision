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
        window_no, 
        con,
        window_size: int          = 200_000, 
        warmup_window_blocks: int = 403_200,
        lag_window_blocks: int    = 0
    ):
    """ENERGY delegation graph 가져오기(FIFO paring용) lagged
    """
    assert con is not None

    # with warm-up and horizon matching
    # 14 days, converted to seconds divided by 3 seconds per block, so 14 days amount of blocks.
    start = window_no * window_size - lag_window_blocks
    end = (window_no + 1) * window_size - lag_window_blocks
    c_start = window_no * window_size - warmup_window_blocks - lag_window_blocks
    c_end = (window_no + 1) * window_size

    print(f"[stage_0] Pairing [L] D/U graph of {start} ~ {end} (horizon {c_start} ~ {c_end})")

    ev = filtered_delegation(con, 
            warmup_start=c_start,
            warmup_end=c_end,
            group_start=start,
            group_end=end,
            cutoff=c_end)
    
    d_idx, u_bn, concurrent = pair_fifo_arrays(**ev, start_bn=start, end_bn=end)
    bn = ev["bn"][d_idx]
    dur = np.where(u_bn >= 0, u_bn - bn, -1)

    lagged = pd.DataFrame({
        "src": ev["src"][d_idx], 
        "dst": ev["dst"][d_idx], 
        "amt": ev["amt"][d_idx],
        "bn": bn, 
        "dur": dur,
        "concurrent": concurrent
    })

    del ev, d_idx, u_bn
    assert (lagged["src"] == lagged["dst"]).sum() == 0
    return lagged

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- Pair-duration generator ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-l", "--lagged", action="store_true", help="to generate lagged version")
    parser.add_argument("-c", "--config", type=str, help="frozen config path")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    window_no = args.window
    is_lagged = args.lagged
    output_path = Path(args.output)
    config_path = Path(args.config)

    #make parent dir just incase
    create_dir(output_path.parent)

    alterable_conf = read_json("pipeline/stage_0_dataset/common_alterable_config.json")
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    conf = read_json(config_path)

    #is window_no sane(in the range of dev windows)?
    assert (
            not is_lagged and 
                conf["dev_start_window_no"] <= window_no and window_no <= conf["dev_end_window_no"]
        ) or (
            is_lagged and 
                conf["dev_lag_start_window_no"] <= window_no and window_no <= conf["dev_lag_end_window_no"]
        ), f"window_no {window_no} should stay inbound, conditions suggested is_lagged: {is_lagged}"

    # can be at max settings, it's expected to be run alone
    con = get_duckdb_connection(
        db_path=db_path, 
        memory_limit="2GB",
        threads=2,                    
        temp_directory=db_tmp_path
    )

    df = cache_window(
        window_no, 
        con,
        window_size=conf["window_block_size"],
        warmup_window_blocks=conf["warmup_window_block_size"],
        lag_window_blocks=conf["lag_window_block_size"] if is_lagged else 0
    ).to_parquet(
        path=output_path,
        compression="zstd",
        engine="pyarrow"
    )
