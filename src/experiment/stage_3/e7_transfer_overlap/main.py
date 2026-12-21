import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir

# ---- 주소 쌍을 정수 하나로 묶어 정렬된 배열에서 찾는다 ----

def pair_key(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """(a, b) 를 int64 하나로 묶는다 (주소 id 는 2^32 보다 작다)."""
    return a.astype(np.int64) * (1 << 32) + b.astype(np.int64)

def contains(sorted_keys: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """keys 의 각 값이 정렬된 배열 sorted_keys 안에 있는가."""
    if len(sorted_keys) == 0:
        return np.zeros(len(keys), bool)
    position = np.searchsorted(sorted_keys, keys)
    position[position == len(sorted_keys)] = 0
    return sorted_keys[position] == keys

# ---- 한 창의 USDT 전송 그래프 ----

def load_window_graph(transfers_path: Path, cap_summary_path: Path) -> dict:
    """한 창의 전송 그래프를 읽는다.

    transfers_path   : p3 (src = 송신자, dst = 수취인, bn)
    cap_summary_path : e6 요약 (H = 그 창의 수취인 진입 차수 상한)
    반환 : edges        모든 (송신자, 수취인) 의 pair_key, 정렬됨
           capped_edges 수취인의 진입 차수가 H 이하인 것만
           capped_table 같은 것을 표로 (sender, payee)
           out_degree   송신자별 서로 다른 수취인 수
    """
    transfers = pd.read_parquet(transfers_path, columns=["src", "dst"], engine="pyarrow").drop_duplicates()
    with open(cap_summary_path, encoding="utf-8") as f:
        cap = json.load(f)["H"]

    in_degree = transfers.groupby("dst")["src"].transform("size")
    capped = transfers[in_degree <= cap].rename(columns={"src": "sender", "dst": "payee"}).astype(np.int64)
    return {
        "edges": np.sort(pair_key(transfers["src"].to_numpy(), transfers["dst"].to_numpy())),
        "capped_edges": np.sort(pair_key(capped["sender"].to_numpy(), capped["payee"].to_numpy())),
        "capped_table": capped,
        "out_degree": transfers.groupby("src").size(),
    }

def direct_transfer(a: np.ndarray, b: np.ndarray, graphs: list) -> np.ndarray:
    """graphs 중 어느 창에서든 a 가 b 에게 USDT 를 보낸 적이 있는가 (방향 있음)."""
    found = np.zeros(len(a), bool)
    for graph in graphs:
        found |= contains(graph["edges"], pair_key(a, b))
    return found

def common_payee(a: np.ndarray, b: np.ndarray, graphs: list) -> np.ndarray:
    """graphs 를 합친 전송에서 a 와 b 가 같은 수취인(진입 차수 <= H)에게 보낸 적이 있는가.
    서로 다른 창에서 보낸 것도 센다. 수취인이 a 나 b 자신인 경우는 뺀다."""
    found = np.zeros(len(a), bool)
    for graph_b in graphs:
        todo = np.flatnonzero(~found)
        if len(todo) == 0:
            break
        # b 가 이 창에서 보낸 수취인들을 펼친 뒤, a 도 (어느 창에서든) 그 수취인에게 보냈는지 본다
        sent_by_b = pd.DataFrame({"row": todo, "sender": b[todo], "a": a[todo]}).merge(graph_b["capped_table"], on="sender")
        sent_by_b = sent_by_b[sent_by_b["payee"] != sent_by_b["a"]]
        if len(sent_by_b) == 0:
            continue
        keys = pair_key(sent_by_b["a"].to_numpy(), sent_by_b["payee"].to_numpy())
        also_by_a = np.zeros(len(keys), bool)
        for graph_a in graphs:
            also_by_a |= contains(graph_a["capped_edges"], keys)
        found[np.unique(sent_by_b["row"].to_numpy()[also_by_a])] = True
    return found

def related(a: np.ndarray, b: np.ndarray, graphs: list) -> np.ndarray:
    """전송으로 이어져 있는가: 어느 방향이든 직접 송금이 있거나, 공통 수취인이 있다."""
    return direct_transfer(a, b, graphs) | direct_transfer(b, a, graphs) | common_payee(a, b, graphs)

# ---- 대조 쌍 ----

def degree_bin(addresses: np.ndarray, out_degree: pd.Series) -> np.ndarray:
    """관찰 창의 송신 차수 구간: 0 (송신 없음), 1 (1), 2 (2~3), 3 (4~7), ... 2배씩."""
    degree = pd.Series(addresses).map(out_degree).fillna(0).to_numpy()
    return np.where(degree > 0, np.floor(np.log2(np.maximum(degree, 1))) + 1, 0).astype(np.int64)

def draw_replacements(original: np.ndarray, kept_side: np.ndarray, pool: np.ndarray,
                      out_degree: pd.Series, n_controls: int, rng) -> pd.DataFrame:
    """쌍마다 original 자리에 넣을 대체 주소를 n_controls 개씩 뽑는다.

    대체 주소는 pool 에서, original 과 송신 차수 구간이 같은 것 중에서 고른다 (복원 추출).
    original 자신이나 쌍의 반대쪽(kept_side)과 같은 주소, 한 쌍 안에서 중복된 주소는 버린다.
    반환 : case (쌍의 순번), replacement
    """
    pool_bin = degree_bin(pool, out_degree)
    original_bin = degree_bin(original, out_degree)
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
                    history: list, following: dict, n_controls: int, rng) -> pd.DataFrame:
    """휴리스틱 쌍과 대조 쌍에 대해, 전송 이력에서 이미 이어져 있었는지와 다음 창에 이어지는지를 잰다.

    pairs     : 휴리스틱 쌍 (src = 제공자, dst = 수령자)
    history   : 관찰 창까지의 전송 그래프들 (마지막이 관찰 창)
    following : 다음 창의 전송 그래프
    반환 : kind ('case' = 휴리스틱 쌍, 'control_recipient' = 수령자를 바꾼 대조, 'control_provider' = 제공자를 바꾼 대조),
           case (어느 휴리스틱 쌍에서 나왔는지), provider, recipient,
           related_history, next_provider_to_recipient, next_recipient_to_provider, next_common_payee, next_related
    """
    provider = pairs["src"].to_numpy().astype(np.int64)
    recipient = pairs["dst"].to_numpy().astype(np.int64)
    out_degree = history[-1]["out_degree"]            # 관찰 창의 송신 차수로 맞춘다

    cases = pd.DataFrame({"kind": "case", "case": np.arange(len(pairs)), "provider": provider, "recipient": recipient})

    new_recipient = draw_replacements(recipient, provider, recipient_pool, out_degree, n_controls, rng)
    control_r = pd.DataFrame({"kind": "control_recipient", "case": new_recipient["case"],
                              "provider": provider[new_recipient["case"]], "recipient": new_recipient["replacement"]})

    new_provider = draw_replacements(provider, recipient, provider_pool, out_degree, n_controls, rng)
    control_p = pd.DataFrame({"kind": "control_provider", "case": new_provider["case"],
                              "provider": new_provider["replacement"], "recipient": recipient[new_provider["case"]]})

    table = pd.concat([cases, control_r, control_p], ignore_index=True)
    p, r = table["provider"].to_numpy(), table["recipient"].to_numpy()

    table["related_history"] = related(p, r, history)
    table["next_provider_to_recipient"] = direct_transfer(p, r, [following])
    table["next_recipient_to_provider"] = direct_transfer(r, p, [following])
    table["next_common_payee"] = common_payee(p, r, [following])
    table["next_related"] = table["next_provider_to_recipient"] | table["next_recipient_to_provider"] | table["next_common_payee"]
    return table

def summarize(table: pd.DataFrame) -> dict:
    """집단(kind)별 건수. 다음 창 결과는 이력에서 이어진 적 없는 쌍만 따로 센다."""
    summary = {}
    for kind, rows in table.groupby("kind"):
        unrelated = rows[~rows["related_history"]]
        summary[kind] = {
            "n_pairs": len(rows),
            "n_related_history": int(rows["related_history"].sum()),
            "n_unrelated_history": len(unrelated),
            "unrelated_then_next_related": int(unrelated["next_related"].sum()),
            "unrelated_then_next_direct": int((unrelated["next_provider_to_recipient"] | unrelated["next_recipient_to_provider"]).sum()),
            "unrelated_then_next_common_payee": int(unrelated["next_common_payee"].sum()),
            "related_then_next_related": int(rows.loc[rows["related_history"], "next_related"].sum()),
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e7: overlap of heuristic pairs with the USDT transfer layer ---")
    parser.add_argument("--pairs", type=Path, help="stage 2 parquet: heuristic pairs (rows with kept == True are used)")
    parser.add_argument("--pool", type=Path, help="parquet with src, dst of the observed window: where control addresses are drawn from (rdh: e4 pairs, sdh: p8 pairs)")
    parser.add_argument("--history-transfers", type=Path, nargs="+", help="p3 parquets: history windows, oldest first, the observed window last")
    parser.add_argument("--history-caps", type=Path, nargs="+", help="e6 summaries of the same windows, same order")
    parser.add_argument("--next-transfers", type=Path, help="p3 parquet of the next window")
    parser.add_argument("--next-cap", type=Path, help="e6 summary of the next window")
    parser.add_argument("--window", type=int, help="observed window number (used for the random seed)")
    parser.add_argument("-c", "--config", type=Path, help="frozen config: history_windows, n_controls, seed")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: one row per case / control pair")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    with open(args.config, encoding="utf-8") as f:
        config = json.load(f)
    assert len(args.history_transfers) == len(args.history_caps) == config["history_windows"]

    history = [load_window_graph(t, c) for t, c in zip(args.history_transfers, args.history_caps)]
    following = load_window_graph(args.next_transfers, args.next_cap)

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

    summary = {"window": args.window, **config, **summarize(table)}

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
