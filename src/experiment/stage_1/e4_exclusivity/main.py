import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

# ---------------------------------------------------------------- 1. 배타성 chi

def exclusivity_by_pair(df: pd.DataFrame, window_start: int, bucket_width: int,
                        chi_decimals: int, min_buckets: int) -> pd.DataFrame:
    """쌍 (src, dst) 마다 chi_out, chi_in, chi 를 계산한다.

    df : 그 창의 위임 (src, dst, bn). 창 시작부터 bucket_width 블록씩 시간 구간을 나눈다.
    chi_out = src 가 활동한 구간들에 대해 (그 구간의 src->dst 건수 / 그 구간의 src 건수) 의 평균
    chi_in  = dst 가 활동한 구간들에 대해 (그 구간의 src->dst 건수 / 그 구간의 dst 건수) 의 평균
    src->dst 위임이 없는 구간은 0 으로 평균에 들어간다.
    반환 : src, dst, n_delegations, n_buckets, chi_out, chi_in, chi, defined
           defined = src->dst 위임이 서로 다른 구간 min_buckets 개 이상에 있음
    """
    bucket = (df["bn"] - window_start) // bucket_width
    events = pd.DataFrame({"src": df["src"].to_numpy(), "dst": df["dst"].to_numpy(), "bucket": bucket.to_numpy()})

    # 구간별 건수: 쌍, 제공자, 수령자
    per_pair = events.groupby(["src", "dst", "bucket"], as_index=False).size().rename(columns={"size": "n_pair"})
    per_src = events.groupby(["src", "bucket"], as_index=False).size().rename(columns={"size": "n_src"})
    per_dst = events.groupby(["dst", "bucket"], as_index=False).size().rename(columns={"size": "n_dst"})

    per_pair = per_pair.merge(per_src, on=["src", "bucket"]).merge(per_dst, on=["dst", "bucket"])
    per_pair["share_out"] = per_pair["n_pair"] / per_pair["n_src"]
    per_pair["share_in"] = per_pair["n_pair"] / per_pair["n_dst"]

    pairs = per_pair.groupby(["src", "dst"], as_index=False).agg(
        n_delegations=("n_pair", "sum"),
        n_buckets=("bucket", "size"),
        share_out_sum=("share_out", "sum"),
        share_in_sum=("share_in", "sum"),
    )

    # 평균의 분모 = 그 제공자(수령자)가 활동한 구간 수
    active_buckets_src = per_src.groupby("src").size().rename("active_src")
    active_buckets_dst = per_dst.groupby("dst").size().rename("active_dst")
    pairs = pairs.join(active_buckets_src, on="src").join(active_buckets_dst, on="dst")

    pairs["chi_out"] = pairs["share_out_sum"] / pairs["active_src"]
    pairs["chi_in"] = pairs["share_in_sum"] / pairs["active_dst"]
    pairs["chi"] = np.minimum(pairs["chi_out"], pairs["chi_in"]).round(chi_decimals)
    pairs["defined"] = pairs["n_buckets"] >= min_buckets
    return pairs[["src", "dst", "n_delegations", "n_buckets", "chi_out", "chi_in", "chi", "defined"]]


# ---------------------------------------------------------------- 2. 실행: chi 계산과 병합 표시

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e4: exclusivity chi and merged pairs ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-b", "--bucket-width", type=int, help="time bucket width W in blocks")
    parser.add_argument("-d", "--data", type=Path, help="p1 parquet of the window (src, dst, bn), not lagged")
    parser.add_argument("-p", "--window-config", type=Path, help="p1 frozen config path (window_block_size)")
    parser.add_argument("-c", "--config", type=Path, help="e4 frozen config path")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: chi by pair")
    parser.add_argument("-s", "--summary", type=Path, help="output json: records")
    args = parser.parse_args()

    conf = read_json(args.config)
    chi_threshold = conf["chi_threshold"]
    assert args.bucket_width in conf["bucket_widths"], "설정 파일의 bucket_widths 에 없는 구간 폭이다"
    window_start = args.window * read_json(args.window_config)["window_block_size"]

    df = pd.read_parquet(args.data, columns=["src", "dst", "bn"], engine="pyarrow")
    assert (df["bn"] >= window_start).all(), "창 시작보다 앞선 위임이 있다: 지연 캐시를 넣은 것은 아닌지 확인"

    pairs = exclusivity_by_pair(
        df,
        window_start=window_start,
        bucket_width=args.bucket_width,
        chi_decimals=conf["chi_decimals"],
        min_buckets=conf["min_buckets"],
    )

    # 병합: 정의되고 chi 가 문턱값(과반)을 넘는 쌍
    pairs["merged"] = pairs["defined"] & (pairs["chi"] > chi_threshold)

    if chi_threshold >= 0.5:
        # 한 제공자의 chi_out 합과 한 수령자의 chi_in 합은 각각 1 이므로, 과반을 넘는 상대는 많아야 하나다
        merged = pairs[pairs["merged"]]
        assert not merged["src"].duplicated().any(), "한 제공자가 수령자 둘 이상과 병합되었다"
        assert not merged["dst"].duplicated().any(), "한 수령자가 제공자 둘 이상과 병합되었다"

    summary = {
        "window": args.window,
        "bucket_width": args.bucket_width,
        "is_main_bucket_width": args.bucket_width == conf["main_bucket_width"],
        "chi_threshold": chi_threshold,
        "n_delegations": len(df),
        "n_pairs": len(pairs),
        "n_defined_pairs": int(pairs["defined"].sum()),
        "n_merged_pairs": int(pairs["merged"].sum()),
    }

    create_dir(args.output.parent)
    pairs.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(summary)
