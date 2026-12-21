import argparse
import pandas as pd
from pathlib import Path

from src.paper.make_numbers import Macros, integer, decimal, percent, read_json

"""e11 (USDT 와 TRX 두 계층의 겹침), e12 (두 걸음 경로, 양 끝의 활동, 생성 기록), e13 과 TRX 판 e6 (상한) 의 산출물을 모아
원고가 쓰는 매크로 파일을 만든다. 쌍은 표 4 와 같은 기준으로 센다: 쌍마다 처음 잰 창에서 한 번, 대조는 그 창에서 뽑은 것만."""

E11_COLUMNS = ["kind", "case", "provider", "recipient", "trx_history_provider_to_recipient", "trx_history_recipient_to_provider",
               "trx_history_common_payee", "next_related"]

def read_pairs(root: Path, rule: str, windows: list) -> pd.DataFrame:
    """창마다 e12 의 표에 e11 의 열을 붙여 모은다 (두 표는 행이 같다)."""
    tables = []
    for w in windows:
        folder = root / f"stage_3_lp_features/w{w}"
        e12 = pd.read_parquet(folder / f"e12_{rule}_outside_transfers.parquet", engine="pyarrow")
        e11 = pd.read_parquet(folder / f"e11_{rule}_two_layer_overlap.parquet", columns=E11_COLUMNS, engine="pyarrow")
        assert len(e11) == len(e12) and (e11["provider"].to_numpy() == e12["provider"].to_numpy()).all() \
            and (e11["recipient"].to_numpy() == e12["recipient"].to_numpy()).all(), f"창 {w}: e11 과 e12 의 행이 다르다"
        tables.append(pd.concat([e12, e11.drop(columns=["kind", "case", "provider", "recipient"])], axis=1).assign(window=w))
    table = pd.concat(tables, ignore_index=True)
    table["trx_direct_history"] = table["trx_history_provider_to_recipient"] | table["trx_history_recipient_to_provider"]
    table["related_history_trx_direct"] = table["usdt_related_history"] | table["trx_direct_history"]      # TRX 는 직접 이체만 센 판
    table["corroborated"] = table["within_two_hops"] | table["creation_related"]
    table["creator_known"] = (table["provider_creator"] >= 0) | (table["recipient_creator"] >= 0)
    table["both_active"] = table["provider_active"] & table["recipient_active"]
    return table

def pair_numbers(m: Macros, root: Path, windows: list):
    for rule, tag in [("rdh", "RDH"), ("sdh", "SDH")]:
        every_window = read_pairs(root, rule, windows)
        is_case = every_window["kind"] == "case"
        m.add(f"{tag}PairWindows", integer(is_case.sum()))
        cases = every_window[is_case].sort_values("window", kind="stable").drop_duplicates(["provider", "recipient"])
        controls = every_window[~is_case].merge(cases[["window", "case"]], on=["window", "case"])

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
            # 위임 밖의 기록 하나 이상과 맞는 쌍, 위임이 유일한 기록인 쌍
            m.add(f"{who}CorroboratedPct", share(rows["corroborated"]))
            m.add(f"{who}OnlyDelegationN", integer((~rows["corroborated"]).sum()))
            m.add(f"{who}OnlyDelegationPct", share(~rows["corroborated"]))

def cap_numbers(m: Macros, root: Path, cap_windows: list, windows: list):
    """상한과 분리도: TRX 의 수취인 상한 (e6), 두 계층의 자금원 상한 (e13), 만든 주소의 상한 (e12)."""
    s3 = lambda w: root / f"stage_3_lp_features/w{w}"
    for name, pattern in [("TrxPayeeCap", "e6_trx_hub_cap_summary.json"), ("UsdtFunderCap", "e13_usdt_funder_cap_summary.json"),
                          ("TrxFunderCap", "e13_trx_funder_cap_summary.json")]:
        summaries = [read_json(s3(w) / pattern) for w in cap_windows]
        m.add_range(name, [s["H"] for s in summaries], integer)
        m.add_range(name + "Sep", [s["separability"] for s in summaries], decimal)
    creator = [read_json(s3(w) / "e12_rdh_outside_transfers_summary.json")["creator_cap"] for w in windows]
    m.add_range("CreatorCap", [c["cap"] for c in creator], integer)
    m.add_range("CreatorCapSep", [c["separability"] for c in creator], decimal)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- paper: e11, e12, e13 outputs -> macros ---")
    parser.add_argument("--data-root", type=Path, help="data/pipeline")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window of e11 / e12")
    parser.add_argument("--history-windows", type=int, help="number of history windows of e11 (the caps of these windows are read too)")
    parser.add_argument("--prefix", type=str, default="Tl", help="prefix of every macro name (letters only)")
    parser.add_argument("-o", "--output", type=Path, help="output tex file")
    args = parser.parse_args()

    windows = list(range(args.windows[0], args.windows[1] + 1))
    cap_windows = list(range(windows[0] - args.history_windows + 1, windows[-1] + 1))      # 이력에 쓰인 창 전부

    m = Macros(args.prefix)
    m.add("WinFirst", str(windows[0]))
    m.add("WinLast", str(windows[-1]))
    m.add("NWin", str(len(windows)))
    pair_numbers(m, args.data_root, windows)
    cap_numbers(m, args.data_root, cap_windows, windows)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    header = "% generated by src/paper/make_numbers_two_layer.py from the pipeline outputs -- do not edit by hand\n"
    args.output.write_text(header + "\n".join(m.lines) + "\n", encoding="utf-8")
    print(f"{len(m.lines)} macros -> {args.output}")
