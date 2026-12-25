import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

"""파이프라인 산출물(창별 요약)을 모아 원고가 쓰는 숫자 매크로 파일(numbers.tex)을 만든다.
원고에는 숫자를 직접 적지 않고 여기서 만든 매크로만 쓴다."""

# ---- 숫자를 원고 표기로 ----

def integer(x) -> str:
    return f"{int(round(x)):,}".replace(",", "{,}")

def decimal(x, digits=2) -> str:
    return f"{x:.{digits}f}"

def percent(part, whole) -> str:
    """백분율. 큰 값은 소수 1자리, 작은 값은 자릿수를 늘린다."""
    if whole == 0:
        return "--"
    value = 100.0 * part / whole
    if value >= 10:
        return f"{value:.1f}"
    if value >= 0.1:
        return f"{value:.2f}"
    return f"{value:.3f}"

class Macros:
    def __init__(self, prefix: str = ""):
        self.lines = []
        self.prefix = prefix          # 다른 창 범위의 숫자를 같은 원고에 넣을 때 이름 앞에 붙인다 (예: Cf)
    def add(self, name: str, value: str):
        name = self.prefix + name
        assert name.isalpha(), f"매크로 이름에는 글자만 쓸 수 있다: {name}"
        self.lines.append(f"\\newcommand{{\\{name}}}{{{value}}}")
    def add_range(self, name: str, values, fmt):
        """중앙값, 최솟값, 최댓값을 Med / Min / Max 로 붙여 넣는다."""
        values = np.asarray([v for v in values if v is not None], dtype=float)
        self.add(name + "Med", fmt(np.median(values)))
        self.add(name + "Min", fmt(values.min()))
        self.add(name + "Max", fmt(values.max()))

def read_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def blocks_as_text(blocks: list) -> str:
    """[200, 600] -> '200, 600' 꼴의 나열 (마지막은 and)."""
    words = [integer(b) for b in blocks]
    if len(words) <= 1:
        return "".join(words)
    return ", ".join(words[:-1]) + " and " + words[-1]

# ---- 단계별로 모으기 ----

def pair_key(provider, recipient) -> np.ndarray:
    """(provider, recipient) 를 정수 하나로. 주소 id 는 2^31 보다 작다."""
    return (np.asarray(provider, dtype=np.int64) << 32) | np.asarray(recipient, dtype=np.int64)

def selected_pair_keys(root: Path, window: int) -> np.ndarray:
    """그 창의 RDH pair 와 SDH pair (filter 를 통과한 것) 의 pair_key. 두 규칙에 다 든 pair 는 한 번."""
    folder = root / f"stage_2_heuristic_component/w{window}"
    keys = []
    for name in ("p1_rdh_pairs.parquet", "p2_sdh_pairs.parquet"):
        table = pd.read_parquet(folder / name, columns=["src", "dst", "kept"], engine="pyarrow")
        table = table[table["kept"]]
        keys.append(pair_key(table["src"].to_numpy(), table["dst"].to_numpy()))
    return np.unique(np.concatenate(keys))

def earlier_pair_keys(root: Path, windows: list) -> np.ndarray:
    """windows 가운데 어느 한 창에서라도 RDH pair 나 SDH pair 였던 pair 의 pair_key (정렬됨)."""
    return np.unique(np.concatenate([selected_pair_keys(root, w) for w in windows]))

def seen_earlier(table: pd.DataFrame, earlier: np.ndarray) -> np.ndarray:
    """table (provider, recipient) 의 줄마다: 그 pair 가 earlier 에 있는가."""
    return np.isin(pair_key(table["provider"].to_numpy(), table["recipient"].to_numpy()), earlier)

