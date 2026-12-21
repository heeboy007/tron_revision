import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e7_transfer_overlap.main import load_window_graph, direct_transfer, common_payee, degree_bin

LAYERS = ["usdt", "trx"]

# ---- 대조 쌍: 두 계층의 송신 차수 구간이 모두 같은 주소로 바꾼다 ----

def joint_degree_bin(addresses: np.ndarray, out_degrees: dict) -> np.ndarray:
    """계층별 송신 차수 구간(e7 의 degree_bin)을 하나의 번호로 묶는다. 구간 번호는 64 보다 작다."""
    joint = np.zeros(len(addresses), np.int64)
    for layer in LAYERS:
        joint = joint * 64 + degree_bin(addresses, out_degrees[layer])
    return joint

def draw_replacements(original: np.ndarray, kept_side: np.ndarray, pool: np.ndarray,
                      out_degrees: dict, n_controls: int, rng) -> pd.DataFrame:
    """쌍마다 original 자리에 넣을 대체 주소를 n_controls 개씩 뽑는다 (e7 과 같은 방식, 구간만 두 계층을 묶은 것).

    original 자신이나 쌍의 반대쪽(kept_side)과 같은 주소, 한 쌍 안에서 중복된 주소는 버린다.
    반환 : case (쌍의 순번), replacement
    """
    pool_bin = joint_degree_bin(pool, out_degrees)
    original_bin = joint_degree_bin(original, out_degrees)
    case = np.repeat(np.arange(len(original)), n_controls)
    replacement = np.full(len(case), -1, np.int64)
    for b in np.unique(original_bin):
        same_bin = pool[pool_bin == b]
        rows = np.repeat(original_bin == b, n_controls)
        if len(same_bin):
            replacement[rows] = rng.choice(same_bin, int(rows.sum()))
    usable = (replacement >= 0) & (replacement != original[case]) & (replacement != kept_side[case])
    drawn = pd.DataFrame({"case": case[usable], "replacement": replacement[usable]})
    return drawn.drop_duplicates().reset_index(drop=True)

# ---- 측정 ----

def measure_overlap(pairs: pd.DataFrame, provider_pool: np.ndarray, recipient_pool: np.ndarray,
                    history: dict, following: dict, n_controls: int, rng) -> pd.DataFrame:
    """휴리스틱 쌍과 대조 쌍에 대해, 계층마다 전송 이력에서 이어져 있었는지와 다음 창에 이어지는지를 잰다.

    history   : 계층 -> 관찰 창까지의 전송 그래프들 (마지막이 관찰 창)
    following : 계층 -> 다음 창의 전송 그래프
    반환 : kind, case, provider, recipient,
           계층마다 {계층}_history_provider_to_recipient, _history_recipient_to_provider, _history_common_payee, _related_history,
                    {계층}_next_provider_to_recipient, _next_recipient_to_provider, _next_common_payee, _next_related,
           related_history, next_related (어느 계층이든)
    """
    provider = pairs["src"].to_numpy().astype(np.int64)
    recipient = pairs["dst"].to_numpy().astype(np.int64)
    out_degrees = {layer: history[layer][-1]["out_degree"] for layer in LAYERS}       # 관찰 창의 송신 차수

    cases = pd.DataFrame({"kind": "case", "case": np.arange(len(pairs)), "provider": provider, "recipient": recipient})

    new_recipient = draw_replacements(recipient, provider, recipient_pool, out_degrees, n_controls, rng)
    control_r = pd.DataFrame({"kind": "control_recipient", "case": new_recipient["case"],
                              "provider": provider[new_recipient["case"]], "recipient": new_recipient["replacement"]})

    new_provider = draw_replacements(provider, recipient, provider_pool, out_degrees, n_controls, rng)
    control_p = pd.DataFrame({"kind": "control_provider", "case": new_provider["case"],
                              "provider": new_provider["replacement"], "recipient": recipient[new_provider["case"]]})

    table = pd.concat([cases, control_r, control_p], ignore_index=True)
    p, r = table["provider"].to_numpy(), table["recipient"].to_numpy()

    for layer in LAYERS:
        for when, graphs in [("history", history[layer]), ("next", [following[layer]])]:
            table[f"{layer}_{when}_provider_to_recipient"] = direct_transfer(p, r, graphs)
            table[f"{layer}_{when}_recipient_to_provider"] = direct_transfer(r, p, graphs)
            table[f"{layer}_{when}_common_payee"] = common_payee(p, r, graphs)
        table[f"{layer}_related_history"] = (table[f"{layer}_history_provider_to_recipient"] | table[f"{layer}_history_recipient_to_provider"]
                                             | table[f"{layer}_history_common_payee"])
        table[f"{layer}_next_related"] = (table[f"{layer}_next_provider_to_recipient"] | table[f"{layer}_next_recipient_to_provider"]
                                          | table[f"{layer}_next_common_payee"])
    table["related_history"] = table["usdt_related_history"] | table["trx_related_history"]
    table["next_related"] = table["usdt_next_related"] | table["trx_next_related"]
    return table

