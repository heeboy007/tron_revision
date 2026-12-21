import argparse
import json
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e6_hubs.main import select_degree_cap
from src.experiment.stage_3.e7_transfer_overlap.main import pair_key, contains, common_payee

LAYERS = ["usdt", "trx"]

# ---- 한 창의 전송: 두 걸음 경로를 찾는 데 쓰는 표와, 주소들의 활동 ----

def read_cap(path: Path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["H"]

def load_window(transfers_path: Path, payee_cap, funder_cap, wanted: np.ndarray) -> dict:
    """한 창의 전송을 읽는다.

    payee_cap  : e6 의 H (수취인의 진입 차수 상한),  funder_cap : e13 의 H (송신자의 송신 차수 상한)
    wanted     : 활동을 알고 싶은 주소들 (정렬된 고유값)
    반환 : to_payee    진입 차수 <= payee_cap 인 수취인으로 가는 이체. capped_table (sender, payee)
           from_funder 송신 차수 <= funder_cap 인 송신자에게서 오는 이체를 뒤집은 것.
                       capped_table (sender = 받은 주소, payee = 자금원), capped_edges = pair_key(받은 주소, 자금원)
                       -> e7 의 common_payee 에 넣으면 공통 자금원이 된다
           senders, receivers : wanted 가운데 이 창에서 보낸 / 받은 주소
    """
    table = pq.read_table(transfers_path, columns=["src", "dst"])
    src, dst = table["src"].to_numpy(), table["dst"].to_numpy()
    senders, receivers = np.intersect1d(wanted, src), np.intersect1d(wanted, dst)

    edges = pd.DataFrame({"src": src, "dst": dst}).drop_duplicates()
    in_degree = edges.groupby("dst")["src"].transform("size")
    out_degree = edges.groupby("src")["dst"].transform("size")

    to_payee = edges[in_degree <= payee_cap].rename(columns={"src": "sender", "dst": "payee"}).astype(np.int64)
    by_funder = edges[out_degree <= funder_cap]
    from_funder = pd.DataFrame({"sender": by_funder["dst"].to_numpy().astype(np.int64), "payee": by_funder["src"].to_numpy().astype(np.int64)})
    return {
        "to_payee": {"capped_table": to_payee},
        "from_funder": {"capped_table": from_funder,
                        "capped_edges": np.sort(pair_key(from_funder["sender"].to_numpy(), from_funder["payee"].to_numpy()))},
        "senders": senders, "receivers": receivers,
    }

def chain(a: np.ndarray, b: np.ndarray, windows: list) -> np.ndarray:
    """a -> X -> b 인 X 가 있는가 (X 는 a, b 가 아님). a -> X 는 X 의 진입 차수가 상한 이하, X -> b 는 X 의 송신 차수가 상한 이하.
    두 이체가 서로 다른 창에 있어도 센다."""
    found = np.zeros(len(a), bool)
    for first in windows:
        todo = np.flatnonzero(~found)
        if len(todo) == 0:
            break
        via = pd.DataFrame({"row": todo, "sender": a[todo], "b": b[todo]}).merge(first["to_payee"]["capped_table"], on="sender")
        via = via[(via["payee"] != via["b"]) & (via["payee"] != via["sender"])]
        if len(via) == 0:
            continue
        keys = pair_key(via["b"].to_numpy(), via["payee"].to_numpy())           # b 가 X 에게서 받았는가
        reaches_b = np.zeros(len(keys), bool)
        for second in windows:
            reaches_b |= contains(second["from_funder"]["capped_edges"], keys)
        found[np.unique(via["row"].to_numpy()[reaches_b])] = True
    return found

# ---- 계정 생성 기록 ----

def creators_before(creations: pd.DataFrame, end_block: int) -> tuple:
    """end_block 이전에 만들어진 계정의 만든 주소와, 만든 주소별 계정 수의 상한.

    반환 : creator_of (계정 -> 만든 주소), n_created (만든 주소 -> 만든 계정 수), cap 정보 (e6 의 select_degree_cap 결과)
    """
    known = creations[creations["bn"] < end_block]
    creator_of = pd.Series(known["creator"].to_numpy(), index=known["account"].to_numpy())
    n_created = known.groupby("creator").size()
    return creator_of, n_created, select_degree_cap(n_created.to_numpy())

def creation_relations(provider: np.ndarray, recipient: np.ndarray, creator_of: pd.Series, n_created: pd.Series, cap) -> pd.DataFrame:
    """쌍마다 생성 관계. 만든 주소를 모르면 -1."""
    provider_creator = pd.Series(provider).map(creator_of).fillna(-1).to_numpy().astype(np.int64)
    recipient_creator = pd.Series(recipient).map(creator_of).fillna(-1).to_numpy().astype(np.int64)
    same = (provider_creator >= 0) & (provider_creator == recipient_creator)
    creator_size = pd.Series(provider_creator).map(n_created).fillna(0).to_numpy()
    within_cap = (creator_size <= cap) if cap is not None else np.ones(len(provider), bool)
    return pd.DataFrame({
        "provider_creator": provider_creator,
        "recipient_creator": recipient_creator,
        "provider_created_recipient": recipient_creator == provider,
        "recipient_created_provider": provider_creator == recipient,
        "same_creator_any_size": same,
        "same_creator": same & within_cap,
    })

# ---- 요약 ----

def summarize(table: pd.DataFrame) -> dict:
    summary = {}
    for kind, rows in table.groupby("kind"):
        unrelated = rows[~rows["related_history"]]
        both_active = unrelated["provider_active"] & unrelated["recipient_active"]
        subsets = {
            "all": rows,
            "related": rows[rows["related_history"]],
            "unrelated": unrelated,
            "unrelated_inactive_end": unrelated[~both_active],
            "unrelated_both_active": unrelated[both_active],
            "not_within_two_hops": rows[~rows["within_two_hops"]],
        }
        summary[kind] = {}
        for name, part in subsets.items():
            summary[kind][name] = {
                "n_pairs": len(part),
                "n_common_funder": int(part["common_funder_history"].sum()),
                "n_chain": int(part["chain_history"].sum()),
                "n_common_funder_or_chain": int((part["common_funder_history"] | part["chain_history"]).sum()),
                "n_provider_inactive": int((~part["provider_active"]).sum()),
                "n_recipient_inactive": int((~part["recipient_active"]).sum()),
                "n_provider_creator_known": int((part["provider_creator"] >= 0).sum()),
                "n_recipient_creator_known": int((part["recipient_creator"] >= 0).sum()),
                "n_both_creators_known": int(((part["provider_creator"] >= 0) & (part["recipient_creator"] >= 0)).sum()),
                "n_provider_created_recipient": int(part["provider_created_recipient"].sum()),
                "n_recipient_created_provider": int(part["recipient_created_provider"].sum()),
                "n_same_creator": int(part["same_creator"].sum()),
                "n_same_creator_any_size": int(part["same_creator_any_size"].sum()),
                "n_creation_related": int(part["creation_related"].sum()),
            }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e12: the pairs of e11 beyond direct transfers and common payees ---")
    parser.add_argument("--pairs", type=Path, help="e11 parquet of the window (every row is kept)")
    for layer, cache in [("usdt", "p3"), ("trx", "p9")]:
        parser.add_argument(f"--{layer}-history-transfers", type=Path, nargs="+", help=f"{cache} parquets of the history windows")
        parser.add_argument(f"--{layer}-history-payee-caps", type=Path, nargs="+", help=f"e6 summaries ({layer}) of the same windows, same order")
        parser.add_argument(f"--{layer}-history-funder-caps", type=Path, nargs="+", help=f"e13 summaries ({layer}) of the same windows, same order")
    parser.add_argument("--creations", type=Path, help="p10 parquet: creator, account, bn")
    parser.add_argument("--window", type=int, help="observed window number")
    parser.add_argument("--window-size", type=int, default=200_000, help="blocks per window")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: the rows of e11 with the new columns")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    pairs = pd.read_parquet(args.pairs, columns=["kind", "case", "provider", "recipient", "usdt_related_history",
                                                 "trx_related_history", "related_history"], engine="pyarrow")
    provider = pairs["provider"].to_numpy().astype(np.int64)
    recipient = pairs["recipient"].to_numpy().astype(np.int64)
    wanted = np.unique(np.concatenate([provider, recipient]))

    activity = pd.DataFrame(False, index=wanted, columns=[f"{role}_{layer}" for layer in LAYERS for role in ("sends", "receives")])
    pairs["common_funder_history"] = False
    pairs["chain_history"] = False
    for layer in LAYERS:
        transfers = getattr(args, f"{layer}_history_transfers")
        payee_caps = getattr(args, f"{layer}_history_payee_caps")
        funder_caps = getattr(args, f"{layer}_history_funder_caps")
        assert len(transfers) == len(payee_caps) == len(funder_caps)
        windows = [load_window(t, read_cap(p), read_cap(f), wanted) for t, p, f in zip(transfers, payee_caps, funder_caps)]

        for window in windows:
            activity.loc[window["senders"], f"sends_{layer}"] = True
            activity.loc[window["receivers"], f"receives_{layer}"] = True
        pairs[f"{layer}_history_common_funder"] = common_payee(provider, recipient, [w["from_funder"] for w in windows])
        pairs[f"{layer}_history_chain"] = chain(provider, recipient, windows) | chain(recipient, provider, windows)
        pairs["common_funder_history"] |= pairs[f"{layer}_history_common_funder"]
        pairs["chain_history"] |= pairs[f"{layer}_history_chain"]
        del windows
    pairs["within_two_hops"] = pairs["related_history"] | pairs["common_funder_history"] | pairs["chain_history"]

    activity["active"] = activity.any(axis=1)
    for who, addresses in [("provider", provider), ("recipient", recipient)]:
        for column in activity.columns:
            pairs[f"{who}_{column}"] = activity[column].reindex(addresses).to_numpy()

    creations = pd.read_parquet(args.creations, engine="pyarrow")
    creator_of, n_created, cap_info = creators_before(creations, end_block=(args.window + 1) * args.window_size)
    relations = creation_relations(provider, recipient, creator_of, n_created, cap_info["cap"])
    table = pd.concat([pairs, relations], axis=1)
    table["creation_related"] = table["provider_created_recipient"] | table["recipient_created_provider"] | table["same_creator"]

    summary = {"window": args.window, "creator_cap": cap_info, "n_creations_known": int(len(creator_of)), **summarize(table)}

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
