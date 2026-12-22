import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e7_transfer_overlap.main import pair_key, contains, common_payee

USDT_ONLY = ["provider_signs_recipient", "recipient_signs_provider", "common_usdt_signer"]
WITH_DELEGATION = ["recipient_signs_provider_delegations", "provider_key_signs_recipient"]

# ---- 한 창의 서명 관계 ----

def load_window(signers_path: Path) -> dict:
    """한 창의 서명 관계(p11)를 읽는다. 관계는 (account, signer): account 가 낸 거래에 signer 계정의 key 가 서명했다 (signer != account).

    혼자 서명한 관계 = 그 창에서 그 key 혼자 서명한 거래가 한 건이라도 있는 관계 (n_tx_sole > 0).
    제3의 key 가 나오는 관계는 USDT 쪽에서 혼자 서명한 관계만 쓴다: 다른 key 와 함께만 서명한 key 는
    서로 무관한 계정들에 걸려 있는 공동 서명 서비스일 수 있다.
    반환 : usdt_edges, delegation_edges  정렬된 pair_key(account, signer). 모든 관계
           usdt_sole, usdt_any           USDT 관계 (혼자 서명한 것만 / 전부). e7 의 common_payee 에 넣을 수 있는 모양
                                         (capped_table: sender = account, payee = signer; capped_edges = pair_key(account, signer))
           delegation_table              account, signer
           usdt_accounts, delegation_accounts  다른 key 가 서명해 준 계정들 (정렬된 고유값)
           usdt_keys                     기록용: USDT 쪽 key 수, 가장 큰 key 의 크기(서명해 준 계정 수), 관계 수
    """
    table = pd.read_parquet(signers_path, columns=["layer", "account", "signer", "n_tx_sole"], engine="pyarrow")
    table[["account", "signer"]] = table[["account", "signer"]].astype(np.int64)
    usdt = table.loc[table["layer"] == "usdt", ["account", "signer", "n_tx_sole"]]
    delegation = table.loc[table["layer"] == "delegation", ["account", "signer"]]

    def edges(frame):
        return np.sort(pair_key(frame["account"].to_numpy(), frame["signer"].to_numpy()))

    def as_graph(frame):
        return {"capped_table": frame[["account", "signer"]].rename(columns={"account": "sender", "signer": "payee"}), "capped_edges": edges(frame)}

    sole = usdt[usdt["n_tx_sole"] > 0]
    key_size = usdt.groupby("signer").size()
    return {
        "usdt_edges": edges(usdt),
        "delegation_edges": edges(delegation),
        "usdt_sole": as_graph(sole),
        "usdt_any": as_graph(usdt),
        "delegation_table": delegation,
        "usdt_accounts": np.unique(usdt["account"].to_numpy()),
        "delegation_accounts": np.unique(delegation["account"].to_numpy()),
        "usdt_keys": {"n_keys": int(len(key_size)), "largest_key_size": int(key_size.max()) if len(key_size) else 0,
                      "n_relations": int(len(usdt)), "n_relations_signed_alone": int(len(sole))},
    }

# ---- 쌍마다의 관계 ----

def signs(account: np.ndarray, signer: np.ndarray, windows: list, edges: str) -> np.ndarray:
    """account 가 낸 거래에 signer 계정의 key 가 서명한 적이 있는가 (어느 창에서든)."""
    keys = pair_key(account, signer)
    found = np.zeros(len(keys), bool)
    for window in windows:
        found |= contains(window[edges], keys)
    return found

def delegation_key_signs_usdt(provider: np.ndarray, recipient: np.ndarray, windows: list, usdt: str) -> np.ndarray:
    """provider 의 delegation 에 서명한 key 가 (provider 도 recipient 도 아닌 제3의 key) recipient 의 USDT 거래에도 서명했는가.
    두 서명이 서로 다른 창에 있어도 센다. usdt : recipient 쪽에 쓸 USDT 관계 ('usdt_sole' 또는 'usdt_any')."""
    found = np.zeros(len(provider), bool)
    for first in windows:
        todo = np.flatnonzero(~found)
        if len(todo) == 0:
            break
        keys_of_provider = pd.DataFrame({"row": todo, "account": provider[todo], "recipient": recipient[todo]}).merge(first["delegation_table"], on="account")
        keys_of_provider = keys_of_provider[keys_of_provider["signer"] != keys_of_provider["recipient"]]
        if len(keys_of_provider) == 0:
            continue
        wanted = pair_key(keys_of_provider["recipient"].to_numpy(), keys_of_provider["signer"].to_numpy())
        also_recipient = np.zeros(len(wanted), bool)
        for second in windows:
            also_recipient |= contains(second[usdt]["capped_edges"], wanted)
        found[np.unique(keys_of_provider["row"].to_numpy()[also_recipient])] = True
    return found

