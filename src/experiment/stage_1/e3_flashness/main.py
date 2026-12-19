import argparse
import json
import math
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json
from src.util.otsu import otsu_split

def select_flash_boundary(df: pd.DataFrame, range_hi: int) -> dict:
    """지속 시간 0 ~ range_hi 에서 flash 와 그 밖을 가르는 경계를 찾는다. flash = 지속 시간 < 경계.

    df : p2 캐시 (src, dur, count).
    표는 제공자 1명이 1표이고, 자기 위임 전체(범위 밖, unpaired 포함)에 건수 비율대로 나눈다.
    그래서 표는 범위를 자르기 전에 계산한다.
    """
    total_per_provider = df.groupby("src")["count"].transform("sum")
    votes = df["count"] / total_per_provider

    in_range = (df["dur"] >= 0) & (df["dur"] <= range_hi)
    dur = df.loc[in_range, "dur"].to_numpy()
    split = otsu_split(split_by=dur, y=np.log1p(dur), weights=votes[in_range].to_numpy())

    # "지속 시간 < 경계" 가 같은 분할을 주는 정수 경계는 lower+1 ... upper. 그 구간의 기하평균을 쓴다.
    smallest, largest = split["lower"] + 1, split["upper"]
    return {
        "flash_boundary": math.sqrt(smallest * largest),
        "flash_lower": split["lower"],
        "flash_upper": split["upper"],
        "flash_separability": split["separability"],
    }


def flashness_by_provider(df: pd.DataFrame, flash_boundary: float, min_delegations: int) -> pd.DataFrame:
    """제공자별 phi_P = flash 위임 수 / 전체 위임 수.

    dur = -1 (unpaired) 은 flash 가 아니지만 전체 위임 수에는 들어간다.
    반환 : src, n_total, n_flash, phi, defined
           defined = 전체 위임이 min_delegations 건 이상. 아니면 phi 는 NaN.
    """
    is_flash = (df["dur"] >= 0) & (df["dur"] < flash_boundary)
    table = pd.DataFrame({
        "src": df["src"],
        "n_total": df["count"],
        "n_flash": df["count"].where(is_flash, 0),
    }).groupby("src", as_index=False).sum()

    table["phi"] = table["n_flash"] / table["n_total"]
    table["used_for_threshold"] = table["n_total"] >= min_delegations
    return table


def select_phi_0(table: pd.DataFrame) -> dict:
    """정의된 phi_P 들에 Otsu 를 적용한다. phi_P >= phi_0 이면 flash 위주.

    가를 수 없으면(정의된 phi_P 가 한 가지 값뿐이면) phi_0 는 None.
    """
    phi = table.loc[table["used_for_threshold"], "phi"].to_numpy()
    if len(np.unique(phi)) < 2:
        return {"phi_0": None, "phi_separability": None, "phi_lower": None, "phi_upper": None}

    split = otsu_split(split_by=phi, y=phi)
    return {
        "phi_0": split["upper"],
        "phi_separability": split["separability"],
        "phi_lower": split["lower"],
        "phi_upper": split["upper"],
    }

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e3: flash boundary, flashness phi_P and threshold phi_0 ---")
    parser.add_argument("-d", "--data", type=Path, help="p2 parquet (src, dur, count) of the window")
    parser.add_argument("-m", "--menu", type=Path, help="e1 result csv of the same window")
    parser.add_argument("-c", "--config", type=Path, help="frozen config path")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: phi_P by provider")
    parser.add_argument("-s", "--summary", type=Path, help="output json: flash boundary, phi_0 and records")
    args = parser.parse_args()

    conf = read_json(args.config)
    min_delegations = conf["min_delegations"]

    df = pd.read_parquet(args.data, engine="pyarrow")
    e1 = pd.read_csv(args.menu)
    selected = e1[e1["selected"]].sort_values("menu")

    create_dir(args.output.parent)

    if len(selected) == 0:
        # 선정된 메뉴가 없으면 범위를 정할 수 없다: 경계도 phi 도 정의하지 않는다
        summary = {"shortest_selected_menu": None, "range_hi": None, "flash_boundary": None, "phi_0": None}
        pd.DataFrame(columns=["src", "n_total", "n_flash", "defined", "phi"]).to_parquet(
            path=args.output, compression="zstd", engine="pyarrow")
    else:
        shortest = selected.iloc[0]
        range_hi = int(shortest["blind_hi"])

        boundary = select_flash_boundary(df, range_hi)
        table = flashness_by_provider(df, boundary["flash_boundary"], min_delegations)
        result = select_phi_0(table)

        summary = {
            "shortest_selected_menu": int(shortest["menu"]),
            "range_hi": range_hi,
            **boundary,
            **result,
            "min_delegations": min_delegations,
            "n_providers": len(table),
            "n_used_for_threshold": int(table["used_for_threshold"].sum()),
            "n_below_min_delegations": int((~table["used_for_threshold"]).sum()), 
        }
        table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")

    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(summary)