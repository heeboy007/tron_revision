"""부록 표의 행을 창별 산출물에서 만들어 매크로 파일(tables.tex)로 쓴다. 원고는 이 매크로를 표 안에 넣기만 한다."""
import argparse
import json
from pathlib import Path

import pandas as pd

def read_json(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)

def integer(x) -> str:
    return f"{int(x):,}".replace(",", "{,}")

def rows_as_macro(name: str, rows: list) -> str:
    body = " \\\\\n".join(" & ".join(row) for row in rows)
    return f"\\newcommand{{\\{name}}}{{%\n{body} \\\\\n}}\n"

def threshold_rows(root: Path, windows: list) -> list:
    """창마다: 경계값과 분리도."""
    rows = []
    for w in windows:
        s1 = root / "stage_1_rdh_thresholds" / f"w{w}"
        e2, e3, e5, e8 = (read_json(s1 / name) for name in ["e2_menuness_summary.json", "e3_flashness_summary.json", "e5_controller_summary.json", "e8_exclusivity_axes_summary.json"])
        e6 = read_json(root / "stage_3_pair_relations" / f"w{w}" / "e6_hub_cap_summary.json")
        rows.append([
            str(w),
            f"{e2['mu_0']:.2f}", f"{e2['separability']:.2f}",
            integer(e3["flash_boundary"]), f"{e3['flash_separability']:.2f}",
            f"{e3['phi_0']:.2f}", f"{e3['phi_separability']:.2f}",
            integer(e5["c"]), f"{e5['separability']:.2f}",
            integer(e6["H"]), f"{e6['separability']:.2f}",
            f"{e8['chi_in']['separability']:.2f}", f"{e8['chi_out']['separability']:.2f}",
            f"{e8['recipient_count_by_provider']['separability']:.2f}",
        ])
    return rows

def count_rows(root: Path, windows: list, overlap_windows: list, bucket: int) -> list:
    """창마다: 쌍 수와 전송 계층과의 겹침. 겹침을 재지 않은 창은 빈칸(--)."""
    rows = []
    for w in windows:
        e4 = read_json(root / "stage_1_rdh_thresholds" / f"w{w}" / f"e4_W{bucket}_exclusivity_summary.json")
        s2 = root / "stage_2_heuristic_component" / f"w{w}"
        rdh, sdh = read_json(s2 / "p1_rdh_pairs_summary.json"), read_json(s2 / "p2_sdh_pairs_summary.json")
        row = [str(w), integer(e4["n_delegations"]), integer(e4["n_defined_pairs"]), integer(rdh["n_merged_pairs"]), integer(rdh["n_kept_pairs"]),
               integer(sdh["n_standing_pairs"]), integer(sdh["n_exclusive_pairs"]), integer(sdh["n_kept_pairs"])]
        for rule in ["rdh", "sdh"]:
            if w in overlap_windows:
                case = read_json(root / "stage_3_pair_relations" / f"w{w}" / f"e7_{rule}_transfer_overlap_summary.json")["case"]
                row += [integer(case["n_related_history"]), integer(case["unrelated_then_next_related"])]
            else:
                row += ["--", "--"]
        rows.append(row)
    return rows

def menu_rows(root: Path, windows: list) -> list:
    """후보 메뉴마다: 선정된 창의 수, 그리고 두 조건 각각을 통과한 창의 수."""
    tables = [pd.read_csv(root / "stage_0_dataset" / f"w{w}" / "e1_menu_selection_results.csv") for w in windows]
    table = pd.concat(tables, ignore_index=True)
    by_menu = table.groupby("menu")[["passed", "peak_inside", "selected"]].sum()
    return [[integer(menu), str(int(r.passed)), str(int(r.peak_inside)), str(int(r.selected))] for menu, r in by_menu.iterrows()]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--windows", nargs=2, type=int, required=True)
    ap.add_argument("--overlap-windows", nargs=2, type=int, required=True)
    ap.add_argument("--bucket", type=int, required=True)
    ap.add_argument("--output", "-o", required=True)
    args = ap.parse_args()

    root = Path(args.data_root)
    windows = list(range(args.windows[0], args.windows[1] + 1))
    overlap_windows = list(range(args.overlap_windows[0], args.overlap_windows[1] + 1))
    text = "% 자동 생성 (src/paper/make_tables.py). 손으로 고치지 않는다.\n"
    text += rows_as_macro("WindowThresholdRows", threshold_rows(root, windows))
    text += rows_as_macro("WindowCountRows", count_rows(root, windows, overlap_windows, args.bucket))
    text += rows_as_macro("MenuRows", menu_rows(root, windows))
    Path(args.output).write_text(text, encoding="utf-8")
    print(f"tables -> {args.output}")