def threshold_numbers(m: Macros, root: Path, windows: list, bucket: int):
    s0 = lambda w: root / f"stage_0_dataset/w{w}"
    s1 = lambda w: root / f"stage_1_rdh_thresholds/w{w}"
    s3 = lambda w: root / f"stage_3_pair_relations/w{w}"

    e2 = [read_json(s1(w) / "e2_menuness_summary.json") for w in windows]
    e3 = [read_json(s1(w) / "e3_flashness_summary.json") for w in windows]
    e4 = [read_json(s1(w) / f"e4_W{bucket}_exclusivity_summary.json") for w in windows]
    e5 = [read_json(s1(w) / "e5_controller_summary.json") for w in windows]
    e6 = [read_json(s3(w) / "e6_hub_cap_summary.json") for w in windows]
    e8 = [read_json(s1(w) / "e8_exclusivity_axes_summary.json") for w in windows]

    # pairing 되지 않은 위임(dur < 0)의 비율, 지연 구간 기준
    unpaired = []
    for w in windows:
        counts = pd.read_parquet(s0(w) / "p2_lagged_prov_dur_count.parquet", columns=["dur", "count"])
        unpaired.append(100 * counts.loc[counts["dur"] < 0, "count"].sum() / counts["count"].sum())
    m.add_range("UnpairedShare", unpaired, lambda x: decimal(x, 1))
    # 분리도가 균등 분포 기준(0.75)을 넘는 창의 수
    above = lambda values: str(sum(v > 0.75 for v in values))
    m.add("ChiOutSepAboveRef", above([x["chi_out"]["separability"] for x in e8]))
    m.add("FlashBoundSepAboveRef", above([x["flash_separability"] for x in e3]))
    m.add("RecipProvSepAboveRef", above([x["recipient_count_by_provider"]["separability"] for x in e8]))
    degrees = [int(pd.read_csv(s0(w) / "e1_menu_selection_results.csv")["chosen_degree"].iloc[0]) for w in windows]   # 창마다 한 값
    m.add_range("MenuDegree", degrees, integer)
    m.add_range("DelegPerWin", [x["n_delegations"] for x in e4], integer)
    m.add_range("PairsPerWin", [x["n_pairs"] for x in e4], integer)
    m.add_range("PairsDefined", [x["n_defined_pairs"] for x in e4], integer)
    m.add_range("ProvidersPerWin", [x["n_providers_in_window"] for x in e5], integer)

    # 메뉴: 창의 절반 넘게 선정된 후보
    selected = pd.Series([menu for x in e2 for menu in x["selected_menus"]]).value_counts()
    majority = sorted(int(menu) for menu, n in selected.items() if n > len(windows) / 2)
    m.add("MenuMajorityList", blocks_as_text(majority))
    m.add_range("MenuSelectedCount", [len(x["selected_menus"]) for x in e2], integer)

    m.add_range("MuZero", [x["mu_0"] for x in e2], decimal)
    m.add_range("MuSep", [x["separability"] for x in e2], decimal)
    m.add_range("FlashBound", [x["flash_boundary"] for x in e3], integer)
    m.add_range("FlashBoundSep", [x["flash_separability"] for x in e3], decimal)
    m.add_range("PhiZero", [x["phi_0"] for x in e3], decimal)
    m.add_range("PhiSep", [x["phi_separability"] for x in e3], decimal)
    m.add_range("ProvidersForThreshold", [x["n_used_for_threshold"] for x in e2], integer)

    # 위임 건수 기준 비율 (지연 캐시의 제공자별 표에서)
    menu_share, flash_share = [], []
    for w in windows:
        mu = pd.read_parquet(s1(w) / "e2_menuness_by_provider.parquet", columns=["n_total", "n_menu"])
        phi = pd.read_parquet(s1(w) / "e3_flashness_by_provider.parquet", columns=["n_total", "n_flash"])
        menu_share.append(100.0 * mu["n_menu"].sum() / mu["n_total"].sum())
        flash_share.append(100.0 * phi["n_flash"].sum() / phi["n_total"].sum())
    m.add_range("MenuDelegShare", menu_share, lambda v: decimal(v, 1))
    m.add_range("FlashDelegShare", flash_share, lambda v: decimal(v, 1))

    m.add_range("CtrlC", [x["c"] for x in e5], integer)
    m.add_range("CtrlSep", [x["separability"] for x in e5], decimal)
    m.add_range("CtrlExclProvShare", [100.0 * x["n_excluded_in_window"] / x["n_providers_in_window"] for x in e5], lambda v: decimal(v, 1))
    m.add_range("CtrlExclDelegShare", [100.0 * x["delegation_share_excluded"] for x in e5], lambda v: decimal(v, 1))
    m.add_range("ProvidersWithSizeShare", [100.0 * x["n_providers"] / x["n_providers_in_window"] for x in e5], lambda v: decimal(v, 1))

    m.add_range("HubCap", [x["H"] for x in e6], integer)
    m.add_range("HubSep", [x["separability"] for x in e6], decimal)

    m.add_range("ChiInSep", [x["chi_in"]["separability"] for x in e8], decimal)
    m.add_range("ChiInCut", [x["chi_in"]["upper"] for x in e8], decimal)
    m.add_range("ChiOutSep", [x["chi_out"]["separability"] for x in e8], decimal)
    m.add_range("RecipProvSep", [x["recipient_count_by_provider"]["separability"] for x in e8], decimal)
    m.add_range("RecipRelSep", [x["recipient_count_by_relation"]["separability"] for x in e8], decimal)
    m.add_range("ChiInPairs", [x["n_pairs_chi_in_above_threshold"] for x in e8], integer)

