import argparse
import pandas as pd
from pathlib import Path

import numpy as np

from src.paper.make_numbers import Macros, integer, decimal, percent, read_json, pair_key, selected_pair_keys, earlier_pair_keys, seen_earlier

"""e11 (USDT 와 TRX 두 계층의 겹침), e12 (두 걸음 경로, 양 끝의 활동, 생성 기록), e14 (서명 관계), e15 (활성화 관계; --activation 을 줄 때만), e16 (권한 기록과의 대조; --permission 을 줄 때만), e13 과 TRX 판 e6 (상한) 의 산출물을 모아
원고가 쓰는 매크로 파일을 만든다. 쌍은 표 4 와 같은 기준으로 센다: 쌍마다 처음 잰 창에서 한 번, 대조는 그 창에서 뽑은 것만."""

E11_COLUMNS = ["kind", "case", "provider", "recipient", "trx_history_provider_to_recipient", "trx_history_recipient_to_provider",
               "trx_history_common_payee", "next_related"]
E14_COLUMNS = ["provider", "recipient", "provider_signs_recipient", "recipient_signs_provider", "common_usdt_signer",
               "recipient_signs_provider_delegations", "provider_key_signs_recipient", "signer_related_usdt_only", "signer_related",
               "recipient_has_usdt_signer"]
E15_COLUMNS = ["provider", "recipient", "provider_looked_up", "recipient_looked_up", "provider_activator", "recipient_activator",
               "provider_activated_recipient", "recipient_activated_provider", "same_activator", "activation_direct"]

def read_pairs(root: Path, rule: str, windows: list, activation: bool) -> pd.DataFrame:
    """창마다 e12 의 표에 e11 과 e14 의 열을 (activation 이면 e15 의 열도) 붙여 모은다 (표들은 행이 같다)."""
    tables = []
    for w in windows:
        folder = root / f"stage_3_pair_relations/w{w}"
        e12 = pd.read_parquet(folder / f"e12_{rule}_outside_transfers.parquet", engine="pyarrow")
        e11 = pd.read_parquet(folder / f"e11_{rule}_two_layer_overlap.parquet", columns=E11_COLUMNS, engine="pyarrow")
        assert len(e11) == len(e12) and (e11["provider"].to_numpy() == e12["provider"].to_numpy()).all() \
            and (e11["recipient"].to_numpy() == e12["recipient"].to_numpy()).all(), f"창 {w}: e11 과 e12 의 행이 다르다"
        e14 = pd.read_parquet(folder / f"e14_{rule}_signer_relations.parquet", columns=E14_COLUMNS, engine="pyarrow")
        assert len(e14) == len(e12) and (e14["provider"].to_numpy() == e12["provider"].to_numpy()).all() \
            and (e14["recipient"].to_numpy() == e12["recipient"].to_numpy()).all(), f"창 {w}: e14 와 e12 의 행이 다르다"
        parts = [e12, e11.drop(columns=["kind", "case", "provider", "recipient"]), e14.drop(columns=["provider", "recipient"])]
        if activation:
            e15 = pd.read_parquet(folder / f"e15_{rule}_activation_relations.parquet", columns=E15_COLUMNS, engine="pyarrow")
            assert len(e15) == len(e12) and (e15["provider"].to_numpy() == e12["provider"].to_numpy()).all() \
                and (e15["recipient"].to_numpy() == e12["recipient"].to_numpy()).all(), f"창 {w}: e15 와 e12 의 행이 다르다"
            parts.append(e15.drop(columns=["provider", "recipient"]))
        tables.append(pd.concat(parts, axis=1).assign(window=w))
    table = pd.concat(tables, ignore_index=True)
    table["trx_direct_history"] = table["trx_history_provider_to_recipient"] | table["trx_history_recipient_to_provider"]
    table["related_history_trx_direct"] = table["usdt_related_history"] | table["trx_direct_history"]      # TRX 는 직접 이체만 센 판
    table["corroborated"] = table["within_two_hops"] | table["creation_related"] | table["signer_related"]
    table["creator_known"] = (table["provider_creator"] >= 0) | (table["recipient_creator"] >= 0)
    table["both_active"] = table["provider_active"] & table["recipient_active"]
    return table

