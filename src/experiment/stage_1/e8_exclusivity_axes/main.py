import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.otsu import otsu_split

def split_summary(values: np.ndarray, y: np.ndarray, weights=None) -> dict:
    """구간 없는 Otsu 로 values 를 둘로 가른 결과에서 경계와 분리도만 꺼낸다. 값이 한 가지뿐이면 None."""
    if len(np.unique(values)) < 2:
        return {"lower": None, "upper": None, "separability": None, "n": len(values)}
    split = otsu_split(split_by=values, y=y, weights=weights)
    return {"lower": split["lower"], "upper": split["upper"], "separability": split["separability"], "n": len(values)}

def exclusivity_axes(pairs: pd.DataFrame, chi_threshold: float) -> dict:
    """배타성과 관련된 세 축이 각각 둘로 갈리는지를 잰다.

    pairs : e4 (src = 제공자, dst = 수령자, chi_out, chi_in, defined)
      chi_in           : chi 가 정의된 쌍의 chi_in 분포 (쌍 하나가 한 표)
      chi_out          : chi 가 정의된 쌍의 chi_out 분포 (쌍 하나가 한 표)
      recipient_count  : chi_in > chi_threshold 인 쌍만 남겼을 때 제공자가 가진 수령자 수.
                         log(수령자 수)를 제공자 한 표로 / 관계 한 표(가중치 = 수령자 수)로 각각 가른다
    """
    defined = pairs[pairs["defined"]]
    chi_in = defined["chi_in"].to_numpy()
    chi_out = defined["chi_out"].to_numpy()

    exclusive_in = defined[defined["chi_in"] > chi_threshold]
    recipients = exclusive_in.groupby("src").size().to_numpy()
    return {
        "n_defined_pairs": len(defined),
        "n_pairs_chi_in_above_threshold": len(exclusive_in),
        "n_providers_chi_in_above_threshold": len(recipients),
        "chi_in": split_summary(chi_in, chi_in),
        "chi_out": split_summary(chi_out, chi_out),
        "recipient_count_by_provider": split_summary(recipients, np.log(recipients)),
        "recipient_count_by_relation": split_summary(recipients, np.log(recipients), weights=recipients.astype(np.float64)),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e8: do the exclusivity axes split into two groups? ---")
    parser.add_argument("-d", "--data", type=Path, help="e4 parquet: chi by pair (main bucket width)")
    parser.add_argument("-c", "--config", type=Path, help="e4 frozen config (chi_threshold)")
    parser.add_argument("-s", "--summary", type=Path, help="output json")
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as f:
        chi_threshold = json.load(f)["chi_threshold"]

    pairs = pd.read_parquet(args.data, columns=["src", "dst", "chi_out", "chi_in", "defined"], engine="pyarrow")
    summary = {"chi_threshold": chi_threshold, **exclusivity_axes(pairs, chi_threshold)}

    create_dir(args.summary.parent)
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
