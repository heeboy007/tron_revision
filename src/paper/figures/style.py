"""그림 공통 양식. 각 그림 스크립트가 처음에 apply_style() 을 부르고, 끝에 save() 로 저장한다."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLUMN_WIDTH = 3.45      # IEEE Access 한 단의 폭 (인치)
PAGE_WIDTH = 7.1         # 두 단 전체 폭 (인치)

# Okabe-Ito 색 (색각 이상에서도 구별됨)
BLUE, ORANGE, GREEN, RED, PURPLE, GREY, BLACK = "#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7", "#8C8C8C", "#000000"

def apply_style():
    plt.rcParams.update({
        "font.size": 7, "axes.titlesize": 7, "axes.labelsize": 7, "legend.fontsize": 6,
        "xtick.labelsize": 6, "ytick.labelsize": 6,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.linewidth": 0.6, "lines.linewidth": 1.0, "lines.markersize": 2.5,
        "legend.frameon": False, "pdf.fonttype": 42, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    })

def save(fig, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    print(f"figure -> {path}")
