import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.experiment.stage_3.e7_transfer_overlap.main import pair_key, contains

"""권한 기록으로 이어진 provider - recipient 쌍 가운데 RDH / SDH 가 고른 쌍이 얼마나 되는지 센다.

권한 기록 (account_permission: src/store/collect/permission) 은 계정의 권한에 올라 있는 key 의 목록이다. owner 와 active 권한만 쓴다
(witness 권한은 블록 생산에 서명하는 권한이라 쓰지 않는다).
다른 계정의 주소가 key 로 올라 있으면 그 계정이 이 계정의 거래에 서명할 수 있다. 창 k 의 권한 상태는 계정마다
창 k 가 끝나기 전의 마지막 변경이다 (권한 변경은 권한 전체를 새로 쓴다). 그 전에 변경한 기록이 없는 계정 (recorded 가 아닌 계정) 은
권한 기록이 블록 0 부터 있으면 자기 key 하나뿐인 계정이고, 기록이 중간부터 있으면 그 이전의 상태를 모르는 계정이다.

권한으로 이어진 쌍 (linked): 다음 가운데 하나라도 성립하는 쌍
  recipient_is_provider_key : provider 의 권한에 recipient 가 key 로 올라 있다
  provider_is_recipient_key : recipient 의 권한에 provider 가 key 로 올라 있다
  shared_key                : 둘의 권한에 같은 제3의 key 가 올라 있다

모집단: 창 k 에 위임이 있었던 쌍 (e4 의 쌍 전부) 과 창 내내 위임 잔액이 유지된 쌍 (p8) 의 합집합.
RDH 는 e4 의 쌍에서 (merged -> 필터 -> kept), SDH 는 p8 의 쌍에서 (exclusive -> 필터 -> kept) 어디까지 갔는지를 센다.

규칙끼리의 비교: 규칙이 고른 쌍의 수와, 그 가운데 권한으로 이어진 쌍의 수. 두 가지 범위로 센다.
  rules_all  모집단의 쌍 전부
  rules      한쪽이라도 권한을 바꾼 기록이 있는 쌍만 (권한으로 이어질 수 있는 쌍은 이 안에만 있다)
직접 이체와 RDH / SDH 의 겹침 (cross_all, cross): 직접 이체가 있는가 x RDH 나 SDH 가 골랐는가 의 네 칸마다 같은 수를 센다.
직접 이체를 이미 아는 쌍에서 RDH / SDH 가 더해 주는 것이 있는지를 보는 표다.
  delegation      모집단 전부 (위임 관계가 있기만 하면)
  direct_transfer 이력 창들 (관찰 창 포함) 에서 둘 사이에 USDT 나 TRX 의 직접 이체가 있었다 (어느 방향이든)
  merged, rdh     RDH 의 merge 규칙까지, 필터까지
  standing, exclusive, sdh   SDH 의 유지된 쌍, 배타성까지, 필터까지
  rdh_or_sdh
"""

def permission_state(keys: pd.DataFrame, end_block: int) -> pd.DataFrame:
    """계정마다 end_block 이전의 마지막 권한 변경에 올라 있는 key 들. 반환: (account, key), 중복 없음."""
    past = keys.loc[keys["block"] < end_block, ["account", "block", "key"]]
    last_block = past.groupby("account")["block"].transform("max")
    return past.loc[past["block"] == last_block, ["account", "key"]].drop_duplicates().reset_index(drop=True)

