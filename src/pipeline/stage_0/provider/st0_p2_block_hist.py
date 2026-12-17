import argparse
from pathlib import Path

from src.util.json_as_config import read_json

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- block histogram(using lag) ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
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
    
