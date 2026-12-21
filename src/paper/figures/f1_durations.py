"""f1: 한 창의 위임 지속 시간 분포 (제공자 1표). 선정된 메뉴와 flash 경계를 표시한다."""
import argparse
import json

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from src.paper.figures.style import apply_style, save, COLUMN_WIDTH, BLUE, ORANGE, RED, GREY

def provider_votes_by_duration(counts: pd.DataFrame) -> pd.Series:
    """제공자마다 1표를 자기 위임 건수(회수되지 않은 것 포함)에 나눠 준 뒤, 지속 시간별로 더한다."""
    share = counts["count"] / counts.groupby("src")["count"].transform("sum")
    return share.groupby(counts["dur"]).sum()

def draw(votes: pd.Series, menus: pd.DataFrame, flash_boundary: float, fit_range: tuple, bins_per_decade: int = 40):
    votes = votes[votes.index >= 1]                       # 로그 축: 1블록 이상만
    last = np.log10(fit_range[1])
    edges = np.logspace(0, last, int(round(last * bins_per_decade)) + 1)
    mass, _ = np.histogram(votes.index, bins=edges, weights=votes.values)

    fig, ax = plt.subplots(figsize=(COLUMN_WIDTH, 2.2))
    for row in menus.itertuples():
        if row.selected:
            ax.axvspan(row.blind_lo, row.blind_hi, color=ORANGE, alpha=0.35, lw=0)
        else:
            ax.axvline(row.menu, color=GREY, lw=0.5, ls=":")
    ax.stairs(mass, edges, color=BLUE, lw=0.8)
    ax.axvline(flash_boundary, color=RED, lw=0.8, ls="--")
    ax.axvline(fit_range[0], color=GREY, lw=0.5)
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xlim(1, fit_range[1])
    ax.set_xlabel("Duration (blocks)")
    ax.set_ylabel("Provider votes per bin")
    return fig

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration-counts", required=True)   # p2_lagged_prov_dur_count.parquet
    ap.add_argument("--menus", required=True)             # e1_menu_selection_results.csv
    ap.add_argument("--flashness", required=True)         # e3_flashness_summary.json
    ap.add_argument("--config", required=True)            # e1_frozen_config.json
    ap.add_argument("--output", "-o", required=True)
    args = ap.parse_args()

    apply_style()
    with open(args.config) as f:
        config = json.load(f)
    with open(args.flashness) as f:
        flash_boundary = json.load(f)["flash_boundary"]
    votes = provider_votes_by_duration(pd.read_parquet(args.duration_counts))
    fig = draw(votes, pd.read_csv(args.menus), flash_boundary, (config["cutoff_start"], config["cutoff_end"]))
    save(fig, args.output)
