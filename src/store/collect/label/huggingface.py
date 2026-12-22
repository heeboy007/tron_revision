import argparse
from pathlib import Path
import pandas as pd

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- get hugging face label data ---")
    parser.add_argument("-o", "--output", type=Path, help="output directory")
    args = parser.parse_args()

    output_path = args.output

    df_1 = pd.read_parquet("hf://datasets/cryptoalert/usdt-blacklist-archive/events.parquet")
    df_1.to_parquet(path=output_path / "events.parquet", compression="zstd", engine="pyarrow")

    df_2 = pd.read_parquet("hf://datasets/cryptoalert/usdt-blacklist-archive/addresses.parquet")
    df_2.to_parquet(path=output_path / "addresses.parquet", compression="zstd", engine="pyarrow")

    df_3 = pd.read_parquet("hf://datasets/cryptoalert/usdt-blacklist-archive/multisig_actions.parquet")
    df_3.to_parquet(path=output_path / "multisig_actions.parquet", compression="zstd", engine="pyarrow")
    