import argparse
import json
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e6_hubs.main import select_degree_cap

def sender_out_degree(df: pd.DataFrame) -> pd.Series:
    """송신자별 송신 차수 = 그 송신자가 보낸 서로 다른 수취인 수. df : 전송 캐시 (src, dst)."""
    return df.drop_duplicates().groupby("src").size()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e13: sender out-degree cap (the mirror of e6) ---")
    parser.add_argument("-d", "--data", type=Path, help="transfer cache (src, dst, bn) of the window: p3 or p9")
    parser.add_argument("-s", "--summary", type=Path, help="output json: H and records")
    args = parser.parse_args()

    df = pd.read_parquet(args.data, columns=["src", "dst"], engine="pyarrow")
    result = select_degree_cap(sender_out_degree(df).to_numpy())
    summary = {"H": result.pop("cap"), **result, "n_transfers": len(df)}

    create_dir(args.summary.parent)
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(summary)
