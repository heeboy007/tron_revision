"""f3: 창별 분리도와 경계값의 추이."""
import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt

from src.paper.figures.style import apply_style, save, PAGE_WIDTH, BLUE, ORANGE, GREEN, RED, PURPLE, GREY, BLACK

def read_json(path):
    with open(path) as f:
        return json.load(f)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--windows", nargs=2, type=int, required=True)
    ap.add_argument("--dev-end", type=int, default=None, help="last development window: a dotted line is drawn after it")
    ap.add_argument("--output", "-o", required=True)
    args = ap.parse_args()

    apply_style()
    root = Path(args.data_root)
    windows = list(range(args.windows[0], args.windows[1] + 1))
    s1 = lambda w, name: read_json(root / "stage_1_rdh_thresholds" / f"w{w}" / name)
    e2 = [s1(w, "e2_menuness_summary.json") for w in windows]
    e3 = [s1(w, "e3_flashness_summary.json") for w in windows]
    e5 = [s1(w, "e5_controller_summary.json") for w in windows]
    e8 = [s1(w, "e8_exclusivity_axes_summary.json") for w in windows]
    e6 = [read_json(root / "stage_3_pair_relations" / f"w{w}" / "e6_hub_cap_summary.json") for w in windows]

    fig, (a, b, c) = plt.subplots(1, 3, figsize=(PAGE_WIDTH, 2.1), constrained_layout=True)

    series = [
        ("$\\mu_P$", [s["separability"] for s in e2], BLUE, "-"),
        ("$\\varphi_P$", [s["phi_separability"] for s in e3], ORANGE, "-"),
        ("$\\chi_{in}$", [s["chi_in"]["separability"] for s in e8], GREEN, "-"),
        ("payee in-degree", [s["separability"] for s in e6], PURPLE, "-"),
        ("controller size", [s["separability"] for s in e5], RED, "-"),
        ("flash boundary", [s["flash_separability"] for s in e3], GREY, "-"),
        ("$\\chi_{out}$", [s["chi_out"]["separability"] for s in e8], GREY, "--"),
        ("recipients per provider", [s["recipient_count_by_provider"]["separability"] for s in e8], GREY, ":"),
    ]
    for label, values, color, style in series:
        a.plot(windows, values, color=color, ls=style, label=label)
    for reference in (0.64, 0.75):
        a.axhline(reference, color=BLACK, lw=0.5, ls=(0, (1, 2)))
    a.set_ylim(0.6, 1.0)
    a.set_ylabel("Separability $\\eta$")
    a.set_title("(a) Separability", loc="left")
    a.legend(ncol=2, loc="upper center", bbox_to_anchor=(0.5, -0.3), columnspacing=1.0, handlelength=1.6)

    b.plot(windows, [s["mu_0"] for s in e2], color=BLUE, label="$\\mu_0$")
    b.plot(windows, [s["phi_0"] for s in e3], color=ORANGE, label="$\\varphi_0$")
    b.set_ylim(0, 1)
    b.set_title("(b) Share thresholds", loc="left")
    b.legend(loc="lower right")

    c.plot(windows, [s["c"] for s in e5], color=RED, label="$c$ (fleet size)")
    c.plot(windows, [s["H"] for s in e6], color=PURPLE, label="$H$ (payee in-degree)")
    c.plot(windows, [s["flash_boundary"] for s in e3], color=GREY, label="flash boundary (blocks)")
    c.set_yscale("log")
    c.set_ylim(10, 1000)
    c.set_title("(c) Count thresholds", loc="left")
    c.legend(loc="upper center", bbox_to_anchor=(0.5, -0.3))
    for ax in (a, b, c):
        ax.set_xlabel("Window")
        if args.dev_end is not None and windows[-1] > args.dev_end:
            ax.axvline(args.dev_end + 0.5, color=GREY, lw=0.6, ls=":")
    save(fig, args.output)