def heuristic_numbers(m: Macros, root: Path, windows: list):
    s2 = lambda w: root / f"stage_2_heuristic_component/w{w}"
    rdh = [read_json(s2(w) / "p1_rdh_pairs_summary.json") for w in windows]
    sdh = [read_json(s2(w) / "p2_sdh_pairs_summary.json") for w in windows]

    m.add_range("RDHMerged", [x["n_merged_pairs"] for x in rdh], integer)
    m.add_range("RDHMenu", [x["n_menu"] for x in rdh], integer)
    m.add_range("RDHFlash", [x["n_flash"] for x in rdh], integer)
    m.add_range("RDHFleet", [x["n_fleet"] for x in rdh], integer)
    m.add_range("RDHKept", [x["n_kept_pairs"] for x in rdh], integer)
    m.add_range("RDHFilteredShare", [100.0 * (x["n_merged_pairs"] - x["n_kept_pairs"]) / x["n_merged_pairs"] for x in rdh], lambda v: decimal(v, 1))

    m.add_range("SDHStanding", [x["n_standing_pairs"] for x in sdh], integer)
    m.add_range("SDHExclusive", [x["n_exclusive_pairs"] for x in sdh], integer)
    m.add_range("SDHFiltered", [x["n_exclusive_pairs"] - x["n_kept_pairs"] for x in sdh], integer)
    m.add_range("SDHKept", [x["n_kept_pairs"] for x in sdh], integer)
    m.add_range("SDHNoMuShare", [100.0 * x["n_without_mu"] / x["n_exclusive_pairs"] for x in sdh], lambda v: decimal(v, 1))
    m.add_range("SDHNoSizeShare", [100.0 * x["n_without_size"] / x["n_exclusive_pairs"] for x in sdh], lambda v: decimal(v, 1))

    # standing pair 가 한 provider 에 몰려 있는 정도: 창마다, standing recipient 가 가장 많은 provider 의 pair 가 standing pair 전체에서 차지하는 몫(%)
    def largest_provider_share(w) -> float:
        providers = pd.read_parquet(s2(w) / "p2_sdh_pairs.parquet", columns=["src"])["src"]
        return 100.0 * providers.value_counts().iloc[0] / len(providers)
    m.add_range("SDHLargestProviderShare", [largest_provider_share(w) for w in windows], lambda v: decimal(v, 0))

    # 두 규칙의 겹침, 다음 창까지의 지속, 서로 다른 쌍 수
    def kept_pairs(w, name):
        table = pd.read_parquet(s2(w) / name, columns=["src", "dst", "kept"])
        return set(map(tuple, table.loc[table["kept"], ["src", "dst"]].to_numpy()))
    rdh_sets = [kept_pairs(w, "p1_rdh_pairs.parquet") for w in windows]
    sdh_sets = [kept_pairs(w, "p2_sdh_pairs.parquet") for w in windows]
    m.add_range("BothKept", [len(a & b) for a, b in zip(rdh_sets, sdh_sets)], integer)
    m.add_range("RDHPersist", [100.0 * len(a & b) / len(a) for a, b in zip(rdh_sets[:-1], rdh_sets[1:])], lambda v: decimal(v, 1))
    m.add_range("SDHPersist", [100.0 * len(a & b) / len(a) for a, b in zip(sdh_sets[:-1], sdh_sets[1:])], lambda v: decimal(v, 1))
    m.add("RDHDistinctPairs", integer(len(set().union(*rdh_sets))))
    m.add("SDHDistinctPairs", integer(len(set().union(*sdh_sets))))

