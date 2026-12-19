import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.util.otsu import otsu_split

def is_menu_duration(dur: np.ndarray, menu_windows: list[tuple[int, int]]) -> np.ndarray:
    """지속 시간이 선정된 메뉴의 blind 창(양 끝 포함) 안에 있으면 True."""
    inside = np.zeros(len(dur), dtype=bool)
    for blind_lo, blind_hi in menu_windows:
        inside |= (dur >= blind_lo) & (dur <= blind_hi)
    return inside

def menuness_by_provider(df: pd.DataFrame, menu_windows: list[tuple[int, int]], min_delegations: int) -> pd.DataFrame:
    """제공자별 mu_P = 메뉴 위임 수 / 전체 위임 수.

    df : p2 캐시 (src, dur, count). dur = -1 (unpaired) 도 전체 위임 수에 들어간다.
    반환 : src, n_total, n_menu, mu, defined
           defined = 전체 위임이 min_delegations 건 이상. 아니면 mu 는 NaN.
    """
    is_menu = is_menu_duration(df["dur"].to_numpy(), menu_windows)
    table = pd.DataFrame({
        "src": df["src"],
        "n_total": df["count"],
        "n_menu": df["count"].where(is_menu, 0),
    }).groupby("src", as_index=False).sum()

    table["mu"] = table["n_menu"] / table["n_total"]
    table["used_for_threshold"] = table["n_total"] >= min_delegations
    return table

def select_mu_0(table: pd.DataFrame) -> dict:
    """정의된 mu_P 들에 Otsu 를 적용한다. mu_P >= mu_0 이면 메뉴형.

    가를 수 없으면(정의된 mu_P 가 한 가지 값뿐이면) mu_0 는 None.
    """
    mu = table.loc[table["used_for_threshold"], "mu"].to_numpy()
    if len(np.unique(mu)) < 2:
        return {"mu_0": None, "separability": None, "lower": None, "upper": None}

    split = otsu_split(split_by=mu, y=mu)
    return {
        "mu_0": split["upper"],
        "separability": split["separability"],
        "lower": split["lower"],
        "upper": split["upper"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e2: menuness mu_P and threshold mu_0 ---")
    parser.add_argument("-d", "--data", type=Path, help="p2 parquet (src, dur, count) of the window")
    parser.add_argument("-m", "--menu", type=Path, help="e1 result csv of the same window")
    parser.add_argument("-c", "--config", type=Path, help="frozen config path")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: mu_P by provider")
    parser.add_argument("-s", "--summary", type=Path, help="output json: mu_0 and records")
    args = parser.parse_args()

    conf = read_json(args.config)
    min_delegations = conf["min_delegations"]

    df = pd.read_parquet(args.data, engine="pyarrow")
    e1 = pd.read_csv(args.menu)

    selected = e1[e1["selected"]]
    menu_windows = list(zip(selected["blind_lo"].tolist(), selected["blind_hi"].tolist()))

    table = menuness_by_provider(df, menu_windows, min_delegations)
    result = select_mu_0(table)

    summary = {
        **result,
        "selected_menus": selected["menu"].tolist(),
        "min_delegations": min_delegations,
        "n_providers": len(table),
        "n_used_for_threshold": int(table["used_for_threshold"].sum()),
        "n_below_min_delegations": int((~table["used_for_threshold"]).sum()),
    }

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(summary)