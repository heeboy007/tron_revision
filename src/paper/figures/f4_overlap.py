"""f4: 창별 전송 계층과의 겹침, 그리고 새 연결."""
import argparse
import json
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

from src.paper.figures.style import apply_style, save, COLUMN_WIDTH, BLUE, ORANGE, GREY

def read_json(path):
    with open(path) as f:
        return json.load(f)

def percent(part, whole):
    part, whole = np.asarray(part, dtype=float), np.asarray(whole, dtype=float)
    return 100 * part / whole

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--windows", nargs=2, type=int, required=True)
    ap.add_argument("--dev-end", type=int, default=None, help="last development window: a dotted line is drawn after it")
    ap.add_argument("--output", "-o", required=True)
    args = ap.parse_args()

    apply_style()
    root = Path(args.data_root) / "stage_3_pair_relations"
    windows = list(range(args.windows[0], args.windows[1] + 1))
    fig, (a, b) = plt.subplots(2, 1, figsize=(COLUMN_WIDTH, 3.4), sharex=True, constrained_layout=True)

    for rule, label, color in [("rdh", "RDH", BLUE), ("sdh", "SDH", ORANGE)]:
        s = [read_json(root / f"w{w}" / f"e7_{rule}_transfer_overlap_summary.json") for w in windows]
        controls = ["control_recipient", "control_provider"]
        total = lambda kind, key: [x[kind][key] for x in s]
        both = lambda key: np.sum([total(kind, key) for kind in controls], axis=0)

        a.plot(windows, percent(total("case", "n_related_history"), total("case", "n_pairs")), color=color, label=f"{label} pairs")
        control = percent(both("n_related_history"), both("n_pairs"))
        a.plot(windows, np.where(control > 0, control, np.nan), color=color, ls="--", label=f"{label} controls")

        b.plot(windows, percent(total("case", "unrelated_then_next_related"), total("case", "n_unrelated_history")), color=color, label=f"{label} pairs")
        pooled = 100 * both("unrelated_then_next_related").sum() / both("n_unrelated_history").sum()
        b.axhline(pooled, color=color, ls="--", lw=0.6)

    a.set_yscale("log")
    a.set_ylabel("Connected in history (%)")
    a.set_title("(a) Overlap", loc="left")
    a.legend(ncol=2, loc="center", bbox_to_anchor=(0.5, 0.6))
    b.set_ylim(bottom=0)
    b.set_ylabel("Newly connected (%)")
    b.set_xlabel("Window")
    b.xaxis.set_major_locator(MaxNLocator(integer=True))
    b.set_title("(b) New connections among unconnected pairs", loc="left")
    if args.dev_end is not None and windows[-1] > args.dev_end:
        for ax in (a, b):
            ax.axvline(args.dev_end + 0.5, color=GREY, lw=0.6, ls=":")
    save(fig, args.output)
