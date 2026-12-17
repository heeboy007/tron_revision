import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- block histogram(using lag) ---")
    parser.add_argument("-d", "--data", type=Path, help="data parquet contains lagged window information")
    parser.add_argument("-c", "--config", type=Path, help="frozen config path")
    parser.add_argument("-o", "--output", type=Path, help="output path for generated parquet")
    args = parser.parse_args()

    data_path = args.data
    output_path = args.output
    config_path = args.config

    #make parent dir just in case
    create_dir(output_path.parent)

    conf = read_json(config_path)

    menu_candidates = conf["hurisitc_menu_choice"]
    sr, er = conf["hist_range_start_ratio"], conf["hist_range_end_ratio"]

    assert sr < 1.0 and er > 1.0

    df = pd.read_parquet(Path(data_path), engine="pyarrow")

    provider_duration_pair = df[["src", "dur"]].to_numpy(np.int64)

    uk, counts = np.unique(provider_duration_pair, return_counts=True, axis=0)
    
    # We need to stack the 2 columns from uk with the single column 'counts'
    stacked_data = np.hstack((uk, counts[:, None]))

    df_output = pd.DataFrame(stacked_data, columns=['src', 'dur', 'count'])

    # Save the result to the specified output path in Parquet format
    df_output.to_parquet(
        path=output_path,
        compression="zstd",
        engine="pyarrow"
    )
    


    