def permission_relations(pairs: pd.DataFrame, state: pd.DataFrame) -> pd.DataFrame:
    """쌍 (provider, recipient; 중복 없음) 마다 권한 관계를 잰다. 반환은 쌍과 같은 순서.

    provider_recorded, recipient_recorded : 그 계정에 (그 시점까지) 권한을 바꾼 기록이 있는가
    recipient_is_provider_key, provider_is_recipient_key, shared_key, linked
    """
    recorded = pd.Index(state["account"].unique())
    foreign = state[state["account"] != state["key"]]                       # 자기 자신이 아닌 key
    key_of = pd.MultiIndex.from_frame(foreign[["account", "key"]])          # (계정, 그 계정의 권한에 올라 있는 다른 주소)
    pair_index = pd.MultiIndex.from_frame(pairs[["provider", "recipient"]])

    # 같은 제3의 key: provider 의 key 와 recipient 의 key 가 같은 쌍. 한쪽이 다른 쪽의 key 인 경우는 여기 들지 않는다
    # (foreign 에는 자기 자신이 없으므로, key 가 recipient 자신이면 recipient 쪽에서 맞지 않는다).
    of_provider = pairs.merge(foreign.rename(columns={"account": "provider"}), on="provider")
    shared = of_provider.merge(foreign.rename(columns={"account": "recipient"}), on=["recipient", "key"])
    shared_index = pd.MultiIndex.from_frame(shared[["provider", "recipient"]].drop_duplicates())

    table = pd.DataFrame({
        "provider_recorded": pairs["provider"].isin(recorded).to_numpy(),
        "recipient_recorded": pairs["recipient"].isin(recorded).to_numpy(),
        "recipient_is_provider_key": pair_index.isin(key_of),
        "provider_is_recipient_key": pair_index.swaplevel().isin(key_of),
        "shared_key": pair_index.isin(shared_index),
    })
    table["linked"] = table["recipient_is_provider_key"] | table["provider_is_recipient_key"] | table["shared_key"]
    return table

def direct_transfer_history(provider: np.ndarray, recipient: np.ndarray, transfer_paths: list) -> np.ndarray:
    """transfer_paths (p3 / p9: src, dst) 의 어느 창에서든 둘 사이에 직접 이체가 있었는가 (어느 방향이든)."""
    forward, backward = pair_key(provider, recipient), pair_key(recipient, provider)
    found = np.zeros(len(provider), bool)
    for path in transfer_paths:
        transfers = pd.read_parquet(path, columns=["src", "dst"], engine="pyarrow")
        edges = np.unique(pair_key(transfers["src"].to_numpy(), transfers["dst"].to_numpy()))       # 정렬되어 나온다
        found |= contains(edges, forward) | contains(edges, backward)
    return found

def window_pairs(e4: pd.DataFrame, standing: pd.DataFrame, rdh: pd.DataFrame, sdh: pd.DataFrame) -> pd.DataFrame:
    """모집단의 쌍마다 RDH 와 SDH 에서 어디까지 갔는지를 붙인다.

    e4       : src, dst, defined, merged (창에 위임이 있었던 쌍 전부)
    standing : src, dst (p8)
    rdh      : stage 2 p1 (merged 인 쌍: is_menu, is_flash, is_fleet, kept)
    sdh      : stage 2 p2 (standing 쌍 전부: exclusive, is_menu, is_flash, is_fleet, kept)
    반환     : provider, recipient, delegating, defined, merged, rdh_menu, rdh_flash, rdh_fleet, rdh_kept,
               standing, exclusive, sdh_menu, sdh_flash, sdh_fleet, sdh_kept
    """
    names = {"src": "provider", "dst": "recipient"}
    a = e4[["src", "dst", "defined", "merged"]].rename(columns=names).assign(delegating=True)
    a = a.merge(rdh[["src", "dst", "is_menu", "is_flash", "is_fleet", "kept"]].rename(
        columns={**names, "is_menu": "rdh_menu", "is_flash": "rdh_flash", "is_fleet": "rdh_fleet", "kept": "rdh_kept"}), on=["provider", "recipient"], how="left")
    b = sdh[["src", "dst", "exclusive", "is_menu", "is_flash", "is_fleet", "kept"]].rename(
        columns={**names, "is_menu": "sdh_menu", "is_flash": "sdh_flash", "is_fleet": "sdh_fleet", "kept": "sdh_kept"}).assign(standing=True)
    assert len(b) == len(standing), "p2 의 쌍이 p8 의 쌍과 다르다"
    assert not a.duplicated(["provider", "recipient"]).any() and not b.duplicated(["provider", "recipient"]).any(), "같은 쌍이 두 번 있다"
    table = a.merge(b, on=["provider", "recipient"], how="outer")
    flags = [column for column in table.columns if column not in ("provider", "recipient")]
    table[flags] = table[flags].astype("boolean").fillna(False).astype(bool)       # 한쪽 표에만 있는 쌍은 다른 쪽 열이 비어 있다
    return table