def pair_numbers(m: Macros, root: Path, windows: list, activation: bool, earlier: np.ndarray = None):
    """earlier (pair_key 들) 를 주면, 그 pair 를 뺀 나머지의 수치도 낸다: <규칙>FreshN, FreshWithinTwoPct, FreshSignerN, FreshSignerPct."""
    for rule, tag in [("rdh", "RDH"), ("sdh", "SDH")]:
        every_window = read_pairs(root, rule, windows, activation)
        is_case = every_window["kind"] == "case"
        m.add(f"{tag}PairWindows", integer(is_case.sum()))
        cases = every_window[is_case].sort_values("window", kind="stable").drop_duplicates(["provider", "recipient"])
        controls = every_window[~is_case].merge(cases[["window", "case"]], on=["window", "case"])
        if earlier is not None:
            fresh = cases[~seen_earlier(cases, earlier)]
            m.add(f"{tag}FreshN", integer(len(fresh)))
            m.add(f"{tag}FreshWithinTwoPct", percent(fresh["within_two_hops"].sum(), len(fresh)))
            m.add(f"{tag}FreshSignerN", integer(fresh["signer_related"].sum()))
            m.add(f"{tag}FreshSignerPct", percent(fresh["signer_related"].sum(), len(fresh)))

        for rows, who in [(cases, tag), (controls, tag + "Ctrl")]:
            n = len(rows)
            share = lambda mask: percent(mask.sum(), n)
            m.add(f"{who}N", integer(n))
            # 직접 이체와 공통 수취인 (e11)
            m.add(f"{who}UsdtPct", share(rows["usdt_related_history"]))
            m.add(f"{who}TrxPct", share(rows["trx_related_history"]))
            m.add(f"{who}TrxDirectPct", share(rows["trx_direct_history"]))
            m.add(f"{who}TrxPtoRPct", share(rows["trx_history_provider_to_recipient"]))
            m.add(f"{who}TrxRtoPPct", share(rows["trx_history_recipient_to_provider"]))
            m.add(f"{who}TrxCommonPct", share(rows["trx_history_common_payee"]))
            m.add(f"{who}BothPct", share(rows["usdt_related_history"] & rows["trx_related_history"]))
            m.add(f"{who}AnyPct", share(rows["related_history"]))
            m.add(f"{who}NonePct", share(~rows["related_history"]))
            m.add(f"{who}AnyTrxDirectPct", share(rows["related_history_trx_direct"]))
            m.add(f"{who}NoneTrxDirectPct", share(~rows["related_history_trx_direct"]))
            # 다음 창의 새 연결: 이력에서 어느 계층으로도 이어진 적 없는 쌍 가운데
            unrelated = rows[~rows["related_history"]]
            m.add(f"{who}NewN", integer(len(unrelated)))
            m.add(f"{who}NewY", integer(unrelated["next_related"].sum()))
            m.add(f"{who}NewPct", percent(unrelated["next_related"].sum(), len(unrelated)))
            # 두 걸음 (e12)
            m.add(f"{who}FunderPct", share(rows["common_funder_history"]))
            m.add(f"{who}ChainPct", share(rows["chain_history"]))
            m.add(f"{who}TwoHopAddedPct", share(rows["within_two_hops"] & ~rows["related_history"]))
            m.add(f"{who}WithinTwoPct", share(rows["within_two_hops"]))
            beyond = rows[~rows["within_two_hops"]]
            m.add(f"{who}BeyondTwoN", integer(len(beyond)))
            m.add(f"{who}BeyondTwoPct", percent(len(beyond), n))
            # 두 걸음 밖 쌍의 양 끝
            m.add(f"{who}BeyondInactiveN", integer((~beyond["both_active"]).sum()))
            m.add(f"{who}BeyondInactivePct", percent((~beyond["both_active"]).sum(), n))
            m.add(f"{who}BeyondActiveN", integer(beyond["both_active"].sum()))
            m.add(f"{who}BeyondActivePct", percent(beyond["both_active"].sum(), n))
            # 생성 기록: 만든 주소를 아는 쌍 가운데 생성 관계가 있는 쌍
            for part, name in [(rows, ""), (rows[rows["within_two_hops"]], "WithinTwo"), (beyond, "BeyondTwo")]:
                m.add(f"{who}{name}CreatorKnownN", integer(part["creator_known"].sum()))
                m.add(f"{who}{name}CreatedN", integer(part["creation_related"].sum()))
            m.add(f"{who}ProviderCreatedRecipientN", integer(rows["provider_created_recipient"].sum()))
            m.add(f"{who}RecipientCreatedProviderN", integer(rows["recipient_created_provider"].sum()))
            m.add(f"{who}SameCreatorN", integer(rows["same_creator"].sum()))
            # 서명 관계 (e14): 한쪽 계정의 key 가 다른 쪽 계정의 거래에 서명한 쌍
            m.add(f"{who}SignerN", integer(rows["signer_related"].sum()))
            m.add(f"{who}SignerPct", share(rows["signer_related"]))
            m.add(f"{who}SignerUsdtOnlyN", integer(rows["signer_related_usdt_only"].sum()))
            m.add(f"{who}SignerUsdtOnlyPct", share(rows["signer_related_usdt_only"]))
            m.add(f"{who}SignerPtoRN", integer(rows["provider_signs_recipient"].sum()))
            m.add(f"{who}SignerRtoPN", integer(rows["recipient_signs_provider"].sum()))
            m.add(f"{who}SignerCommonN", integer(rows["common_usdt_signer"].sum()))
            m.add(f"{who}SignerRtoPDelegationN", integer(rows["recipient_signs_provider_delegations"].sum()))
            m.add(f"{who}SignerProviderKeyN", integer(rows["provider_key_signs_recipient"].sum()))
            # recipient 의 USDT 거래에 다른 계정의 key 가 서명한 적이 있는 쌍 가운데, 그 key 가 provider 의 것인 쌍
            seen = rows[rows["recipient_has_usdt_signer"]]
            m.add(f"{who}SignerSeenN", integer(len(seen)))
            m.add(f"{who}SignerSeenPtoRPct", percent(seen["provider_signs_recipient"].sum(), len(seen)))
            # 두 걸음 밖 쌍의 서명 관계, 서명 관계가 있는 쌍 가운데 두 걸음 밖인 쌍
            m.add(f"{who}BeyondTwoSignerN", integer(beyond["signer_related"].sum()))
            m.add(f"{who}BeyondTwoSignerUsdtOnlyN", integer(beyond["signer_related_usdt_only"].sum()))
            m.add(f"{who}SignerBeyondTwoPct", percent(beyond["signer_related"].sum(), rows["signer_related"].sum()))
            # 위임 밖의 기록 하나 이상과 맞는 쌍, 위임이 유일한 기록인 쌍
            m.add(f"{who}CorroboratedPct", share(rows["corroborated"]))
            m.add(f"{who}OnlyDelegationN", integer((~rows["corroborated"]).sum()))
            m.add(f"{who}OnlyDelegationPct", share(~rows["corroborated"]))
            # 활성화 관계 (e15): 한쪽이 다른 쪽을 활성화한 쌍, 같은 계정이 둘을 활성화한 쌍 (상한 없음)
            if activation:
                assert (rows["provider_looked_up"] & rows["recipient_looked_up"]).all(), f"{who}: 활성화 기록을 조회하지 않은 주소가 있다"
                m.add(f"{who}ActKnownN", integer(((rows["provider_activator"] >= 0) & (rows["recipient_activator"] >= 0)).sum()))
                m.add(f"{who}ActDirectN", integer(rows["activation_direct"].sum()))
                m.add(f"{who}ActDirectPct", share(rows["activation_direct"]))
                m.add(f"{who}ActPtoRN", integer(rows["provider_activated_recipient"].sum()))
                m.add(f"{who}ActRtoPN", integer(rows["recipient_activated_provider"].sum()))
                m.add(f"{who}ActSameN", integer(rows["same_activator"].sum()))
                m.add(f"{who}ActSamePct", share(rows["same_activator"]))
                m.add(f"{who}BeyondTwoActDirectN", integer(beyond["activation_direct"].sum()))
                m.add(f"{who}OnlyDelegationActDirectN", integer((~rows["corroborated"] & rows["activation_direct"]).sum()))

