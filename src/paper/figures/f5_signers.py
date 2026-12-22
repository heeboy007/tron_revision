"""f5: 서명 key 의 두 가지 쓰임. controller filter (key 하나가 서명해 주는 provider 의 수) 와 서명 관계 (key 하나가 쌍의 양 끝을 움직이는가).
자료를 읽지 않는 개념도다."""
import argparse
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from src.paper.figures.style import apply_style, save, COLUMN_WIDTH, BLUE, ORANGE, GREY, BLACK

BOX_HEIGHT = 0.16

def box(ax, x, y, width, text, color):
    """가운데가 (x, y) 인 상자."""
    ax.add_patch(FancyBboxPatch((x - width / 2, y - BOX_HEIGHT / 2), width, BOX_HEIGHT, boxstyle="round,pad=0.01,rounding_size=0.02",
                                linewidth=0.7, edgecolor=color, facecolor="white"))
    ax.text(x, y, text, ha="center", va="center", color=color, fontsize=5.5)

def arrow(ax, start, end, style="-"):
    """start 상자의 아래에서 end 상자의 위로 가는 화살표."""
    ax.annotate("", xy=(end[0], end[1] + BOX_HEIGHT / 2 + 0.015), xytext=(start[0], start[1] - BOX_HEIGHT / 2 - 0.015),
                arrowprops={"arrowstyle": "-|>", "linewidth": 0.7, "color": BLACK, "linestyle": style, "mutation_scale": 6})

def draw_filter(ax):
    ax.set_title("(a) Controller filter", loc="left")
    key = (0.5, 0.78)
    box(ax, *key, 0.34, "key", BLACK)
    for x in (0.17, 0.5, 0.83):
        box(ax, x, 0.36, 0.27, "provider", BLUE)
        arrow(ax, (key[0] + (x - 0.5) * 0.35, key[1]), (x, 0.36))
    ax.text(0.5, 0.1, "one key signs the delegations\nof three providers: fleet of size 3", ha="center", va="center", color=GREY, fontsize=5.5)

def draw_relation(ax):
    """쌍의 한쪽 계정의 key 가 다른 쪽 계정의 거래에 서명하는 두 방향."""
    ax.set_title("(b) Signing-key relation", loc="left")
    provider, recipient = (0.2, 0.52), (0.8, 0.52)
    box(ax, *provider, 0.32, "provider", BLUE)
    box(ax, *recipient, 0.32, "recipient", ORANGE)
    curved = {"arrowstyle": "-|>", "linewidth": 0.7, "color": BLACK, "mutation_scale": 6}
    ax.annotate("", xy=(recipient[0], recipient[1] + BOX_HEIGHT / 2 + 0.015), xytext=(provider[0], provider[1] + BOX_HEIGHT / 2 + 0.015),
                arrowprops={**curved, "connectionstyle": "arc3,rad=-0.45"})
    ax.text(0.5, 0.86, "key signs USDT calls", ha="center", va="center", fontsize=5.5)
    ax.annotate("", xy=(provider[0], provider[1] - BOX_HEIGHT / 2 - 0.015), xytext=(recipient[0], recipient[1] - BOX_HEIGHT / 2 - 0.015),
                arrowprops={**curved, "connectionstyle": "arc3,rad=-0.45"})
    ax.text(0.5, 0.2, "key signs delegations\nor USDT calls", ha="center", va="center", fontsize=5.5)
    ax.annotate("", xy=(recipient[0] - 0.18, 0.52), xytext=(provider[0] + 0.18, 0.52),
                arrowprops={"arrowstyle": "-|>", "linewidth": 0.7, "color": GREY, "linestyle": (0, (2, 2)), "mutation_scale": 6})
    ax.text(0.5, 0.49, "delegation", ha="center", va="top", color=GREY, fontsize=5)
    ax.text(0.5, 0.03, "the key of one end signs for the other", ha="center", va="center", color=GREY, fontsize=5.5)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- f5: two uses of signing keys (schematic) ---")
    parser.add_argument("-o", "--output", type=Path, help="output pdf")
    args = parser.parse_args()

    apply_style()
    fig, axes = plt.subplots(1, 2, figsize=(COLUMN_WIDTH, 1.5))
    for ax, draw in zip(axes, (draw_filter, draw_relation)):
        ax.set_xlim(-0.03, 1.03)
        ax.set_ylim(0, 0.92)
        ax.axis("off")
        draw(ax)
    fig.subplots_adjust(wspace=0.18)
    save(fig, args.output)