def funnel(part: pd.DataFrame) -> dict:
    """쌍들이 RDH 와 SDH 에서 어디까지 갔는지."""
    delegating, standing = part[part["delegating"]], part[part["standing"]]
    merged, exclusive = delegating[delegating["merged"]], standing[standing["exclusive"]]
    return {
        "n": int(len(part)),
        "n_found": int((part["rdh_kept"] | part["sdh_kept"]).sum()),
        "rdh": {"n_delegating": int(len(delegating)), "n_defined": int(delegating["defined"].sum()), "n_merged": int(len(merged)),
                "n_menu": int(merged["rdh_menu"].sum()), "n_flash": int(merged["rdh_flash"].sum()), "n_fleet": int(merged["rdh_fleet"].sum()),
                "n_kept": int(merged["rdh_kept"].sum())},
        "sdh": {"n_standing": int(len(standing)), "n_exclusive": int(len(exclusive)),
                "n_menu": int(exclusive["sdh_menu"].sum()), "n_flash": int(exclusive["sdh_flash"].sum()), "n_fleet": int(exclusive["sdh_fleet"].sum()),
                "n_kept": int(exclusive["sdh_kept"].sum())},
    }

def rule_counts(scope: pd.DataFrame) -> dict:
    """규칙마다: 고른 쌍의 수, 그 가운데 권한으로 이어진 쌍, 그 가운데 한쪽이 다른 쪽의 key 인 쌍. scope 는 세는 범위의 쌍들.
    고른 쌍이 몇 provider 에 몰려 있는지도 센다: provider 수 (n_providers) 와 쌍이 가장 많은 provider 의 쌍 수 (n_largest_provider)."""
    direct_key = scope["recipient_is_provider_key"] | scope["provider_is_recipient_key"]
    rules = {"delegation": pd.Series(True, index=scope.index), "direct_transfer": scope["direct_transfer"],
             "merged": scope["merged"], "rdh": scope["rdh_kept"],
             "standing": scope["standing"], "exclusive": scope["standing"] & scope["exclusive"], "sdh": scope["sdh_kept"],
             "rdh_or_sdh": scope["rdh_kept"] | scope["sdh_kept"]}
    counts = {}
    for name, chosen in rules.items():
        per_provider = scope.loc[chosen, "provider"].value_counts()
        counts[name] = {"n": int(chosen.sum()), "n_linked": int((chosen & scope["linked"]).sum()), "n_direct_key": int((chosen & direct_key).sum()),
                        "n_providers": int(len(per_provider)), "n_largest_provider": int(per_provider.iloc[0]) if len(per_provider) else 0}
    return counts

def cross_counts(scope: pd.DataFrame) -> dict:
    """직접 이체 여부 x (RDH 나 SDH 가 골랐는가) 의 네 칸: 쌍의 수, 권한으로 이어진 쌍, 한쪽이 다른 쪽의 key 인 쌍."""
    direct_key = scope["recipient_is_provider_key"] | scope["provider_is_recipient_key"]
    selected = scope["rdh_kept"] | scope["sdh_kept"]
    cells = {"transfer_selected": scope["direct_transfer"] & selected, "transfer_not_selected": scope["direct_transfer"] & ~selected,
             "no_transfer_selected": ~scope["direct_transfer"] & selected, "no_transfer_not_selected": ~scope["direct_transfer"] & ~selected}
    return {name: {"n": int(cell.sum()), "n_linked": int((cell & scope["linked"]).sum()), "n_direct_key": int((cell & direct_key).sum())}
            for name, cell in cells.items()}