def signer_numbers(m: Macros, root: Path, windows: list):
    """e14 의 요약에서: controller filter 로만 빠진 쌍의 서명 관계 (창마다 센 것), USDT 쪽에서 가장 큰 key."""
    for rule, tag in [("rdh", "RDH"), ("sdh", "SDH")]:
        summaries = [read_json(root / f"stage_3_pair_relations/w{w}/e14_{rule}_signer_relations_summary.json") for w in windows]
        removed = [s["removed_as_fleet"] for s in summaries]
        m.add(f"{tag}FleetRemovedN", integer(sum(r["n_pairs"] for r in removed)))
        m.add(f"{tag}FleetRemovedSignerN", integer(sum(r["n_signer_related"] for r in removed)))
        m.add(f"{tag}FleetRemovedSignerUsdtOnlyN", integer(sum(r["n_signer_related_usdt_only"] for r in removed)))
    keys = [read_json(root / f"stage_3_pair_relations/w{w}/e14_rdh_signer_relations_summary.json")["usdt_keys"] for w in windows]
    m.add("UsdtKeyLargest", integer(max(k["largest_key_size"] for k in keys)))

PERMISSION_RULES = [("delegation", "Any"), ("direct_transfer", "Transfer"), ("merged", "Merged"), ("rdh", "RDH"),
                    ("standing", "Standing"), ("exclusive", "Exclusive"), ("sdh", "SDH"), ("rdh_or_sdh", "Either")]
