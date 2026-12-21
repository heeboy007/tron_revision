"""f2: 한 창에서 축별 분포와 Otsu 경계. 윗줄은 두 집단으로 갈리는 축, 아랫줄은 그보다 약하거나 갈리지 않는 축."""
import argparse
import json

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from src.paper.figures.style import apply_style, save, PAGE_WIDTH, BLUE, GREY, RED

def read_json(path):
    with open(path) as f:
        return json.load(f)

def panel(ax, values, boundary, eta, title, color, log=False, bins=50):
    values = np.asarray(values, dtype=float)
    if log:
        edges = np.logspace(0, np.log10(values.max()), bins + 1)
        ax.set_xscale("log")
    else:
        edges = np.linspace(0, 1, bins + 1)
    ax.hist(values, bins=edges, color=color, lw=0)
    ax.axvline(boundary, color=RED, lw=0.8, ls="--")
    ax.set_title(f"{title}  ($\\eta$ = {eta:.2f})", loc="left")
    ax.set_yscale("log")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--menuness", required=True)          # e2_menuness_by_provider.parquet
    ap.add_argument("--menuness-summary", required=True)
    ap.add_argument("--flashness", required=True)         # e3_flashness_by_provider.parquet
    ap.add_argument("--flashness-summary", required=True)
    ap.add_argument("--chi", required=True)               # e4_W{bucket}_chi_by_pair.parquet
    ap.add_argument("--axes-summary", required=True)      # e8_exclusivity_axes_summary.json
    ap.add_argument("--size", required=True)              # e5_size_by_provider.parquet
    ap.add_argument("--size-summary", required=True)
    ap.add_argument("--output", "-o", required=True)
    args = ap.parse_args()

    apply_style()
    e2, e3, e5, e8 = (read_json(p) for p in [args.menuness_summary, args.flashness_summary, args.size_summary, args.axes_summary])
    mu = pd.read_parquet(args.menuness).query("used_for_threshold")["mu"]
    phi = pd.read_parquet(args.flashness).query("used_for_threshold")["phi"]
    size = pd.read_parquet(args.size).query("used_for_threshold")["size"]
    chi = pd.read_parquet(args.chi, columns=["src", "chi_out", "chi_in", "defined"]).query("defined")
    recipients = chi[chi["chi_in"] > e8["chi_threshold"]].groupby("src").size()

    fig, axes = plt.subplots(2, 3, figsize=(PAGE_WIDTH, 3.0), constrained_layout=True)
    panel(axes[0, 0], mu, e2["mu_0"], e2["separability"], "(a) Menuness $\\mu_P$", BLUE)
    panel(axes[0, 1], phi, e3["phi_0"], e3["phi_separability"], "(b) Flashness $\\varphi_P$", BLUE)
    panel(axes[0, 2], chi["chi_in"], e8["chi_in"]["upper"], e8["chi_in"]["separability"], "(c) Incoming exclusivity $\\chi_{in}$", BLUE)
    panel(axes[1, 0], size, e5["c"], e5["separability"], "(d) Controller size", GREY, log=True, bins=30)
    panel(axes[1, 1], chi["chi_out"], e8["chi_out"]["upper"], e8["chi_out"]["separability"], "(e) Outgoing exclusivity $\\chi_{out}$", GREY)
    by_provider = e8["recipient_count_by_provider"]
    panel(axes[1, 2], recipients, by_provider["upper"], by_provider["separability"], "(f) Recipients per provider", GREY, log=True, bins=30)
    for ax in axes[:, 0]:
        ax.set_ylabel("Providers")
    axes[0, 2].set_ylabel("Pairs"); axes[1, 1].set_ylabel("Pairs"); axes[1, 2].set_ylabel("Providers")
    save(fig, args.output)