def summarize(table: pd.DataFrame) -> dict:
    """집단(kind)별 건수. 다음 창 결과는 이력에서 어느 계층으로도 이어진 적 없는 쌍만 센다."""
    summary = {}
    for kind, rows in table.groupby("kind"):
        unrelated = rows[~rows["related_history"]]
        summary[kind] = {
            "n_pairs": len(rows),
            "n_related_history": int(rows["related_history"].sum()),
            "n_related_history_usdt": int(rows["usdt_related_history"].sum()),
            "n_related_history_trx": int(rows["trx_related_history"].sum()),
            "n_related_history_both": int((rows["usdt_related_history"] & rows["trx_related_history"]).sum()),
            "n_trx_history_provider_to_recipient": int(rows["trx_history_provider_to_recipient"].sum()),
            "n_trx_history_recipient_to_provider": int(rows["trx_history_recipient_to_provider"].sum()),
            "n_trx_history_common_payee": int(rows["trx_history_common_payee"].sum()),
            "n_unrelated_history": len(unrelated),
            "unrelated_then_next_related": int(unrelated["next_related"].sum()),
            "unrelated_then_next_related_usdt": int(unrelated["usdt_next_related"].sum()),
            "unrelated_then_next_related_trx": int(unrelated["trx_next_related"].sum()),
        }
    return summary

def check_against_e7(table: pd.DataFrame, e7_path: Path):
    """휴리스틱 쌍의 USDT 결과가 e7 과 행 단위로 같은지 확인한다 (같은 쌍, 같은 정의)."""
    e7 = pd.read_parquet(e7_path, engine="pyarrow")
    e7 = e7[e7["kind"] == "case"].reset_index(drop=True)
    cases = table[table["kind"] == "case"].reset_index(drop=True)
    assert len(e7) == len(cases), "e7 과 쌍의 수가 다르다"
    for ours, theirs in [("provider", "provider"), ("recipient", "recipient"), ("usdt_related_history", "related_history"),
                         ("usdt_next_provider_to_recipient", "next_provider_to_recipient"),
                         ("usdt_next_recipient_to_provider", "next_recipient_to_provider"),
                         ("usdt_next_common_payee", "next_common_payee"), ("usdt_next_related", "next_related")]:
        assert (cases[ours].to_numpy() == e7[theirs].to_numpy()).all(), f"e7 과 다르다: {ours}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e11: heuristic pairs vs the USDT and TRX transfer layers ---")
    parser.add_argument("--pairs", type=Path, help="stage 2 parquet: heuristic pairs (rows with kept == True are used)")
    parser.add_argument("--pool", type=Path, help="parquet with src, dst of the observed window: where control addresses are drawn from")
    for layer, cache in [("usdt", "p3"), ("trx", "p9")]:
        parser.add_argument(f"--{layer}-history-transfers", type=Path, nargs="+", help=f"{cache} parquets: history windows, oldest first, the observed window last")
        parser.add_argument(f"--{layer}-history-caps", type=Path, nargs="+", help=f"e6 summaries ({layer}) of the same windows, same order")
        parser.add_argument(f"--{layer}-next-transfers", type=Path, help=f"{cache} parquet of the next window")
        parser.add_argument(f"--{layer}-next-cap", type=Path, help=f"e6 summary ({layer}) of the next window")
    parser.add_argument("--e7", type=Path, help="e7 parquet of the same heuristic and window (the USDT results of the pairs must be the same)")
    parser.add_argument("--window", type=int, help="observed window number (used for the random seed)")
    parser.add_argument("-c", "--config", type=Path, help="frozen config: history_windows, n_controls, seed")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: one row per case / control pair")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)

    history, following = {}, {}
    for layer in LAYERS:
        transfers, caps = getattr(args, f"{layer}_history_transfers"), getattr(args, f"{layer}_history_caps")
        assert len(transfers) == len(caps) == config["history_windows"]
        history[layer] = [load_window_graph(t, c) for t, c in zip(transfers, caps)]
        following[layer] = load_window_graph(getattr(args, f"{layer}_next_transfers"), getattr(args, f"{layer}_next_cap"))

    pairs = pd.read_parquet(args.pairs, engine="pyarrow")
    pairs = pairs.loc[pairs["kept"], ["src", "dst"]].reset_index(drop=True)
    pool = pd.read_parquet(args.pool, columns=["src", "dst"], engine="pyarrow")

    rng = np.random.default_rng([config["seed"], args.window])
    table = measure_overlap(
        pairs,
        provider_pool=np.unique(pool["src"].to_numpy()).astype(np.int64),
        recipient_pool=np.unique(pool["dst"].to_numpy()).astype(np.int64),
        history=history, following=following,
        n_controls=config["n_controls"], rng=rng,
    )
    check_against_e7(table, args.e7)

    summary = {"window": args.window, **config, **summarize(table)}

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