def overlap_numbers(m: Macros, root: Path, windows: list, earlier: np.ndarray = None):
    """earlier (pair_key 들) 를 주면, 그 pair 를 뺀 나머지 (Fresh) 의 수치도 낸다:
    Ov<규칙>EarlierN 빠진 pair 수, Ov<규칙>FreshN 남은 pair 수, Ov<규칙>FreshPct 남은 pair 의 이력 연결 비율,
    Ov<규칙>FreshCtrlMaxPct 그 pair 들의 대조 가운데 큰 쪽, New<규칙>FreshPct 이력에 연결이 없던 것 가운데 다음 창에 연결된 비율."""
    s3 = lambda w: root / f"stage_3_pair_relations/w{w}"
    m.add("OverlapWinFirst", str(windows[0]))
    m.add("OverlapWinLast", str(windows[-1]))
    m.add("OverlapNWin", str(len(windows)))
    m.add("HistoryWindows", str(read_json(s3(windows[0]) / "e7_rdh_transfer_overlap_summary.json")["history_windows"]))
    m.add("NControls", str(read_json(s3(windows[0]) / "e7_rdh_transfer_overlap_summary.json")["n_controls"]))

    overlap_controls, new_controls = [], []       # 대조 쌍의 (건수, 전체) — 규칙·대조 종류를 통틀어 가장 큰 비율을 본문에 쓴다
    def largest(shares) -> str:
        part, whole = max(shares, key=lambda s: s[0] / s[1])
        return percent(part, whole)

    for rule, tag in [("rdh", "RDH"), ("sdh", "SDH")]:
        tables = [pd.read_parquet(s3(w) / f"e7_{rule}_transfer_overlap.parquet").assign(window=w) for w in windows]
        every_window = pd.concat(tables, ignore_index=True)
        m.add(f"Ov{tag}PairWindows", integer((every_window["kind"] == "case").sum()))
        # 같은 쌍이 여러 창에서 잡히므로, 쌍마다 처음 잰 창의 결과만 쓴다
        is_case = every_window["kind"] == "case"
        cases = every_window[is_case].sort_values("window", kind="stable").drop_duplicates(["provider", "recipient"])
        # 대조 쌍은 그 쌍이 처음 관찰된 창에서 뽑은 것만 쓴다 (쌍마다 같은 수의 대조)
        controls = every_window[~is_case].merge(cases[["window", "case"]], on=["window", "case"])
        table = pd.concat([cases, controls], ignore_index=True)
        rule_overlap, rule_new = [], []
        for kind, suffix in [("case", ""), ("control_recipient", "CtrlR"), ("control_provider", "CtrlP")]:
            rows = table[table["kind"] == kind]
            unrelated = rows[~rows["related_history"]]
            m.add(f"Ov{tag}{suffix}N", integer(len(rows)))
            m.add(f"Ov{tag}{suffix}Rel", integer(rows["related_history"].sum()))
            m.add(f"Ov{tag}{suffix}Pct", percent(rows["related_history"].sum(), len(rows)))
            m.add(f"New{tag}{suffix}N", integer(len(unrelated)))
            m.add(f"Ov{tag}{suffix}UnconnPct", percent(len(unrelated), len(rows)))
            m.add(f"New{tag}{suffix}Y", integer(unrelated["next_related"].sum()))
            m.add(f"New{tag}{suffix}Pct", percent(unrelated["next_related"].sum(), len(unrelated)))
            m.add(f"New{tag}{suffix}Common", integer(unrelated["next_common_payee"].sum()))
            if kind != "case":
                rule_overlap.append((rows["related_history"].sum(), len(rows)))
                rule_new.append((unrelated["next_related"].sum(), len(unrelated)))
        m.add(f"Ov{tag}CtrlMaxPct", largest(rule_overlap))
        if earlier is not None:
            fresh = cases[~seen_earlier(cases, earlier)]
            fresh_controls = controls.merge(fresh[["window", "case"]], on=["window", "case"])
            unrelated = fresh[~fresh["related_history"]]
            m.add(f"Ov{tag}EarlierN", integer(len(cases) - len(fresh)))
            m.add(f"Ov{tag}FreshN", integer(len(fresh)))
            m.add(f"Ov{tag}FreshPct", percent(fresh["related_history"].sum(), len(fresh)))
            m.add(f"Ov{tag}FreshCtrlMaxPct", largest([(rows["related_history"].sum(), len(rows)) for _, rows in fresh_controls.groupby("kind")]))
            m.add(f"New{tag}FreshPct", percent(unrelated["next_related"].sum(), len(unrelated)))
        m.add(f"New{tag}CtrlMaxPct", largest(rule_new))
        overlap_controls += rule_overlap
        new_controls += rule_new
        case = table[table["kind"] == "case"]
        new = case[~case["related_history"] & case["next_related"]]
        p2r, r2p = new["next_provider_to_recipient"], new["next_recipient_to_provider"]
        m.add(f"New{tag}Direct", integer((p2r | r2p).sum()))
        m.add(f"New{tag}CommonOnly", integer((~(p2r | r2p)).sum()))
        m.add(f"New{tag}ProvToRecip", integer((p2r & ~r2p).sum()))
        m.add(f"New{tag}RecipToProv", integer((~p2r & r2p).sum()))
        m.add(f"New{tag}BothDir", integer((p2r & r2p).sum()))
        # 창별 새 관계 건수의 범위
        m.add_range(f"New{tag}PerWin", [int((~t["related_history"] & t["next_related"] & (t["kind"] == "case")).sum()) for t in tables], integer)
    m.add("OvCtrlMaxPct", largest(overlap_controls))
    m.add("NewCtrlMaxPct", largest(new_controls))