PERMISSION_CROSS = [("transfer_selected", "CrossBoth"), ("transfer_not_selected", "CrossTransferOnly"),
                    ("no_transfer_selected", "CrossSelectedOnly"), ("no_transfer_not_selected", "CrossNeither")]
E16_COLUMNS = ["provider", "recipient", "rdh_kept", "sdh_kept", "recipient_is_provider_key", "provider_is_recipient_key"]

def share_text(value: float) -> str:
    """이미 백분율인 값을 percent 와 같은 자릿수로 적는다."""
    return percent(value, 100.0)

def times_text(ratio: float) -> str:
    """배수. 10 미만이면 소수 1자리, 그 이상은 정수."""
    return decimal(ratio, 1) if ratio < 10 else integer(round(ratio))

def permission_numbers(m: Macros, root: Path, windows: list, earlier: np.ndarray = None):
    """e16 의 요약에서, 모집단의 쌍 전부를 놓고 센 것 (권한 기록이 블록 0 부터 있으므로 모든 쌍에서 권한 관계가 정해진다).
    창마다 센 수를 더한다 (같은 쌍이 여러 창에 있으면 창마다 센다).

    규칙마다 (Perm<규칙>...) : 고른 쌍의 수 N, 그 가운데 권한으로 이어진 쌍 LinkedN / LinkedPct,
        그 비율이 모집단 전체의 비율의 몇 배인가 Times, 한쪽이 다른 쪽의 key 인 쌍 KeyN / KeyPct,
        권한으로 이어진 쌍 가운데 이 규칙이 고른 비율 FoundPct, 한쪽이 다른 쪽의 key 인 쌍 가운데 고른 비율 KeyFoundPct
    직접 이체가 있는가 x RDH 나 SDH 가 골랐는가 (PermCross...) : 칸마다 N, LinkedN, LinkedPct
    창별 범위 : 모집단 전체와 RDH-or-SDH 의 LinkedPct, KeyFoundPct 의 Med / Min / Max
    서로 다른 쌍으로 센 것 (PermDistinct...) : e16 의 쌍 표 (권한으로 이어진 쌍만 들어 있다) 에서
    earlier (pair_key 들) 를 주면, RDH 나 SDH 가 고른 pair 가운데 그 pair 를 뺀 나머지를 창마다 센 것 (PermFreshEither...) : N, LinkedN, LinkedPct, Times.
        Times 의 분모는 위와 같은 모집단 전체의 비율이다 (모집단은 다시 거르지 않는다).
    """
    folder = lambda w: root / f"stage_3_pair_relations/w{w}"
    summaries = [read_json(folder(w) / "e16_permission_recall_summary.json") for w in windows]
    total = lambda name, field: sum(summary["rules_all"][name][field] for summary in summaries)
    n_all, linked, direct_key = total("delegation", "n"), total("delegation", "n_linked"), total("delegation", "n_direct_key")
    m.add("PermLinkedN", integer(linked))
    m.add("PermKeyN", integer(direct_key))
    m.add("PermKeyOfLinkedPct", percent(direct_key, linked))                       # 권한으로 이어진 쌍 가운데 한쪽이 다른 쪽의 key 인 것
    for name, tag in PERMISSION_RULES:
        n, n_linked, n_key = total(name, "n"), total(name, "n_linked"), total(name, "n_direct_key")
        m.add(f"Perm{tag}N", integer(n))
        m.add(f"Perm{tag}LinkedN", integer(n_linked))
        m.add(f"Perm{tag}LinkedPct", percent(n_linked, n))
        m.add(f"Perm{tag}Times", times_text((n_linked / n) / (linked / n_all)))
        m.add(f"Perm{tag}KeyN", integer(n_key))
        m.add(f"Perm{tag}KeyPct", percent(n_key, n))
        m.add(f"Perm{tag}FoundPct", percent(n_linked, linked))
        m.add(f"Perm{tag}KeyFoundPct", percent(n_key, direct_key))
    m.add("PermEitherKeyOfLinkedPct", percent(total("rdh_or_sdh", "n_direct_key"), total("rdh_or_sdh", "n_linked")))

    for name, tag in PERMISSION_CROSS:
        n = sum(summary["cross_all"][name]["n"] for summary in summaries)
        n_linked = sum(summary["cross_all"][name]["n_linked"] for summary in summaries)
        m.add(f"Perm{tag}N", integer(n))
        m.add(f"Perm{tag}LinkedN", integer(n_linked))
        m.add(f"Perm{tag}LinkedPct", percent(n_linked, n))

    by_window = lambda name, top, bottom: [100.0 * summary["rules_all"][name][top] / bottom(summary) for summary in summaries]
    m.add_range("PermAnyLinkedPct", by_window("delegation", "n_linked", lambda s: s["rules_all"]["delegation"]["n"]), share_text)
    m.add_range("PermEitherLinkedPct", by_window("rdh_or_sdh", "n_linked", lambda s: s["rules_all"]["rdh_or_sdh"]["n"]), share_text)
    m.add_range("PermEitherKeyFoundPct", by_window("rdh_or_sdh", "n_direct_key", lambda s: s["rules_all"]["delegation"]["n_direct_key"]), share_text)

    pairs = pd.concat([pd.read_parquet(folder(w) / "e16_permission_recall.parquet", columns=E16_COLUMNS, engine="pyarrow") for w in windows],
                      ignore_index=True)
    pairs["rdh"] = pairs["rdh_kept"].fillna(False).astype(bool)
    pairs["sdh"] = pairs["sdh_kept"].fillna(False).astype(bool)
    pairs["key"] = pairs["recipient_is_provider_key"] | pairs["provider_is_recipient_key"]
    distinct = pairs.groupby(["provider", "recipient"])[["rdh", "sdh", "key"]].any()      # 쌍마다: 어느 창에서든 그랬는가
    selected = distinct["rdh"] | distinct["sdh"]
    m.add("PermDistinctLinkedN", integer(len(distinct)))
    m.add("PermDistinctKeyN", integer(distinct["key"].sum()))
    m.add("PermDistinctEitherLinkedN", integer(selected.sum()))
    m.add("PermDistinctRDHLinkedN", integer(distinct["rdh"].sum()))
    m.add("PermDistinctSDHLinkedN", integer(distinct["sdh"].sum()))
    m.add("PermDistinctEitherKeyN", integer((selected & distinct["key"]).sum()))
    m.add("PermDistinctEitherKeyFoundPct", percent((selected & distinct["key"]).sum(), distinct["key"].sum()))

    if earlier is not None:
        # 고른 pair 전부 (창마다) 는 stage 2 의 pair 표에서, 그 가운데 권한으로 이어진 것은 e16 의 쌍 표에서 센다
        selected_by_window = [selected_pair_keys(root, w) for w in windows]
        linked_selected = pairs[pairs["rdh"] | pairs["sdh"]]
        assert sum(len(keys) for keys in selected_by_window) == total("rdh_or_sdh", "n"), "stage 2 의 pair 수가 e16 의 요약과 다르다"
        assert len(linked_selected) == total("rdh_or_sdh", "n_linked"), "e16 의 쌍 표가 요약과 다르다"
        n_fresh = sum(int((~np.isin(keys, earlier)).sum()) for keys in selected_by_window)
        n_fresh_linked = int((~seen_earlier(linked_selected, earlier)).sum())
        m.add("PermFreshEitherN", integer(n_fresh))
        m.add("PermFreshEitherLinkedN", integer(n_fresh_linked))
        m.add("PermFreshEitherLinkedPct", percent(n_fresh_linked, n_fresh))
        m.add("PermFreshEitherTimes", times_text((n_fresh_linked / n_fresh) / (linked / n_all)))

