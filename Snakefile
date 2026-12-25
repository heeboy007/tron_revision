
configfile:
    "config.json"
wildcard_constraints:
    window=r"\d+",
    menu_candidates=r"\d+",
    bucket=r"\d+",
    heuristic=r"rdh|sdh",
    layer=r"usdt|trx"

def ceil_num(x):
    return -(-x // 1) if isinstance(x, float) else x

def calcualte_windows(is_lagged = False):
    needed = config["warmup_window_block_size"]
    if is_lagged:
        needed += config["lag_window_block_size"]
    start = int(config["dev_start_window_no"] + ceil_num(needed / config["window_block_size"]))
    end = config["dev_end_window_no"] + 1
    return [*range(start, end)]

import json

# ---- 개발 창과 확인 창 ----
# 창 범위는 전부 config.json 에서 읽는다: 개발 창은 dev_*, 확인 창은 confirm_*.
DEV_END_WINDOW = config["dev_end_window_no"]
CONFIRM_WINDOWS = [*range(config["confirm_start_window_no"], config["confirm_end_window_no"] + 1)]
assert config["confirm_start_window_no"] == DEV_END_WINDOW + 1, "확인 창은 개발 창 바로 다음 창에서 시작해야 한다"

# stage 0 스크립트는 --config 로 받은 파일(p1_frozen_config.json)의 창 범위 밖의 창을 거부한다 (check_window.py).
# 그 파일을 고치면 개발 창 전체가 다시 계산되므로 그대로 두고, 확인 창에는 사본(p1_confirm_config.json)을 넘긴다.
# 사본은 dev_end_window_no 만 확인 창의 끝으로 바꾼 것이고, 나머지는 원본과 같아야 한다.
# 특히 dev_start_window_no 는 바꾸면 안 된다: 유지 위임(p8)이 그 창의 첫 블록을 "초기 잔액(p7)의 기준 블록"으로 쓴다.
STAGE0_WINDOW_CONFIG_DEV = "configs/stage_0_dataset/p1_frozen_config.json"
STAGE0_WINDOW_CONFIG_CONFIRM = "configs/stage_0_dataset/p1_confirm_config.json"
with open(STAGE0_WINDOW_CONFIG_DEV) as f:
    _dev_window_config = json.load(f)
with open(STAGE0_WINDOW_CONFIG_CONFIRM) as f:
    _confirm_window_config = json.load(f)
assert _confirm_window_config == {**_dev_window_config, "dev_end_window_no": config["confirm_end_window_no"]}, \
    "p1_confirm_config.json 은 p1_frozen_config.json 에서 dev_end_window_no 만 config.json 의 confirm_end_window_no 로 바꾼 것이어야 한다"

def stage0_window_config(wildcards):
    """개발 창이면 개발 창용 설정 파일, 확인 창이면 확인 창용 설정 파일."""
    if int(wildcards.window) <= DEV_END_WINDOW:
        return STAGE0_WINDOW_CONFIG_DEV
    return STAGE0_WINDOW_CONFIG_CONFIRM

STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS = calcualte_windows() + CONFIRM_WINDOWS
STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS = calcualte_windows(is_lagged=True) + CONFIRM_WINDOWS

with open("configs/stage_1_rdh_thresholds/e4_frozen_config.json") as f:
    _e4_config = json.load(f)
    STAGE1_E4_BUCKET_WIDTHS = _e4_config["bucket_widths"]
    STAGE1_E4_MAIN_BUCKET_WIDTH = _e4_config["main_bucket_width"]

with open("configs/stage_3_pair_relations/e7_frozen_config.json") as f:
    STAGE3_E7_HISTORY_WINDOWS = json.load(f)["history_windows"]

# e7 은 이력 창(관찰 창 포함 history_windows 개)과 다음 창이 모두 있어야 한다
STAGE3_E7_WINDOWS = STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS[STAGE3_E7_HISTORY_WINDOWS - 1:-1]
STAGE3_E7_PAIRS = {
    "rdh": "data/pipeline/stage_2_heuristic_component/w{window}/p1_rdh_pairs.parquet",
    "sdh": "data/pipeline/stage_2_heuristic_component/w{window}/p2_sdh_pairs.parquet",
}
STAGE3_E7_POOL = {
    "rdh": "data/pipeline/stage_1_rdh_thresholds/w{window}/e4_W" + str(STAGE1_E4_MAIN_BUCKET_WIDTH) + "_chi_by_pair.parquet",
    "sdh": "data/pipeline/stage_0_dataset/w{window}/p8_standing_pairs.parquet",
}

def stage3_e7_history(pattern):
    """관찰 창까지의 이력 창들(오래된 것부터)의 파일 목록을 돌려주는 input 함수"""
    def files(wildcards):
        k = int(wildcards.window)
        return [pattern.format(window=w) for w in range(k - STAGE3_E7_HISTORY_WINDOWS + 1, k + 1)]
    return files

def stage3_e7_next(pattern):
    return lambda wildcards: pattern.format(window=int(wildcards.window) + 1)

# TRX 이체와 계정 생성 기록을 쓰는 단계 (p9, p10, TRX 판 e6, e11, e12, e13).
# trx_tx 에 들어 있는 마지막 창까지만 돈다: config.json 의 trx_end_window_no (없으면 개발 창의 끝).
TRX_END_WINDOW = config.get("trx_end_window_no", DEV_END_WINDOW)
STAGE0_P9_TRX_WINDOWS = [w for w in STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS if w <= TRX_END_WINDOW]
STAGE3_E11_WINDOWS = [w for w in STAGE3_E7_WINDOWS if w + 1 <= TRX_END_WINDOW]
STAGE3_E11_DEV_WINDOWS = [w for w in STAGE3_E11_WINDOWS if w < DEV_END_WINDOW]          # 다음 창도 개발 창이어야 한다
STAGE3_E11_CONFIRM_WINDOWS = [w for w in STAGE3_E11_WINDOWS if w > DEV_END_WINDOW]

# 활성화 기록을 쓰는 단계 (p13, e15). account_activation 에 조회해 둔 주소가 있는 마지막 창까지만 돈다:
# config.json 의 activation_end_window_no (없으면 돌지 않는다).
ACTIVATION_END_WINDOW = config.get("activation_end_window_no")
STAGE3_E15_WINDOWS = [w for w in STAGE3_E11_WINDOWS if ACTIVATION_END_WINDOW is not None and w <= ACTIVATION_END_WINDOW]

def stage3_e15_flag(windows):
    """매크로 규칙에 넘길 인자: 그 규칙의 창이 모두 e15 의 창일 때만 활성화 관계의 숫자를 만든다."""
    return "--activation" if windows and set(windows) <= set(STAGE3_E15_WINDOWS) else ""

rule all:
    input:
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p1_dur_cache.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p1_dur_cache_lagged.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p2_lagged_prov_dur_count.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p3_usdt_transfers.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p6_signer_relations.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p6_window_delegation_counts.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/e1_menu_selection_results.csv", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dlw}/e2_menuness_by_provider.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dlw}/e2_menuness_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dlw}/e3_flashness_by_provider.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dlw}/e3_flashness_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dnw}/e4_W{bucket}_chi_by_pair.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS, bucket=STAGE1_E4_BUCKET_WIDTHS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dnw}/e4_W{bucket}_exclusivity_summary.json", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS, bucket=STAGE1_E4_BUCKET_WIDTHS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dnw}/e5_size_by_provider.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dnw}/e5_controller_summary.json", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_3_pair_relations/w{st0_p1_dnw}/e6_in_degree_by_payee.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_3_pair_relations/w{st0_p1_dnw}/e6_hub_cap_summary.json", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        "data/pipeline/stage_0_dataset/initial_balance/p7_initial_balance.parquet",
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p8_standing_pairs.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_heuristic_component/w{st0_p1_dlw}/p1_rdh_pairs.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_heuristic_component/w{st0_p1_dlw}/p1_rdh_pairs_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_heuristic_component/w{st0_p1_dlw}/p2_sdh_pairs.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_heuristic_component/w{st0_p1_dlw}/p2_sdh_pairs_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_3_pair_relations/w{st3_e7_w}/e7_{heuristic}_transfer_overlap.parquet", 
            st3_e7_w=STAGE3_E7_WINDOWS, heuristic=["rdh", "sdh"]),
        expand("data/pipeline/stage_3_pair_relations/w{st3_e7_w}/e7_{heuristic}_transfer_overlap_summary.json", 
            st3_e7_w=STAGE3_E7_WINDOWS, heuristic=["rdh", "sdh"]),
        expand("data/pipeline/stage_1_rdh_thresholds/w{st0_p1_dlw}/e8_exclusivity_axes_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_3_pair_relations/w{w}/e6_trx_hub_cap_summary.json", w=STAGE0_P9_TRX_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{w}/p11_window_signers.parquet", w=STAGE0_P9_TRX_WINDOWS),
        expand("data/pipeline/stage_3_pair_relations/w{w}/e14_{heuristic}_signer_relations_summary.json",
            w=STAGE3_E11_WINDOWS, heuristic=["rdh", "sdh"]),
        expand("data/pipeline/stage_3_pair_relations/w{w}/e15_{heuristic}_activation_relations_summary.json",
            w=STAGE3_E15_WINDOWS, heuristic=["rdh", "sdh"]),
        expand("data/pipeline/stage_3_pair_relations/w{w}/e16_permission_recall_summary.json", w=STAGE3_E11_WINDOWS),
        expand("data/pipeline/stage_3_pair_relations/w{w}/e11_{heuristic}_two_layer_overlap_summary.json",
            w=STAGE3_E11_WINDOWS, heuristic=["rdh", "sdh"]),
        expand("data/pipeline/stage_3_pair_relations/w{w}/e12_{heuristic}_outside_transfers_summary.json",
            w=STAGE3_E11_WINDOWS, heuristic=["rdh", "sdh"]),
        "paper/numbers.tex",
        ["paper/numbers_confirm.tex"] if [w for w in STAGE3_E7_WINDOWS if w > DEV_END_WINDOW] else [],
        ["paper/numbers_two_layer.tex"] if STAGE3_E11_DEV_WINDOWS else [],
        ["paper/numbers_two_layer_confirm.tex"] if STAGE3_E11_CONFIRM_WINDOWS else [],
        "paper/tables.tex",
        expand("paper/figures/{name}.pdf", name=["f1_durations", "f2_axes", "f3_thresholds", "f4_overlap", "f5_signers"])

rule STAGE0_P1_CACHE_DURATION_NORMAL:
    resources:
        mem_mb=4096
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/provider/st0_p1_cache_duration.py"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p1_dur_cache.parquet",
    shell:
        """
        python -m src.pipeline.stage_0.provider.st0_p1_cache_duration \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P1_CACHE_DURATION_LAGGED:
    resources:
        mem_mb=4096
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/provider/st0_p1_cache_duration.py"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p1_dur_cache_lagged.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.provider.st0_p1_cache_duration \
            --window {wildcards.window} \
            --lagged \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P2_CACHE_BLOCK_HIST:
    resources:
        mem_mb=2048
    input: 
        code="src/pipeline/stage_0/provider/st0_p2_block_hist.py",
        data="data/pipeline/stage_0_dataset/w{window}/p1_dur_cache_lagged.parquet"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p2_lagged_prov_dur_count.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.provider.st0_p2_block_hist \
            --data {input.data} \
            --output {output}
        """

rule STAGE0_P3_CACHE_USDT:
    resources:
        mem_mb=4096
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/sender/st0_p3_cache_usdt.py"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sender.st0_p3_cache_usdt \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P6_CACHE_SIGNER_DEV:
    resources:
        mem_mb=2048
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/controller/st0_p6_cache_signer.py"
    output: 
        relations="data/pipeline/stage_0_dataset/w{window}/p6_signer_relations.parquet",
        counts="data/pipeline/stage_0_dataset/w{window}/p6_window_delegation_counts.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.controller.st0_p6_cache_signer \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output.relations} \
            --counts {output.counts}
        """

rule STAGE0_P7_INITIAL_BALANCE:
    resources:
        mem_mb=6144
    input: 
        config="configs/stage_0_dataset/p1_frozen_config.json",
        code="src/pipeline/stage_0/sponsor/st0_p7_initial_balance.py"
    output: 
        "data/pipeline/stage_0_dataset/initial_balance/p7_initial_balance.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sponsor.st0_p7_initial_balance \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P8_CACHE_STANDING:
    resources:
        mem_mb=8192
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/sponsor/st0_p8_cache_standing.py",
        code_balance="src/pipeline/stage_0/sponsor/st0_p7_initial_balance.py",
        initial="data/pipeline/stage_0_dataset/initial_balance/p7_initial_balance.parquet"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p8_standing_pairs.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sponsor.st0_p8_cache_standing \
            --window {wildcards.window} \
            --config {input.config} \
            --initial {input.initial} \
            --output {output}
        """

rule STAGE0_E1_MENU_SELECTION:
    resources:
        mem_mb=4096
    input: 
        code="src/experiment/stage_0/e1_menu_selection_process/main.py",
        config="configs/stage_0_dataset/e1_frozen_config.json",
        data="data/pipeline/stage_0_dataset/w{window}/p2_lagged_prov_dur_count.parquet"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/e1_menu_selection_results.csv",
    shell:
        """
        python -m src.experiment.stage_0.e1_menu_selection_process.main \
            --data {input.data} \
            --config {input.config} \
            --output {output}
        """

rule STAGE1_E2_RDH_MENUNESS:
    resources:
        mem_mb=1024
    input: 
        code="src/experiment/stage_1/e2_menuness/main.py",
        config="configs/stage_1_rdh_thresholds/e2_e3_frozen_config.json",
        data="data/pipeline/stage_0_dataset/w{window}/p2_lagged_prov_dur_count.parquet",
        menu="data/pipeline/stage_0_dataset/w{window}/e1_menu_selection_results.csv"
    output: 
        parquet="data/pipeline/stage_1_rdh_thresholds/w{window}/e2_menuness_by_provider.parquet",
        summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e2_menuness_summary.json"
    shell:
        """
        python -m src.experiment.stage_1.e2_menuness.main \
            --data {input.data} \
            --menu {input.menu} \
            --config {input.config} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE1_E3_RDH_FLASHNESS:
    resources:
        mem_mb=1024
    input: 
        code="src/experiment/stage_1/e3_flashness/main.py",
        config="configs/stage_1_rdh_thresholds/e2_e3_frozen_config.json",
        data="data/pipeline/stage_0_dataset/w{window}/p2_lagged_prov_dur_count.parquet",
        menu="data/pipeline/stage_0_dataset/w{window}/e1_menu_selection_results.csv"
    output: 
        parquet="data/pipeline/stage_1_rdh_thresholds/w{window}/e3_flashness_by_provider.parquet",
        summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e3_flashness_summary.json"
    shell:
        """
        python -m src.experiment.stage_1.e3_flashness.main \
            --data {input.data} \
            --menu {input.menu} \
            --config {input.config} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE1_E4_RDH_EXCLUSIVITY:
    resources:
        mem_mb=4096
    input: 
        code="src/experiment/stage_1/e4_exclusivity/main.py",
        config="configs/stage_1_rdh_thresholds/e4_frozen_config.json",
        window_config=stage0_window_config,
        data="data/pipeline/stage_0_dataset/w{window}/p1_dur_cache.parquet"
    output: 
        parquet="data/pipeline/stage_1_rdh_thresholds/w{window}/e4_W{bucket}_chi_by_pair.parquet",
        summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e4_W{bucket}_exclusivity_summary.json"
    shell:
        """
        python -m src.experiment.stage_1.e4_exclusivity.main \
            --window {wildcards.window} \
            --bucket-width {wildcards.bucket} \
            --data {input.data} \
            --window-config {input.window_config} \
            --config {input.config} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE1_E5_RDH_CONTROLLER:
    resources:
        mem_mb=1024
    input: 
        code="src/experiment/stage_1/e5_controller/main.py",
        data="data/pipeline/stage_0_dataset/w{window}/p6_signer_relations.parquet",
        counts="data/pipeline/stage_0_dataset/w{window}/p6_window_delegation_counts.parquet"
    output: 
        parquet="data/pipeline/stage_1_rdh_thresholds/w{window}/e5_size_by_provider.parquet",
        summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e5_controller_summary.json"
    shell:
        """
        python -m src.experiment.stage_1.e5_controller.main \
            --data {input.data} \
            --counts {input.counts} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE3_E6_HUB_CAP:
    resources:
        mem_mb=4096
    input: 
        code="src/experiment/stage_3/e6_hubs/main.py",
        data="data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e6_in_degree_by_payee.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e6_hubs.main \
            --data {input.data} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE2_P1_RDH_PAIRS:
    resources:
        mem_mb=2048
    input: 
        code="src/pipeline/stage_2/st2_p1_rdh_pairs.py",
        pairs=expand("data/pipeline/stage_1_rdh_thresholds/w{{window}}/e4_W{bucket}_chi_by_pair.parquet", bucket=STAGE1_E4_MAIN_BUCKET_WIDTH),
        menu="data/pipeline/stage_1_rdh_thresholds/w{window}/e2_menuness_by_provider.parquet",
        menu_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e2_menuness_summary.json",
        flash="data/pipeline/stage_1_rdh_thresholds/w{window}/e3_flashness_by_provider.parquet",
        flash_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e3_flashness_summary.json",
        controller="data/pipeline/stage_1_rdh_thresholds/w{window}/e5_size_by_provider.parquet",
        controller_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e5_controller_summary.json"
    output: 
        parquet="data/pipeline/stage_2_heuristic_component/w{window}/p1_rdh_pairs.parquet",
        summary="data/pipeline/stage_2_heuristic_component/w{window}/p1_rdh_pairs_summary.json"
    shell:
        """
        python -m src.pipeline.stage_2.st2_p1_rdh_pairs \
            --pairs {input.pairs} \
            --menu {input.menu} \
            --menu-summary {input.menu_summary} \
            --flash {input.flash} \
            --flash-summary {input.flash_summary} \
            --controller {input.controller} \
            --controller-summary {input.controller_summary} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE2_P2_SDH_PAIRS:
    resources:
        mem_mb=2048
    input: 
        code="src/pipeline/stage_2/st2_p2_sdh_pairs.py",
        code_filter="src/pipeline/stage_2/st2_p1_rdh_pairs.py",
        standing="data/pipeline/stage_0_dataset/w{window}/p8_standing_pairs.parquet",
        menu="data/pipeline/stage_1_rdh_thresholds/w{window}/e2_menuness_by_provider.parquet",
        menu_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e2_menuness_summary.json",
        flash="data/pipeline/stage_1_rdh_thresholds/w{window}/e3_flashness_by_provider.parquet",
        flash_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e3_flashness_summary.json",
        controller="data/pipeline/stage_1_rdh_thresholds/w{window}/e5_size_by_provider.parquet",
        controller_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e5_controller_summary.json"
    output: 
        parquet="data/pipeline/stage_2_heuristic_component/w{window}/p2_sdh_pairs.parquet",
        summary="data/pipeline/stage_2_heuristic_component/w{window}/p2_sdh_pairs_summary.json"
    shell:
        """
        python -m src.pipeline.stage_2.st2_p2_sdh_pairs \
            --standing {input.standing} \
            --menu {input.menu} \
            --menu-summary {input.menu_summary} \
            --flash {input.flash} \
            --flash-summary {input.flash_summary} \
            --controller {input.controller} \
            --controller-summary {input.controller_summary} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE3_E7_TRANSFER_OVERLAP:
    resources:
        mem_mb=6144
    input: 
        code="src/experiment/stage_3/e7_transfer_overlap/main.py",
        config="configs/stage_3_pair_relations/e7_frozen_config.json",
        pairs=lambda wildcards: STAGE3_E7_PAIRS[wildcards.heuristic].format(window=wildcards.window),
        pool=lambda wildcards: STAGE3_E7_POOL[wildcards.heuristic].format(window=wildcards.window),
        history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        history_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json"),
        next_transfers=stage3_e7_next("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        next_cap=stage3_e7_next("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json")
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e7_{heuristic}_transfer_overlap.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e7_{heuristic}_transfer_overlap_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e7_transfer_overlap.main \
            --pairs {input.pairs} \
            --pool {input.pool} \
            --history-transfers {input.history_transfers} \
            --history-caps {input.history_caps} \
            --next-transfers {input.next_transfers} \
            --next-cap {input.next_cap} \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE1_E8_EXCLUSIVITY_AXES:
    resources:
        mem_mb=2048
    input: 
        code="src/experiment/stage_1/e8_exclusivity_axes/main.py",
        config="configs/stage_1_rdh_thresholds/e4_frozen_config.json",
        data=expand("data/pipeline/stage_1_rdh_thresholds/w{{window}}/e4_W{bucket}_chi_by_pair.parquet", bucket=STAGE1_E4_MAIN_BUCKET_WIDTH)
    output: 
        "data/pipeline/stage_1_rdh_thresholds/w{window}/e8_exclusivity_axes_summary.json"
    shell:
        """
        python -m src.experiment.stage_1.e8_exclusivity_axes.main \
            --data {input.data} \
            --config {input.config} \
            --summary {output}
        """

rule STAGE3_E9_OVERLAP_BY_GROUP:
    resources:
        mem_mb=6144
    input: 
        code="src/experiment/stage_3/e9_overlap_by_group/main.py",
        e7_code="src/experiment/stage_3/e7_transfer_overlap/main.py",
        config="configs/stage_3_pair_relations/e9_frozen_config.json",
        chi="data/pipeline/stage_1_rdh_thresholds/w{window}/e4_W" + str(STAGE1_E4_MAIN_BUCKET_WIDTH) + "_chi_by_pair.parquet",
        chi_summary="data/pipeline/stage_1_rdh_thresholds/w{window}/e4_W" + str(STAGE1_E4_MAIN_BUCKET_WIDTH) + "_exclusivity_summary.json",
        rdh="data/pipeline/stage_2_heuristic_component/w{window}/p1_rdh_pairs.parquet",
        sdh="data/pipeline/stage_2_heuristic_component/w{window}/p2_sdh_pairs.parquet",
        history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        history_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json"),
        next_transfers=stage3_e7_next("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        next_cap=stage3_e7_next("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json")
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e9_overlap_by_group.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e9_overlap_by_group_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e9_overlap_by_group.main \
            --chi {input.chi} --chi-summary {input.chi_summary} \
            --rdh {input.rdh} --sdh {input.sdh} \
            --history-transfers {input.history_transfers} \
            --history-caps {input.history_caps} \
            --next-transfers {input.next_transfers} \
            --next-cap {input.next_cap} \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE0_P9_CACHE_TRX:
    resources:
        mem_mb=6144
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/sender/st0_p9_cache_trx.py"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sender.st0_p9_cache_trx \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

rule STAGE3_E6_HUB_CAP_TRX:
    resources:
        mem_mb=6144
    input: 
        code="src/experiment/stage_3/e6_hubs/main.py",
        data="data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet"
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e6_trx_in_degree_by_payee.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e6_trx_hub_cap_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e6_hubs.main \
            --data {input.data} \
            --output {output.parquet} \
            --summary {output.summary}
        """

rule STAGE3_E11_TWO_LAYER_OVERLAP:
    resources:
        mem_mb=12288
    input: 
        code="src/experiment/stage_3/e11_two_layer_overlap/main.py",
        e7_code="src/experiment/stage_3/e7_transfer_overlap/main.py",
        config="configs/stage_3_pair_relations/e11_frozen_config.json",
        pairs=lambda wildcards: STAGE3_E7_PAIRS[wildcards.heuristic].format(window=wildcards.window),
        pool=lambda wildcards: STAGE3_E7_POOL[wildcards.heuristic].format(window=wildcards.window),
        usdt_history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        usdt_history_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json"),
        usdt_next_transfers=stage3_e7_next("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        usdt_next_cap=stage3_e7_next("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json"),
        trx_history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet"),
        trx_history_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e6_trx_hub_cap_summary.json"),
        trx_next_transfers=stage3_e7_next("data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet"),
        trx_next_cap=stage3_e7_next("data/pipeline/stage_3_pair_relations/w{window}/e6_trx_hub_cap_summary.json"),
        e7="data/pipeline/stage_3_pair_relations/w{window}/e7_{heuristic}_transfer_overlap.parquet"
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e11_{heuristic}_two_layer_overlap.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e11_{heuristic}_two_layer_overlap_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e11_two_layer_overlap.main \
            --pairs {input.pairs} \
            --pool {input.pool} \
            --usdt-history-transfers {input.usdt_history_transfers} \
            --usdt-history-caps {input.usdt_history_caps} \
            --usdt-next-transfers {input.usdt_next_transfers} \
            --usdt-next-cap {input.usdt_next_cap} \
            --trx-history-transfers {input.trx_history_transfers} \
            --trx-history-caps {input.trx_history_caps} \
            --trx-next-transfers {input.trx_next_transfers} \
            --trx-next-cap {input.trx_next_cap} \
            --e7 {input.e7} \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output.parquet} \
            --summary {output.summary}
        """

# 창 하나의 서명 관계: USDT 를 직접 부른 거래(usdt_signer)와 delegation 에, 거래를 낸 계정이 아닌 key 가 서명한 것 (e14 가 쓴다)
rule STAGE0_P11_CACHE_WINDOW_SIGNERS:
    resources:
        mem_mb=6144
    input: 
        config=stage0_window_config,
        code="src/pipeline/stage_0/controller/st0_p11_cache_window_signers.py"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p11_window_signers.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.controller.st0_p11_cache_window_signers \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P10_CACHE_ACCOUNT_CREATE:
    resources:
        mem_mb=4096
    input: 
        code="src/pipeline/stage_0/creator/st0_p10_cache_account_create.py"
    output: 
        "data/pipeline/stage_0_dataset/account_create/p10_account_create.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.creator.st0_p10_cache_account_create \
            --output {output}
        """

STAGE3_TRANSFER_CACHE = {
    "usdt": "data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet",
    "trx": "data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet",
}

rule STAGE3_E13_FUNDER_CAP:
    resources:
        mem_mb=6144
    input: 
        code="src/experiment/stage_3/e13_funder_cap/main.py",
        e6_code="src/experiment/stage_3/e6_hubs/main.py",
        data=lambda wildcards: STAGE3_TRANSFER_CACHE[wildcards.layer].format(window=wildcards.window)
    output: 
        summary="data/pipeline/stage_3_pair_relations/w{window}/e13_{layer}_funder_cap_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e13_funder_cap.main \
            --data {input.data} \
            --summary {output.summary}
        """

rule STAGE3_E12_OUTSIDE_TRANSFERS:
    resources:
        mem_mb=12288
    input: 
        code="src/experiment/stage_3/e12_outside_transfers/main.py",
        e6_code="src/experiment/stage_3/e6_hubs/main.py",
        e7_code="src/experiment/stage_3/e7_transfer_overlap/main.py",
        pairs="data/pipeline/stage_3_pair_relations/w{window}/e11_{heuristic}_two_layer_overlap.parquet",
        usdt_history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        usdt_history_payee_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json"),
        usdt_history_funder_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e13_usdt_funder_cap_summary.json"),
        trx_history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet"),
        trx_history_payee_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e6_trx_hub_cap_summary.json"),
        trx_history_funder_caps=stage3_e7_history("data/pipeline/stage_3_pair_relations/w{window}/e13_trx_funder_cap_summary.json"),
        creations="data/pipeline/stage_0_dataset/account_create/p10_account_create.parquet"
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e12_{heuristic}_outside_transfers.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e12_{heuristic}_outside_transfers_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e12_outside_transfers.main \
            --pairs {input.pairs} \
            --usdt-history-transfers {input.usdt_history_transfers} \
            --usdt-history-payee-caps {input.usdt_history_payee_caps} \
            --usdt-history-funder-caps {input.usdt_history_funder_caps} \
            --trx-history-transfers {input.trx_history_transfers} \
            --trx-history-payee-caps {input.trx_history_payee_caps} \
            --trx-history-funder-caps {input.trx_history_funder_caps} \
            --creations {input.creations} \
            --window {wildcards.window} \
            --output {output.parquet} \
            --summary {output.summary}
        """

# e12 의 쌍 표에 서명 관계를 붙인다: provider 와 recipient 가 같은 key 로 이어져 있는가 (p11)
rule STAGE3_E14_SIGNER_RELATIONS:
    resources:
        mem_mb=4096
    input: 
        code="src/experiment/stage_3/e14_signer_relations/main.py",
        e7_code="src/experiment/stage_3/e7_transfer_overlap/main.py",
        pairs="data/pipeline/stage_3_pair_relations/w{window}/e12_{heuristic}_outside_transfers.parquet",
        history_signers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p11_window_signers.parquet"),
        stage_2_pairs=lambda wildcards: STAGE3_E7_PAIRS[wildcards.heuristic].format(window=wildcards.window)
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e14_{heuristic}_signer_relations.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e14_{heuristic}_signer_relations_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e14_signer_relations.main \
            --pairs {input.pairs} \
            --history-signers {input.history_signers} \
            --stage-2-pairs {input.stage_2_pairs} \
            --window {wildcards.window} \
            --output {output.parquet} \
            --summary {output.summary}
        """

# 권한 변경 기록 전부 (account_permission): 계정마다, 변경마다, 권한에 올라간 key 마다 한 줄 (e16 이 쓴다)
rule STAGE0_P12_CACHE_ACCOUNT_PERMISSION:
    resources:
        mem_mb=4096
    input: 
        code="src/pipeline/stage_0/creator/st0_p12_cache_account_permission.py"
    output: 
        "data/pipeline/stage_0_dataset/account_permission/p12_account_permission.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.creator.st0_p12_cache_account_permission \
            --output {output}
        """

# 조회한 주소마다 누가 언제 활성화했는가 (account_activation; e15 가 쓴다)
rule STAGE0_P13_CACHE_ACCOUNT_ACTIVATION:
    resources:
        mem_mb=4096
    input: 
        code="src/pipeline/stage_0/creator/st0_p13_cache_account_activation.py"
    output: 
        "data/pipeline/stage_0_dataset/account_activation/p13_account_activation.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.creator.st0_p13_cache_account_activation \
            --output {output}
        """

# e12 의 쌍 표에 활성화 관계를 붙인다: 한쪽이 다른 쪽을 활성화했는가, 같은 계정이 둘을 활성화했는가
rule STAGE3_E15_ACTIVATION_RELATIONS:
    resources:
        mem_mb=2048
    input: 
        code="src/experiment/stage_3/e15_activation_relations/main.py",
        pairs="data/pipeline/stage_3_pair_relations/w{window}/e12_{heuristic}_outside_transfers.parquet",
        activation="data/pipeline/stage_0_dataset/account_activation/p13_account_activation.parquet"
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e15_{heuristic}_activation_relations.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e15_{heuristic}_activation_relations_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e15_activation_relations.main \
            --pairs {input.pairs} \
            --activation {input.activation} \
            --window {wildcards.window} \
            --output {output.parquet} \
            --summary {output.summary}
        """

# 권한으로 이어진 쌍 가운데 RDH / SDH 가 고른 쌍, 그리고 직접 이체와의 비교
rule STAGE3_E16_PERMISSION_RECALL:
    resources:
        mem_mb=12288
    input: 
        code="src/experiment/stage_3/e16_permission_recall/main.py",
        e7_code="src/experiment/stage_3/e7_transfer_overlap/main.py",
        chi="data/pipeline/stage_1_rdh_thresholds/w{window}/e4_W" + str(STAGE1_E4_MAIN_BUCKET_WIDTH) + "_chi_by_pair.parquet",
        standing="data/pipeline/stage_0_dataset/w{window}/p8_standing_pairs.parquet",
        rdh="data/pipeline/stage_2_heuristic_component/w{window}/p1_rdh_pairs.parquet",
        sdh="data/pipeline/stage_2_heuristic_component/w{window}/p2_sdh_pairs.parquet",
        usdt_history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p3_usdt_transfers.parquet"),
        trx_history_transfers=stage3_e7_history("data/pipeline/stage_0_dataset/w{window}/p9_trx_transfers.parquet"),
        permission="data/pipeline/stage_0_dataset/account_permission/p12_account_permission.parquet"
    output: 
        parquet="data/pipeline/stage_3_pair_relations/w{window}/e16_permission_recall.parquet",
        summary="data/pipeline/stage_3_pair_relations/w{window}/e16_permission_recall_summary.json"
    shell:
        """
        python -m src.experiment.stage_3.e16_permission_recall.main \
            --chi {input.chi} \
            --standing {input.standing} \
            --rdh {input.rdh} \
            --sdh {input.sdh} \
            --usdt-history-transfers {input.usdt_history_transfers} \
            --trx-history-transfers {input.trx_history_transfers} \
            --permission {input.permission} \
            --window {wildcards.window} \
            --output {output.parquet} \
            --summary {output.summary} > /dev/null
        """

# 논문에 들어가는 숫자: 모든 창의 산출물을 모아 매크로 파일 하나로 만든다. 원고(main.tex)는 이 파일만 읽는다.
# ---- stage 4: blacklist 예측용 계정 feature (documents/baseline_rational.md) ----
# rule all 에는 넣지 않는다. 만들 때는 목표를 직접 준다:  snakemake stage4_blacklist_features --cores 4 --resources mem_mb=24000
STAGE4_CONFIG = "configs/stage_4_blacklist_feature/p1_frozen_config.json"
with open(STAGE4_CONFIG) as f:
    _stage4_config = json.load(f)
STAGE4_END_WINDOWS = _stage4_config["end_windows"]
STAGE4_SNAPSHOT_WINDOWS = _stage4_config["snapshot_windows"]
STAGE4_PARTS = [f"{letter}{length}" for length in _stage4_config["lengths"] for letter in ("t", "u")] + ["creation"]
STAGE4_OUT = "data/pipeline/stage_4_blacklist_feature/e{window}"

def stage4_snapshot(*patterns):
    """스냅샷(끝 창 = wildcards.window, 길이 STAGE4_SNAPSHOT_WINDOWS)의 창마다 patterns 의 파일들을 돌려주는 input 함수"""
    def files(wildcards):
        end = int(wildcards.window)
        return [pattern.format(window=w) for w in range(end - STAGE4_SNAPSHOT_WINDOWS + 1, end + 1) for pattern in patterns]
    return files

STAGE4_USDT_EDGES = stage4_snapshot(
    "data/pipeline/stage_0_dataset/w{window}/p14_usdt_edge_amounts.parquet",
    "data/pipeline/stage_3_pair_relations/w{window}/e6_hub_cap_summary.json",
    "data/pipeline/stage_3_pair_relations/w{window}/e13_usdt_funder_cap_summary.json")
STAGE4_TRX_EDGES = stage4_snapshot(
    "data/pipeline/stage_0_dataset/w{window}/p15_trx_edge_amounts.parquet",
    "data/pipeline/stage_3_pair_relations/w{window}/e6_trx_hub_cap_summary.json",
    "data/pipeline/stage_3_pair_relations/w{window}/e13_trx_funder_cap_summary.json")

rule stage4_blacklist_features:
    input:
        expand(STAGE4_OUT + "/p1_transfer_features/{part}.parquet", window=STAGE4_END_WINDOWS, part=STAGE4_PARTS),
        expand(STAGE4_OUT + "/p2_graph_features.parquet", window=STAGE4_END_WINDOWS),
        expand(STAGE4_OUT + "/p3_delegation_hop.parquet", window=STAGE4_END_WINDOWS)

rule STAGE0_P14_CACHE_USDT_EDGE_AMOUNTS:
    resources:
        mem_mb=6144
    input:
        config=stage0_window_config,
        code="src/pipeline/stage_0/sender/st0_p14_cache_usdt_edge_amounts.py"
    output:
        "data/pipeline/stage_0_dataset/w{window}/p14_usdt_edge_amounts.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sender.st0_p14_cache_usdt_edge_amounts \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P15_CACHE_TRX_EDGE_AMOUNTS:
    resources:
        mem_mb=6144
    input:
        config=stage0_window_config,
        code="src/pipeline/stage_0/sender/st0_p15_cache_trx_edge_amounts.py"
    output:
        "data/pipeline/stage_0_dataset/w{window}/p15_trx_edge_amounts.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sender.st0_p15_cache_trx_edge_amounts \
            --window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P16_CACHE_USDT_BLACKLIST:
    resources:
        mem_mb=4096
    input:
        code="src/pipeline/stage_0/creator/st0_p16_cache_usdt_blacklist.py"
    output:
        "data/pipeline/stage_0_dataset/usdt_blacklist/p16_usdt_blacklist.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.creator.st0_p16_cache_usdt_blacklist \
            --output {output}
        """

rule STAGE4_P1_TRANSFER_FEATURES:
    resources:
        mem_mb=12288
    input:
        config=STAGE4_CONFIG,
        code="src/pipeline/stage_4/st4_p1_transfer_features.py",
        snapshot_code="src/pipeline/stage_4/snapshot.py",
        usdt=STAGE4_USDT_EDGES,
        trx=STAGE4_TRX_EDGES,
        blacklist="data/pipeline/stage_0_dataset/usdt_blacklist/p16_usdt_blacklist.parquet",
        creations="data/pipeline/stage_0_dataset/account_create/p10_account_create.parquet"
    output:
        expand(STAGE4_OUT + "/p1_transfer_features/{part}.parquet", part=STAGE4_PARTS, allow_missing=True)
    params:
        folder=STAGE4_OUT + "/p1_transfer_features"
    shell:
        """
        python -m src.pipeline.stage_4.st4_p1_transfer_features \
            --end-window {wildcards.window} \
            --config {input.config} \
            --blacklist {input.blacklist} \
            --creations {input.creations} \
            --output {params.folder}
        """

rule STAGE4_P2_GRAPH_FEATURES:
    resources:
        mem_mb=16384
    input:
        config=STAGE4_CONFIG,
        code="src/pipeline/stage_4/st4_p2_graph_features.py",
        snapshot_code="src/pipeline/stage_4/snapshot.py",
        usdt=STAGE4_USDT_EDGES,
        blacklist="data/pipeline/stage_0_dataset/usdt_blacklist/p16_usdt_blacklist.parquet"
    output:
        STAGE4_OUT + "/p2_graph_features.parquet"
    shell:
        """
        python -m src.pipeline.stage_4.st4_p2_graph_features \
            --end-window {wildcards.window} \
            --config {input.config} \
            --blacklist {input.blacklist} \
            --output {output}
        """

rule STAGE4_P3_DELEGATION_HOP:
    resources:
        mem_mb=10240
    input:
        config=STAGE4_CONFIG,
        code="src/pipeline/stage_4/st4_p3_delegation_hop.py",
        snapshot_code="src/pipeline/stage_4/snapshot.py",
        usdt=STAGE4_USDT_EDGES,
        delegation=stage4_snapshot(
            "data/pipeline/stage_0_dataset/w{window}/p1_dur_cache.parquet",
            "data/pipeline/stage_2_heuristic_component/w{window}/p1_rdh_pairs.parquet")
    output:
        STAGE4_OUT + "/p3_delegation_hop.parquet"
    shell:
        """
        python -m src.pipeline.stage_4.st4_p3_delegation_hop \
            --end-window {wildcards.window} \
            --config {input.config} \
            --output {output}
        """

# ---- stage 4 의 실험: blacklist 예측 (e17 학습 표본, e18 모델). 목표:  snakemake stage4_blacklist_model --cores 4 --resources mem_mb=24000
STAGE4_E18_CONFIG = "configs/stage_4_blacklist_feature/e18_frozen_config.json"
with open(STAGE4_E18_CONFIG) as f:
    _stage4_e18_config = json.load(f)
STAGE4_SAMPLE = STAGE4_OUT + "/e17_training_sample.parquet"
STAGE4_FEATURES = expand(STAGE4_OUT + "/p1_transfer_features/{part}.parquet", part=STAGE4_PARTS, allow_missing=True) + \
    [STAGE4_OUT + "/p2_graph_features.parquet", STAGE4_OUT + "/p3_delegation_hop.parquet"]
STAGE4_BLACKLIST = "data/pipeline/stage_0_dataset/usdt_blacklist/p16_usdt_blacklist.parquet"
STAGE4_E18_CODE = ["src/experiment/stage_4/e18_blacklist_model/main.py", "src/experiment/stage_4/features.py", "src/experiment/stage_4/metrics.py"]

rule stage4_blacklist_model:
    input:
        "data/pipeline/stage_4_blacklist_feature/e18_final_summary.json"

rule STAGE4_E17_TRAINING_SAMPLE:
    resources:
        mem_mb=8192
    input:
        code="src/experiment/stage_4/e17_training_sample/main.py",
        features_code="src/experiment/stage_4/features.py",
        feature_config=STAGE4_CONFIG,
        config=STAGE4_E18_CONFIG,
        features=STAGE4_FEATURES,
        blacklist=STAGE4_BLACKLIST
    output:
        STAGE4_SAMPLE
    params:
        folder=STAGE4_OUT
    shell:
        """
        python -m src.experiment.stage_4.e17_training_sample.main \
            --end-window {wildcards.window} \
            --features {params.folder} \
            --blacklist {input.blacklist} \
            --feature-config {input.feature_config} \
            --config {input.config} \
            --output {output}
        """

rule STAGE4_E18_VALIDATION:
    resources:
        mem_mb=16384
    threads: 4
    input:
        code=STAGE4_E18_CODE,
        feature_config=STAGE4_CONFIG,
        config=STAGE4_E18_CONFIG,
        train=expand(STAGE4_SAMPLE, window=_stage4_e18_config["train_end_windows"]),
        valid=STAGE4_SAMPLE.format(window=_stage4_e18_config["validation_end_window"]),
        features=[path.format(window=_stage4_e18_config["validation_end_window"]) for path in STAGE4_FEATURES],
        blacklist=STAGE4_BLACKLIST
    output:
        "data/pipeline/stage_4_blacklist_feature/e18_validation_summary.json"
    params:
        folder=STAGE4_OUT.format(window=_stage4_e18_config["validation_end_window"]),
        end=_stage4_e18_config["validation_end_window"]
    shell:
        """
        python -m src.experiment.stage_4.e18_blacklist_model.main \
            --phase validation \
            --train-samples {input.train} \
            --valid-sample {input.valid} \
            --eval-features {params.folder} \
            --eval-end-window {params.end} \
            --blacklist {input.blacklist} \
            --feature-config {input.feature_config} \
            --config {input.config} \
            --output {output}
        """

rule STAGE4_E18_FINAL:
    resources:
        mem_mb=16384
    threads: 4
    input:
        code=STAGE4_E18_CODE,
        feature_config=STAGE4_CONFIG,
        config=STAGE4_E18_CONFIG,
        train=expand(STAGE4_SAMPLE, window=_stage4_e18_config["final_train_end_windows"]),
        validation="data/pipeline/stage_4_blacklist_feature/e18_validation_summary.json",
        features=[path.format(window=_stage4_e18_config["test_end_window"]) for path in STAGE4_FEATURES],
        blacklist=STAGE4_BLACKLIST
    output:
        "data/pipeline/stage_4_blacklist_feature/e18_final_summary.json"
    params:
        folder=STAGE4_OUT.format(window=_stage4_e18_config["test_end_window"]),
        end=_stage4_e18_config["test_end_window"]
    shell:
        """
        python -m src.experiment.stage_4.e18_blacklist_model.main \
            --phase final \
            --train-samples {input.train} \
            --validation-summary {input.validation} \
            --eval-features {params.folder} \
            --eval-end-window {params.end} \
            --blacklist {input.blacklist} \
            --feature-config {input.feature_config} \
            --config {input.config} \
            --output {output}
        """

PAPER_WINDOWS = STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS
# 본문의 숫자는 정의를 만든 개발 창과 그 뒤의 확인 창을 따로 낸다. 표·그림·보충자료는 모든 창을 쓴다.
PAPER_DEV_END = DEV_END_WINDOW
PAPER_DEV_WINDOWS = [w for w in PAPER_WINDOWS if w <= PAPER_DEV_END]
PAPER_DEV_OVERLAP_WINDOWS = [w for w in STAGE3_E7_WINDOWS if w < PAPER_DEV_END]       # 다음 창도 개발 창이어야 한다
PAPER_CONFIRM_WINDOWS = [w for w in PAPER_WINDOWS if w > PAPER_DEV_END]
PAPER_CONFIRM_OVERLAP_WINDOWS = [w for w in STAGE3_E7_WINDOWS if w > PAPER_DEV_END]

rule PAPER_NUMBERS:
    resources:
        mem_mb=2048
    input: 
        code="src/paper/make_numbers.py",
        p2=expand("data/pipeline/stage_0_dataset/w{w}/p2_lagged_prov_dur_count.parquet", w=PAPER_DEV_WINDOWS),
        e2=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e2_menuness_by_provider.parquet", w=PAPER_DEV_WINDOWS),
        e2_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e2_menuness_summary.json", w=PAPER_DEV_WINDOWS),
        e3=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e3_flashness_by_provider.parquet", w=PAPER_DEV_WINDOWS),
        e3_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e3_flashness_summary.json", w=PAPER_DEV_WINDOWS),
        e4_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e4_W{bucket}_exclusivity_summary.json", w=PAPER_DEV_WINDOWS, bucket=STAGE1_E4_MAIN_BUCKET_WIDTH),
        e5_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e5_controller_summary.json", w=PAPER_DEV_WINDOWS),
        e6_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e6_hub_cap_summary.json", w=PAPER_DEV_WINDOWS),
        e8_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e8_exclusivity_axes_summary.json", w=PAPER_DEV_WINDOWS),
        rdh=expand("data/pipeline/stage_2_heuristic_component/w{w}/p1_rdh_pairs.parquet", w=PAPER_DEV_WINDOWS),
        rdh_summary=expand("data/pipeline/stage_2_heuristic_component/w{w}/p1_rdh_pairs_summary.json", w=PAPER_DEV_WINDOWS),
        sdh=expand("data/pipeline/stage_2_heuristic_component/w{w}/p2_sdh_pairs.parquet", w=PAPER_DEV_WINDOWS),
        sdh_summary=expand("data/pipeline/stage_2_heuristic_component/w{w}/p2_sdh_pairs_summary.json", w=PAPER_DEV_WINDOWS),
        e7=expand("data/pipeline/stage_3_pair_relations/w{w}/e7_{heuristic}_transfer_overlap.parquet", w=PAPER_DEV_OVERLAP_WINDOWS, heuristic=["rdh", "sdh"]),
        e7_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e7_{heuristic}_transfer_overlap_summary.json", w=PAPER_DEV_OVERLAP_WINDOWS, heuristic=["rdh", "sdh"]),
        e9_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e9_overlap_by_group_summary.json", w=PAPER_DEV_OVERLAP_WINDOWS),
        e9=expand("data/pipeline/stage_3_pair_relations/w{w}/e9_overlap_by_group.parquet", w=PAPER_DEV_OVERLAP_WINDOWS)
    output: 
        "paper/numbers.tex"
    params:
        first=PAPER_DEV_WINDOWS[0],
        last=PAPER_DEV_WINDOWS[-1],
        overlap_first=PAPER_DEV_OVERLAP_WINDOWS[0],
        overlap_last=PAPER_DEV_OVERLAP_WINDOWS[-1],
        bucket=STAGE1_E4_MAIN_BUCKET_WIDTH
    shell:
        """
        python -m src.paper.make_numbers \
            --data-root data/pipeline \
            --windows {params.first} {params.last} \
            --overlap-windows {params.overlap_first} {params.overlap_last} \
            --bucket {params.bucket} \
            --output {output}
        """

# 확인 창(개발 창 뒤)의 숫자: 같은 스크립트, 매크로 이름 앞에 Cf. 확인 창이 있을 때만 만든다.
if PAPER_CONFIRM_OVERLAP_WINDOWS:
    rule PAPER_NUMBERS_CONFIRM:
        resources:
            mem_mb=2048
        input: 
            code="src/paper/make_numbers.py",
            p2=expand("data/pipeline/stage_0_dataset/w{w}/p2_lagged_prov_dur_count.parquet", w=PAPER_CONFIRM_WINDOWS),
            e2=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e2_menuness_by_provider.parquet", w=PAPER_CONFIRM_WINDOWS),
            e2_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e2_menuness_summary.json", w=PAPER_CONFIRM_WINDOWS),
            e3=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e3_flashness_by_provider.parquet", w=PAPER_CONFIRM_WINDOWS),
            e3_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e3_flashness_summary.json", w=PAPER_CONFIRM_WINDOWS),
            e4_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e4_W{bucket}_exclusivity_summary.json", w=PAPER_CONFIRM_WINDOWS, bucket=STAGE1_E4_MAIN_BUCKET_WIDTH),
            e5_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e5_controller_summary.json", w=PAPER_CONFIRM_WINDOWS),
            e6_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e6_hub_cap_summary.json", w=PAPER_CONFIRM_WINDOWS),
            e8_summary=expand("data/pipeline/stage_1_rdh_thresholds/w{w}/e8_exclusivity_axes_summary.json", w=PAPER_CONFIRM_WINDOWS),
            rdh=expand("data/pipeline/stage_2_heuristic_component/w{w}/p1_rdh_pairs.parquet", w=PAPER_CONFIRM_WINDOWS),
            rdh_summary=expand("data/pipeline/stage_2_heuristic_component/w{w}/p1_rdh_pairs_summary.json", w=PAPER_CONFIRM_WINDOWS),
            sdh=expand("data/pipeline/stage_2_heuristic_component/w{w}/p2_sdh_pairs.parquet", w=PAPER_CONFIRM_WINDOWS),
            sdh_summary=expand("data/pipeline/stage_2_heuristic_component/w{w}/p2_sdh_pairs_summary.json", w=PAPER_CONFIRM_WINDOWS),
            e7=expand("data/pipeline/stage_3_pair_relations/w{w}/e7_{heuristic}_transfer_overlap.parquet", w=PAPER_CONFIRM_OVERLAP_WINDOWS, heuristic=["rdh", "sdh"]),
            e7_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e7_{heuristic}_transfer_overlap_summary.json", w=PAPER_CONFIRM_OVERLAP_WINDOWS, heuristic=["rdh", "sdh"]),
            e9_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e9_overlap_by_group_summary.json", w=PAPER_CONFIRM_OVERLAP_WINDOWS),
            e9=expand("data/pipeline/stage_3_pair_relations/w{w}/e9_overlap_by_group.parquet", w=PAPER_CONFIRM_OVERLAP_WINDOWS),
            earlier=expand("data/pipeline/stage_2_heuristic_component/w{w}/{name}", w=PAPER_DEV_WINDOWS, name=["p1_rdh_pairs.parquet", "p2_sdh_pairs.parquet"])      # 개발 창에서 이미 RDH 나 SDH pair 였던 것을 뺀 수치에 쓴다
        output: 
            "paper/numbers_confirm.tex"
        params:
            first=PAPER_CONFIRM_WINDOWS[0],
            last=PAPER_CONFIRM_WINDOWS[-1],
            overlap_first=PAPER_CONFIRM_OVERLAP_WINDOWS[0],
            overlap_last=PAPER_CONFIRM_OVERLAP_WINDOWS[-1],
            earlier_first=PAPER_DEV_WINDOWS[0],
            earlier_last=PAPER_DEV_WINDOWS[-1],
            bucket=STAGE1_E4_MAIN_BUCKET_WIDTH
        shell:
            """
            python -m src.paper.make_numbers \
                --data-root data/pipeline \
                --windows {params.first} {params.last} \
                --overlap-windows {params.overlap_first} {params.overlap_last} \
                --bucket {params.bucket} \
                --prefix Cf \
                --earlier-windows {params.earlier_first} {params.earlier_last} \
                --output {output}
            """


# 두 전송 계층(USDT, TRX)의 겹침, 두 걸음 경로, 생성 기록의 숫자 (e11, e12, e13). 개발 창은 Tl, 확인 창은 CfTl 로 시작하는 매크로.
if STAGE3_E11_DEV_WINDOWS:
    rule PAPER_NUMBERS_TWO_LAYER:
        resources:
            mem_mb=4096
        input: 
            code="src/paper/make_numbers_two_layer.py",
            numbers_code="src/paper/make_numbers.py",
            e11=expand("data/pipeline/stage_3_pair_relations/w{w}/e11_{heuristic}_two_layer_overlap.parquet", w=STAGE3_E11_DEV_WINDOWS, heuristic=["rdh", "sdh"]),
            e12=expand("data/pipeline/stage_3_pair_relations/w{w}/e12_{heuristic}_outside_transfers.parquet", w=STAGE3_E11_DEV_WINDOWS, heuristic=["rdh", "sdh"]),
            e12_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e12_{heuristic}_outside_transfers_summary.json", w=STAGE3_E11_DEV_WINDOWS, heuristic=["rdh", "sdh"]),
            e14=expand("data/pipeline/stage_3_pair_relations/w{w}/e14_{heuristic}_signer_relations.parquet", w=STAGE3_E11_DEV_WINDOWS, heuristic=["rdh", "sdh"]),
            e14_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e14_{heuristic}_signer_relations_summary.json", w=STAGE3_E11_DEV_WINDOWS, heuristic=["rdh", "sdh"]),
            e16=expand("data/pipeline/stage_3_pair_relations/w{w}/e16_permission_recall_summary.json", w=STAGE3_E11_DEV_WINDOWS),
            e16_pairs=expand("data/pipeline/stage_3_pair_relations/w{w}/e16_permission_recall.parquet", w=STAGE3_E11_DEV_WINDOWS),
            e15=expand("data/pipeline/stage_3_pair_relations/w{w}/e15_{heuristic}_activation_relations.parquet", w=STAGE3_E11_DEV_WINDOWS if stage3_e15_flag(STAGE3_E11_DEV_WINDOWS) else [], heuristic=["rdh", "sdh"]),
            e6_trx=expand("data/pipeline/stage_3_pair_relations/w{w}/e6_trx_hub_cap_summary.json", w=range(STAGE3_E11_DEV_WINDOWS[0] - STAGE3_E7_HISTORY_WINDOWS + 1, STAGE3_E11_DEV_WINDOWS[-1] + 1)),
            e13=expand("data/pipeline/stage_3_pair_relations/w{w}/e13_{layer}_funder_cap_summary.json", w=range(STAGE3_E11_DEV_WINDOWS[0] - STAGE3_E7_HISTORY_WINDOWS + 1, STAGE3_E11_DEV_WINDOWS[-1] + 1), layer=["usdt", "trx"])
        output: 
            "paper/numbers_two_layer.tex"
        params:
            first=STAGE3_E11_DEV_WINDOWS[0],
            last=STAGE3_E11_DEV_WINDOWS[-1],
            history=STAGE3_E7_HISTORY_WINDOWS,
            activation=stage3_e15_flag(STAGE3_E11_DEV_WINDOWS)
        shell:
            """
            python -m src.paper.make_numbers_two_layer \
                --data-root data/pipeline \
                --windows {params.first} {params.last} \
                --history-windows {params.history} \
                --prefix Tl \
                {params.activation} --permission \
                --output {output}
            """

if STAGE3_E11_CONFIRM_WINDOWS:
    rule PAPER_NUMBERS_TWO_LAYER_CONFIRM:
        resources:
            mem_mb=4096
        input: 
            code="src/paper/make_numbers_two_layer.py",
            numbers_code="src/paper/make_numbers.py",
            e11=expand("data/pipeline/stage_3_pair_relations/w{w}/e11_{heuristic}_two_layer_overlap.parquet", w=STAGE3_E11_CONFIRM_WINDOWS, heuristic=["rdh", "sdh"]),
            e12=expand("data/pipeline/stage_3_pair_relations/w{w}/e12_{heuristic}_outside_transfers.parquet", w=STAGE3_E11_CONFIRM_WINDOWS, heuristic=["rdh", "sdh"]),
            e12_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e12_{heuristic}_outside_transfers_summary.json", w=STAGE3_E11_CONFIRM_WINDOWS, heuristic=["rdh", "sdh"]),
            e14=expand("data/pipeline/stage_3_pair_relations/w{w}/e14_{heuristic}_signer_relations.parquet", w=STAGE3_E11_CONFIRM_WINDOWS, heuristic=["rdh", "sdh"]),
            e14_summary=expand("data/pipeline/stage_3_pair_relations/w{w}/e14_{heuristic}_signer_relations_summary.json", w=STAGE3_E11_CONFIRM_WINDOWS, heuristic=["rdh", "sdh"]),
            e16=expand("data/pipeline/stage_3_pair_relations/w{w}/e16_permission_recall_summary.json", w=STAGE3_E11_CONFIRM_WINDOWS),
            e16_pairs=expand("data/pipeline/stage_3_pair_relations/w{w}/e16_permission_recall.parquet", w=STAGE3_E11_CONFIRM_WINDOWS),
            selected=expand("data/pipeline/stage_2_heuristic_component/w{w}/{name}", w=STAGE3_E11_CONFIRM_WINDOWS, name=["p1_rdh_pairs.parquet", "p2_sdh_pairs.parquet"]),
            earlier=expand("data/pipeline/stage_2_heuristic_component/w{w}/{name}", w=PAPER_DEV_WINDOWS, name=["p1_rdh_pairs.parquet", "p2_sdh_pairs.parquet"]),
            e15=expand("data/pipeline/stage_3_pair_relations/w{w}/e15_{heuristic}_activation_relations.parquet", w=STAGE3_E11_CONFIRM_WINDOWS if stage3_e15_flag(STAGE3_E11_CONFIRM_WINDOWS) else [], heuristic=["rdh", "sdh"]),
            e6_trx=expand("data/pipeline/stage_3_pair_relations/w{w}/e6_trx_hub_cap_summary.json", w=range(STAGE3_E11_CONFIRM_WINDOWS[0] - STAGE3_E7_HISTORY_WINDOWS + 1, STAGE3_E11_CONFIRM_WINDOWS[-1] + 1)),
            e13=expand("data/pipeline/stage_3_pair_relations/w{w}/e13_{layer}_funder_cap_summary.json", w=range(STAGE3_E11_CONFIRM_WINDOWS[0] - STAGE3_E7_HISTORY_WINDOWS + 1, STAGE3_E11_CONFIRM_WINDOWS[-1] + 1), layer=["usdt", "trx"])
        output: 
            "paper/numbers_two_layer_confirm.tex"
        params:
            first=STAGE3_E11_CONFIRM_WINDOWS[0],
            last=STAGE3_E11_CONFIRM_WINDOWS[-1],
            earlier_first=PAPER_DEV_WINDOWS[0],
            earlier_last=PAPER_DEV_WINDOWS[-1],
            history=STAGE3_E7_HISTORY_WINDOWS,
            activation=stage3_e15_flag(STAGE3_E11_CONFIRM_WINDOWS)
        shell:
            """
            python -m src.paper.make_numbers_two_layer \
                --data-root data/pipeline \
                --windows {params.first} {params.last} \
                --history-windows {params.history} \
                --prefix CfTl \
                --earlier-windows {params.earlier_first} {params.earlier_last} \
                {params.activation} --permission \
                --output {output}
            """

# 부록·보충자료 표의 행
rule PAPER_TABLES:
    resources:
        mem_mb=2048
    input: 
        code="src/paper/make_tables.py",
        numbers="paper/numbers.tex",   # 같은 산출물을 읽으므로 numbers 뒤에 만든다
        e1=expand("data/pipeline/stage_0_dataset/w{w}/e1_menu_selection_results.csv", w=PAPER_WINDOWS)
    output: 
        "paper/tables.tex"
    params:
        first=PAPER_WINDOWS[0],
        last=PAPER_WINDOWS[-1],
        overlap_first=STAGE3_E7_WINDOWS[0],
        overlap_last=STAGE3_E7_WINDOWS[-1],
        bucket=STAGE1_E4_MAIN_BUCKET_WIDTH
    shell:
        """
        python -m src.paper.make_tables \
            --data-root data/pipeline \
            --windows {params.first} {params.last} \
            --overlap-windows {params.overlap_first} {params.overlap_last} \
            --bucket {params.bucket} \
            --output {output}
        """

# 그림. f1, f2 는 한 창(PAPER_FIGURE_WINDOW)의 분포, f3, f4 는 모든 창의 추이.
PAPER_FIGURE_WINDOW = PAPER_WINDOWS[0]
PAPER_FIGURES = expand("paper/figures/{name}.pdf", name=["f1_durations", "f2_axes", "f3_thresholds", "f4_overlap", "f5_signers"])

rule PAPER_F1_DURATIONS:
    input: 
        code="src/paper/figures/f1_durations.py",
        style="src/paper/figures/style.py",
        counts=f"data/pipeline/stage_0_dataset/w{PAPER_FIGURE_WINDOW}/p2_lagged_prov_dur_count.parquet",
        menus=f"data/pipeline/stage_0_dataset/w{PAPER_FIGURE_WINDOW}/e1_menu_selection_results.csv",
        flashness=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e3_flashness_summary.json",
        config="configs/stage_0_dataset/e1_frozen_config.json"
    output: 
        "paper/figures/f1_durations.pdf"
    shell:
        """
        python -m src.paper.figures.f1_durations \
            --duration-counts {input.counts} \
            --menus {input.menus} \
            --flashness {input.flashness} \
            --config {input.config} \
            --output {output}
        """

rule PAPER_F2_AXES:
    resources:
        mem_mb=2048
    input: 
        code="src/paper/figures/f2_axes.py",
        style="src/paper/figures/style.py",
        menuness=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e2_menuness_by_provider.parquet",
        menuness_summary=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e2_menuness_summary.json",
        flashness=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e3_flashness_by_provider.parquet",
        flashness_summary=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e3_flashness_summary.json",
        chi=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e4_W{STAGE1_E4_MAIN_BUCKET_WIDTH}_chi_by_pair.parquet",
        axes_summary=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e8_exclusivity_axes_summary.json",
        fleet_size=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e5_size_by_provider.parquet",
        fleet_size_summary=f"data/pipeline/stage_1_rdh_thresholds/w{PAPER_FIGURE_WINDOW}/e5_controller_summary.json"
    output: 
        "paper/figures/f2_axes.pdf"
    shell:
        """
        python -m src.paper.figures.f2_axes \
            --menuness {input.menuness} --menuness-summary {input.menuness_summary} \
            --flashness {input.flashness} --flashness-summary {input.flashness_summary} \
            --chi {input.chi} --axes-summary {input.axes_summary} \
            --size {input.fleet_size} --size-summary {input.fleet_size_summary} \
            --output {output}
        """

rule PAPER_F3_THRESHOLDS:
    input: 
        code="src/paper/figures/f3_thresholds.py",
        style="src/paper/figures/style.py",
        numbers="paper/numbers.tex"    # 같은 요약 파일들을 읽는다
    output: 
        "paper/figures/f3_thresholds.pdf"
    params:
        first=PAPER_WINDOWS[0],
        last=PAPER_WINDOWS[-1],
        dev_end=PAPER_DEV_END
    shell:
        """
        python -m src.paper.figures.f3_thresholds --data-root data/pipeline --windows {params.first} {params.last} --dev-end {params.dev_end} --output {output}
        """

rule PAPER_F4_OVERLAP:
    input: 
        code="src/paper/figures/f4_overlap.py",
        style="src/paper/figures/style.py",
        numbers="paper/numbers.tex"
    output: 
        "paper/figures/f4_overlap.pdf"
    params:
        first=STAGE3_E7_WINDOWS[0],
        last=STAGE3_E7_WINDOWS[-1],
        dev_end=PAPER_DEV_END
    shell:
        """
        python -m src.paper.figures.f4_overlap --data-root data/pipeline --windows {params.first} {params.last} --dev-end {params.dev_end} --output {output}
        """

# f5 는 자료를 읽지 않는 개념도다 (controller filter 와 서명 관계의 구분)
rule PAPER_F5_SIGNERS:
    input: 
        code="src/paper/figures/f5_signers.py",
        style="src/paper/figures/style.py"
    output: 
        "paper/figures/f5_signers.pdf"
    shell:
        """
        python -m src.paper.figures.f5_signers --output {output}
        """

# 원고와 보충자료 PDF. rule all 에는 넣지 않았다 (LaTeX 가 필요). 만들려면: snakemake --cores 1 paper/main.pdf
rule PAPER_PDF:
    input: 
        tex="paper/main.tex",
        supplementary="paper/supplementary.tex",
        numbers="paper/numbers.tex",
        numbers_confirm="paper/numbers_confirm.tex",
        numbers_two_layer="paper/numbers_two_layer.tex",
        numbers_two_layer_confirm="paper/numbers_two_layer_confirm.tex",
        tables="paper/tables.tex",
        figures=PAPER_FIGURES,
        bib="paper/refs.bib"
    output: 
        "paper/main.pdf",
        "paper/supplementary.pdf"
    shell:
        """
        sh paper/build.sh
        """