def signer_relations(provider: np.ndarray, recipient: np.ndarray, windows: list) -> pd.DataFrame:
    """쌍마다 서명 관계 다섯 가지와, 서명을 볼 수 있었는지를 낸다.

    USDT 서명만 읽는 관계 (USDT_ONLY)
      provider_signs_recipient   recipient 의 USDT 거래에 provider 계정의 key 가 서명
      recipient_signs_provider   provider 의 USDT 거래에 recipient 계정의 key 가 서명
      common_usdt_signer         제3의 key 가 양쪽의 USDT 거래에 서명 (양쪽 모두 혼자 서명한 관계)
    delegation 의 서명도 읽는 관계 (WITH_DELEGATION)
      recipient_signs_provider_delegations  provider 의 delegation 에 recipient 계정의 key 가 서명
      provider_key_signs_recipient          provider 의 delegation 에 서명한 제3의 key 가 recipient 의 USDT 거래에 서명 (USDT 쪽은 혼자 서명한 관계)
    기록용 : 제3의 key 관계에 공동 서명한 관계까지 넣은 것 (_any_signing), 그것으로 합친 signer_related_any_signing
    서명을 볼 수 있었는가 (다른 key 가 서명해 준 적이 있는 계정인가)
      recipient_has_usdt_signer, provider_has_usdt_signer, provider_has_delegation_signer
    """
    relations = pd.DataFrame({
        "provider_signs_recipient": signs(recipient, provider, windows, "usdt_edges"),
        "recipient_signs_provider": signs(provider, recipient, windows, "usdt_edges"),
        "common_usdt_signer": common_payee(provider, recipient, [window["usdt_sole"] for window in windows]),
        "recipient_signs_provider_delegations": signs(provider, recipient, windows, "delegation_edges"),
        "provider_key_signs_recipient": delegation_key_signs_usdt(provider, recipient, windows, "usdt_sole"),
    })
    relations["signer_related_usdt_only"] = relations[USDT_ONLY].any(axis=1)
    relations["signer_related"] = relations[USDT_ONLY + WITH_DELEGATION].any(axis=1)

    relations["common_usdt_signer_any_signing"] = common_payee(provider, recipient, [window["usdt_any"] for window in windows])
    relations["provider_key_signs_recipient_any_signing"] = delegation_key_signs_usdt(provider, recipient, windows, "usdt_any")
    relations["signer_related_any_signing"] = (relations["signer_related"] | relations["common_usdt_signer_any_signing"]
                                               | relations["provider_key_signs_recipient_any_signing"])

    usdt_accounts = np.unique(np.concatenate([window["usdt_accounts"] for window in windows]))
    delegation_accounts = np.unique(np.concatenate([window["delegation_accounts"] for window in windows]))
    relations["recipient_has_usdt_signer"] = np.isin(recipient, usdt_accounts)
    relations["provider_has_usdt_signer"] = np.isin(provider, usdt_accounts)
    relations["provider_has_delegation_signer"] = np.isin(provider, delegation_accounts)
    return relations

# ---- 요약 ----

COUNTED = USDT_ONLY + WITH_DELEGATION + ["signer_related_usdt_only", "signer_related",
                                         "common_usdt_signer_any_signing", "provider_key_signs_recipient_any_signing", "signer_related_any_signing",
                                         "recipient_has_usdt_signer", "provider_has_usdt_signer", "provider_has_delegation_signer"]

def count(part: pd.DataFrame) -> dict:
    return {"n_pairs": len(part), **{f"n_{column}": int(part[column].sum()) for column in COUNTED}}

def summarize(table: pd.DataFrame) -> dict:
    summary = {}
    for kind, rows in table.groupby("kind"):
        summary[kind] = {
            "all": count(rows),
            "within_two_hops": count(rows[rows["within_two_hops"]]),
            "not_within_two_hops": count(rows[~rows["within_two_hops"]]),
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e14: signer relations of the pairs of e12 ---")
    parser.add_argument("--pairs", type=Path, help="e12 parquet of the window (every row is kept)")
    parser.add_argument("--history-signers", type=Path, nargs="+", help="p11 parquets: history windows, oldest first, the observed window last")
    parser.add_argument("--stage-2-pairs", type=Path, help="stage 2 parquet of the same heuristic and window: its pairs removed only as fleet are measured too")
    parser.add_argument("--window", type=int, help="observed window number")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: the rows of e12 (kind, case, provider, recipient, within_two_hops) with the new columns")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    windows = [load_window(path) for path in args.history_signers]

    pairs = pd.read_parquet(args.pairs, columns=["kind", "case", "provider", "recipient", "related_history", "within_two_hops"], engine="pyarrow")
    relations = signer_relations(pairs["provider"].to_numpy().astype(np.int64), pairs["recipient"].to_numpy().astype(np.int64), windows)
    table = pd.concat([pairs, relations], axis=1)

    # controller filter 로만 빠진 쌍 (menu, flash 는 아니고 fleet 인 provider; SDH 는 배타 조건을 지킨 쌍)
    stage_2 = pd.read_parquet(args.stage_2_pairs, engine="pyarrow")
    only_fleet = stage_2["is_fleet"] & ~stage_2["is_menu"] & ~stage_2["is_flash"]
    if "exclusive" in stage_2.columns:
        only_fleet &= stage_2["exclusive"]
    removed = stage_2.loc[only_fleet, ["src", "dst"]]
    removed_relations = signer_relations(removed["src"].to_numpy().astype(np.int64), removed["dst"].to_numpy().astype(np.int64), windows)

    summary = {
        "window": args.window,
        "history_windows": len(windows),
        "usdt_keys": windows[-1]["usdt_keys"],        # 관찰 창의 USDT 쪽 key
        **summarize(table),
        "removed_as_fleet": count(removed_relations),
    }

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