def per_one(n: int, n_hit: int) -> str:
    """n / n_hit. 10 미만이면 소수 1자리, 그 이상은 정수."""
    if n_hit == 0:
        return "--"
    return decimal(n / n_hit, 1) if n / n_hit < 10 else integer(round(n / n_hit))

def cap_numbers(m: Macros, root: Path, cap_windows: list, windows: list):
    """상한과 분리도: TRX 의 수취인 상한 (e6), 두 계층의 자금원 상한 (e13), 만든 주소의 상한 (e12)."""
    s3 = lambda w: root / f"stage_3_pair_relations/w{w}"
    for name, pattern in [("TrxPayeeCap", "e6_trx_hub_cap_summary.json"), ("UsdtFunderCap", "e13_usdt_funder_cap_summary.json"),
                          ("TrxFunderCap", "e13_trx_funder_cap_summary.json")]:
        summaries = [read_json(s3(w) / pattern) for w in cap_windows]
        m.add_range(name, [s["H"] for s in summaries], integer)
        m.add_range(name + "Sep", [s["separability"] for s in summaries], decimal)
    creator = [read_json(s3(w) / "e12_rdh_outside_transfers_summary.json")["creator_cap"] for w in windows]
    m.add_range("CreatorCap", [c["cap"] for c in creator], integer)
    m.add_range("CreatorCapSep", [c["separability"] for c in creator], decimal)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- paper: e11, e12, e13, e14, e15 outputs -> macros ---")
    parser.add_argument("--data-root", type=Path, help="data/pipeline")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window of e11 / e12")
    parser.add_argument("--history-windows", type=int, help="number of history windows of e11 (the caps of these windows are read too)")
    parser.add_argument("--prefix", type=str, default="Tl", help="prefix of every macro name (letters only)")
    parser.add_argument("--activation", action="store_true", help="also read e15 (activation relations) and write its macros")
    parser.add_argument("--permission", action="store_true", help="also read e16 (permission records) and write its macros")
    parser.add_argument("--earlier-windows", type=int, nargs=2, help="first and last window of an earlier period: also report the pairs that were not RDH or SDH pairs in it")
    parser.add_argument("-o", "--output", type=Path, help="output tex file")
    args = parser.parse_args()

    windows = list(range(args.windows[0], args.windows[1] + 1))
    cap_windows = list(range(windows[0] - args.history_windows + 1, windows[-1] + 1))      # 이력에 쓰인 창 전부

    m = Macros(args.prefix)
    m.add("WinFirst", str(windows[0]))
    m.add("WinLast", str(windows[-1]))
    m.add("NWin", str(len(windows)))
    earlier = earlier_pair_keys(args.data_root, list(range(args.earlier_windows[0], args.earlier_windows[1] + 1))) if args.earlier_windows else None
    pair_numbers(m, args.data_root, windows, args.activation, earlier)
    signer_numbers(m, args.data_root, windows)
    if args.permission:
        permission_numbers(m, args.data_root, windows, earlier)
    cap_numbers(m, args.data_root, cap_windows, windows)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    header = "% generated by src/paper/make_numbers_two_layer.py from the pipeline outputs -- do not edit by hand\n"
    args.output.write_text(header + "\n".join(m.lines) + "\n", encoding="utf-8")
    print(f"{len(m.lines)} macros -> {args.output}")