def summarize(table: pd.DataFrame) -> dict:
    either_recorded = table["provider_recorded"] | table["recipient_recorded"]
    result = {
        "rules_all": rule_counts(table),
        "rules": rule_counts(table[either_recorded]),
        "cross_all": cross_counts(table),
        "cross": cross_counts(table[either_recorded]),
        "all": funnel(table),
        "linked": funnel(table[table["linked"]]),
        "recorded_not_linked": funnel(table[either_recorded & ~table["linked"]]),       # 한쪽이라도 권한을 바꾼 기록이 있지만 이어지지 않은 쌍
        "relations": {name: int(table[name].sum()) for name in ["recipient_is_provider_key", "provider_is_recipient_key", "shared_key"]},
        "recorded": {"n_provider_recorded": int(table["provider_recorded"].sum()), "n_recipient_recorded": int(table["recipient_recorded"].sum()),
                  "n_both_recorded": int((table["provider_recorded"] & table["recipient_recorded"]).sum())},
    }
    for rule in ["rdh", "sdh"]:                                                   # 고른 쌍 가운데 권한으로 이어진 쌍
        kept = table[table[f"{rule}_kept"]]
        result[f"{rule}_kept"] = {"n": int(len(kept)), "n_either_recorded": int((kept["provider_recorded"] | kept["recipient_recorded"]).sum()),
                                  "n_both_recorded": int((kept["provider_recorded"] & kept["recipient_recorded"]).sum()), "n_linked": int(kept["linked"].sum())}
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- permission-linked pairs of a window: how far they go in RDH and SDH ---")
    parser.add_argument("--chi", type=Path, help="e4 parquet of the window (main bucket width): every delegating pair with defined, merged")
    parser.add_argument("--standing", type=Path, help="p8 parquet of the window: standing pairs")
    parser.add_argument("--rdh", type=Path, help="stage 2 p1 parquet of the window")
    parser.add_argument("--sdh", type=Path, help="stage 2 p2 parquet of the window")
    parser.add_argument("--usdt-history-transfers", type=Path, nargs="+", help="p3 parquets: history windows, the observed window last")
    parser.add_argument("--trx-history-transfers", type=Path, nargs="+", help="p9 parquets of the same windows")
    parser.add_argument("--permission", type=Path, help="account_permission folder of the store (parquet files: account, block, kind, key)")
    parser.add_argument("--window", type=int, help="window number")
    parser.add_argument("--window-size", type=int, default=200_000, help="blocks per window")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: the linked pairs with every column")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    end_block = (args.window + 1) * args.window_size
    keys = pd.concat([pd.read_parquet(file, columns=["account", "block", "kind", "key"], engine="pyarrow") for file in sorted(args.permission.glob("*.parquet"))])
    # 변경 자체는 남기고 (그 계정의 상태를 안다), witness 권한의 key 만 뺀다. 변경마다 owner 권한의 줄이 있으므로 계정이 빠지지 않는다
    keys = keys[keys["kind"] != "witness"]
    state = permission_state(keys, end_block)

    pairs = window_pairs(e4=pd.read_parquet(args.chi, columns=["src", "dst", "defined", "merged"], engine="pyarrow"),
                         standing=pd.read_parquet(args.standing, columns=["src", "dst"], engine="pyarrow"),
                         rdh=pd.read_parquet(args.rdh, engine="pyarrow"), sdh=pd.read_parquet(args.sdh, engine="pyarrow"))
    table = pd.concat([pairs, permission_relations(pairs, state)], axis=1)

    table["direct_transfer"] = direct_transfer_history(table["provider"].to_numpy(np.int64), table["recipient"].to_numpy(np.int64),
                                                       [*args.usdt_history_transfers, *args.trx_history_transfers])
    summary = {"window": args.window, "end_block": end_block, "history_windows": len(args.usdt_history_transfers), "first_permission_block": int(keys["block"].min()),
               "n_accounts_recorded": int(state["account"].nunique()), **summarize(table)}

    create_dir(args.output.parent)
    table[table["linked"]].reset_index(drop=True).to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
