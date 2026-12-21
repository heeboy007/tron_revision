import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e7_transfer_overlap.main import load_window_graph, direct_transfer, common_payee

def repeated_groups(chi: pd.DataFrame, rdh: pd.DataFrame, threshold: float) -> pd.DataFrame:
    """반복 위임 쪽: 창 안에서 위임이 있었던 모든 쌍을 서로 겹치지 않는 집단으로 나눈다.

    chi : e4 (src, dst, chi_out, chi_in, defined, merged) — 창의 모든 위임 쌍
    rdh : stage 2 p1 (src, dst, kept) — 합쳐진 쌍과 필터 결과
    반환 : src, dst, group
    """
    out_major = chi["chi_out"] > threshold
    in_major = chi["chi_in"] > threshold
    group = np.select(
        [~chi["defined"], out_major & in_major, in_major, out_major],
        ["single_bucket", "merged", "repeated_in_only", "repeated_out_only"],
        default="repeated_neither",
    )
    table = pd.DataFrame({"src": chi["src"].to_numpy(), "dst": chi["dst"].to_numpy(), "group": group})
    table = table.merge(rdh[["src", "dst", "kept"]], on=["src", "dst"], how="left")
    assert (table["kept"].notna() == (table["group"] == "merged")).all(), "merged pairs must be exactly the rows of the RDH table"
    table.loc[table["kept"] == True, "group"] = "rdh"
    table.loc[table["kept"] == False, "group"] = "merged_filtered"
    return table[["src", "dst", "group"]]

def standing_groups(sdh: pd.DataFrame) -> pd.DataFrame:
    """유지 위임 쪽: 창 내내 잔액이 유지된 모든 쌍을 서로 겹치지 않는 집단으로 나눈다.

    sdh : stage 2 p2 (src, dst, exclusive, kept)
    """
    group = np.select([sdh["kept"], sdh["exclusive"]], ["sdh", "exclusive_filtered"], default="standing_not_exclusive")
    return pd.DataFrame({"src": sdh["src"].to_numpy(), "dst": sdh["dst"].to_numpy(), "group": group})

def sample_groups(table: pd.DataFrame, max_pairs: int, rng) -> pd.DataFrame:
    """집단마다 max_pairs 쌍까지만 남긴다 (넘으면 비복원 무작위 추출). n_group 은 추출 전 크기."""
    kept = []
    for group, rows in table.groupby("group", sort=True):
        rows = rows.sort_values(["src", "dst"])
        if len(rows) > max_pairs:
            rows = rows.iloc[np.sort(rng.choice(len(rows), max_pairs, replace=False))]
        kept.append(rows.assign(n_group=int((table["group"] == group).sum())))
    return pd.concat(kept, ignore_index=True)

def measure(table: pd.DataFrame, history: list, following: dict) -> pd.DataFrame:
    """e7 과 같은 정의로, 이력에서 이어져 있었는지와 다음 창에 이어지는지를 잰다."""
    p = table["src"].to_numpy().astype(np.int64)
    r = table["dst"].to_numpy().astype(np.int64)
    table = table.copy()
    table["history_provider_to_recipient"] = direct_transfer(p, r, history)
    table["history_recipient_to_provider"] = direct_transfer(r, p, history)
    table["history_common_payee"] = common_payee(p, r, history)
    table["related_history"] = table["history_provider_to_recipient"] | table["history_recipient_to_provider"] | table["history_common_payee"]
    table["next_related"] = direct_transfer(p, r, [following]) | direct_transfer(r, p, [following]) | common_payee(p, r, [following])
    return table

def summarize(table: pd.DataFrame) -> dict:
    summary = {}
    for group, rows in table.groupby("group"):
        unrelated = rows[~rows["related_history"]]
        summary[group] = {
            "n_group": int(rows["n_group"].iloc[0]),
            "n_measured": len(rows),
            "n_related_history": int(rows["related_history"].sum()),
            "n_history_provider_to_recipient": int(rows["history_provider_to_recipient"].sum()),
            "n_history_recipient_to_provider": int(rows["history_recipient_to_provider"].sum()),
            "n_history_common_payee": int(rows["history_common_payee"].sum()),
            "n_unrelated_history": len(unrelated),
            "unrelated_then_next_related": int(unrelated["next_related"].sum()),
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e9: transfer-layer overlap of every group of delegation pairs ---")
    parser.add_argument("--chi", type=Path, help="e4 parquet: every delegation pair of the window")
    parser.add_argument("--chi-summary", type=Path, help="e4 summary json (chi_threshold)")
    parser.add_argument("--rdh", type=Path, help="stage 2 p1 parquet")
    parser.add_argument("--sdh", type=Path, help="stage 2 p2 parquet")
    parser.add_argument("--history-transfers", type=Path, nargs="+")
    parser.add_argument("--history-caps", type=Path, nargs="+")
    parser.add_argument("--next-transfers", type=Path)
    parser.add_argument("--next-cap", type=Path)
    parser.add_argument("--window", type=int)
    parser.add_argument("-c", "--config", type=Path, help="frozen config: max_pairs_per_group, seed")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("-s", "--summary", type=Path)
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    with open(args.chi_summary, encoding="utf-8") as f:
        threshold = json.load(f)["chi_threshold"]

    chi = pd.read_parquet(args.chi, columns=["src", "dst", "chi_out", "chi_in", "defined", "merged"], engine="pyarrow")
    rdh = pd.read_parquet(args.rdh, columns=["src", "dst", "kept"], engine="pyarrow")
    sdh = pd.read_parquet(args.sdh, columns=["src", "dst", "exclusive", "kept"], engine="pyarrow")

    rng = np.random.default_rng([config["seed"], args.window])
    groups = pd.concat([repeated_groups(chi, rdh, threshold), standing_groups(sdh)], ignore_index=True)
    sampled = sample_groups(groups, config["max_pairs_per_group"], rng)

    history = [load_window_graph(t, c) for t, c in zip(args.history_transfers, args.history_caps)]
    following = load_window_graph(args.next_transfers, args.next_cap)
    table = measure(sampled, history, following)

    summary = {"window": args.window, **config, "groups": summarize(table)}
    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