GROUPS = [   # e9 의 집단 이름 -> 매크로 이름
    ("rdh", "RDH"), ("merged_filtered", "MergedFiltered"), ("repeated_out_only", "OutOnly"), ("repeated_in_only", "InOnly"),
    ("repeated_neither", "Neither"), ("single_bucket", "Single"),
    ("sdh", "SDH"), ("exclusive_filtered", "ExclFiltered"), ("standing_not_exclusive", "NotExcl"),
]
REPEATED_GROUPS = ["rdh", "merged_filtered", "repeated_out_only", "repeated_in_only", "repeated_neither", "single_bucket"]

def group_numbers(m: Macros, root: Path, windows: list):
    """e9: 모든 위임 쌍을 집단으로 나눠 잰 겹침. 창을 합친 값 (쌍-창 기준)."""
    summaries = [read_json(root / f"stage_3_pair_relations/w{w}" / "e9_overlap_by_group_summary.json") for w in windows]
    m.add("GrpMaxPairs", integer(summaries[0]["max_pairs_per_group"]))
    total = lambda name, key: sum(s["groups"][name][key] for s in summaries)
    for name, tag in GROUPS:
        measured, related = total(name, "n_measured"), total(name, "n_related_history")
        by_window = [100 * s["groups"][name]["n_related_history"] / s["groups"][name]["n_measured"] for s in summaries]
        m.add(f"Grp{tag}Pairs", integer(round(total(name, "n_group") / len(windows))))
        m.add(f"Grp{tag}Ov", percent(related, measured))
        m.add(f"Grp{tag}OvMin", decimal(min(by_window), 1))
        m.add(f"Grp{tag}OvMax", decimal(max(by_window), 1))
        m.add(f"Grp{tag}PtoR", percent(total(name, "n_history_provider_to_recipient"), related))
        m.add(f"Grp{tag}RtoP", percent(total(name, "n_history_recipient_to_provider"), related))
        m.add(f"Grp{tag}Common", percent(total(name, "n_history_common_payee"), related))
        m.add(f"Grp{tag}New", percent(total(name, "unrelated_then_next_related"), total(name, "n_unrelated_history")))
    # 창 안에서 위임이 있었던 모든 쌍의 겹침: 집단별 표본 비율을 집단 크기로 가중
    connected = sum(s["groups"][g]["n_group"] * s["groups"][g]["n_related_history"] / s["groups"][g]["n_measured"] for s in summaries for g in REPEATED_GROUPS)
    m.add("GrpAllDelegationOv", percent(connected, sum(total(g, "n_group") for g in REPEATED_GROUPS)))
    m.add("GrpInOnlyConnectedPerWin", integer(round(sum(s["groups"]["repeated_in_only"]["n_group"] * s["groups"]["repeated_in_only"]["n_related_history"] / s["groups"]["repeated_in_only"]["n_measured"] for s in summaries) / len(windows))))

    # 수령자 쪽 조건만 만족하고 이력에서 이어진 쌍: 몇 제공자에 몰려 있는가, 그 제공자가 flash 필터에 걸리는가
    providers, top_five, n_flash, n_connected = [], [], 0, 0
    for w in windows:
        pairs = pd.read_parquet(root / f"stage_3_pair_relations/w{w}" / "e9_overlap_by_group.parquet", columns=["src", "group", "related_history"])
        pairs = pairs[(pairs["group"] == "repeated_in_only") & pairs["related_history"]]
        s1 = root / f"stage_1_rdh_thresholds/w{w}"
        phi = pd.read_parquet(s1 / "e3_flashness_by_provider.parquet", columns=["src", "phi"])
        phi_0 = read_json(s1 / "e3_flashness_summary.json")["phi_0"]
        by_provider = pairs["src"].value_counts()
        providers.append(len(by_provider))
        top_five.append(100 * by_provider.iloc[:5].sum() / len(pairs))
        n_flash += int((pairs.merge(phi, on="src", how="left")["phi"] >= phi_0).sum())
        n_connected += len(pairs)
    m.add("GrpInOnlyProvidersMed", integer(np.median(providers)))
    m.add("GrpInOnlyTopFiveMed", decimal(np.median(top_five), 0))
    m.add("GrpInOnlyFlashShare", percent(n_flash, n_connected))

    # exclusive 가 아닌 standing pair 에서, standing recipient 가 가장 많은 provider 의 pair 를 뺀 나머지의 겹침 (쌍-창 기준, 표본 그대로)
    n_rest, n_rest_related = 0, 0
    for w in windows:
        pairs = pd.read_parquet(root / f"stage_3_pair_relations/w{w}" / "e9_overlap_by_group.parquet", columns=["src", "group", "related_history"])
        pairs = pairs[pairs["group"] == "standing_not_exclusive"]
        standing = pd.read_parquet(root / f"stage_2_heuristic_component/w{w}" / "p2_sdh_pairs.parquet", columns=["src"])["src"]
        rest = pairs[pairs["src"] != standing.value_counts().index[0]]
        n_rest += len(rest)
        n_rest_related += int(rest["related_history"].sum())
    m.add("GrpNotExclRestOv", percent(n_rest_related, n_rest))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- paper: collect pipeline outputs into numbers.tex ---")
    parser.add_argument("--data-root", type=Path, help="data/pipeline")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window of stages 0-2")
    parser.add_argument("--overlap-windows", type=int, nargs=2, help="first and last window of e7")
    parser.add_argument("--bucket", type=int, help="main bucket width of e4")
    parser.add_argument("--earlier-windows", type=int, nargs=2, help="first and last window of an earlier period: also report the pairs that were not RDH or SDH pairs in it")
    parser.add_argument("--prefix", type=str, default="", help="prefix of every macro name (letters only)")
    parser.add_argument("-o", "--output", type=Path, help="numbers.tex")
    args = parser.parse_args()

    windows = list(range(args.windows[0], args.windows[1] + 1))
    overlap_windows = list(range(args.overlap_windows[0], args.overlap_windows[1] + 1))

    m = Macros(args.prefix)
    m.add("WinFirst", str(windows[0]))
    m.add("WinLast", str(windows[-1]))
    m.add("NWin", str(len(windows)))
    m.add("BucketWidth", integer(args.bucket))
    threshold_numbers(m, args.data_root, windows, args.bucket)
    heuristic_numbers(m, args.data_root, windows)
    earlier = earlier_pair_keys(args.data_root, list(range(args.earlier_windows[0], args.earlier_windows[1] + 1))) if args.earlier_windows else None
    overlap_numbers(m, args.data_root, overlap_windows, earlier)
    group_numbers(m, args.data_root, overlap_windows)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    header = "% generated by src/paper/make_numbers.py from the pipeline outputs -- do not edit by hand\n"
    args.output.write_text(header + "\n".join(m.lines) + "\n", encoding="utf-8")
    print(f"{len(m.lines)} macros -> {args.output}")
