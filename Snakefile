
configfile:
    "config.json"
wildcard_constraints:
    window=r"\d+",
    menu_candidates=r"\d+",
    bucket=r"\d+"

def ceil_num(x):
    return -(-x // 1) if isinstance(x, float) else x

def calcualte_windows(is_lagged = False):
    needed = config["warmup_window_block_size"]
    if is_lagged:
        needed += config["lag_window_block_size"]
    start = int(config["dev_start_window_no"] + ceil_num(needed / config["window_block_size"]))
    end = config["dev_end_window_no"] + 1
    return [*range(start, end)]

STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS = calcualte_windows()
STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS = calcualte_windows(is_lagged=True)

import json
with open("configs/stage_1_rdh_thresholds/e4_frozen_config.json") as f:
    _e4_config = json.load(f)
    STAGE1_E4_BUCKET_WIDTHS = _e4_config["bucket_widths"]
    STAGE1_E4_MAIN_BUCKET_WIDTH = _e4_config["main_bucket_width"]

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
        expand("data/pipeline/stage_3_lp_features/w{st0_p1_dnw}/e6_in_degree_by_payee.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_3_lp_features/w{st0_p1_dnw}/e6_hub_cap_summary.json", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        "data/pipeline/stage_0_dataset/initial_balance/p7_initial_balance.parquet",
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p8_standing_pairs.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_rdh_f3/w{st0_p1_dlw}/p1_rdh_pairs.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_rdh_f3/w{st0_p1_dlw}/p1_rdh_pairs_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_rdh_f3/w{st0_p1_dlw}/p2_sdh_pairs.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS),
        expand("data/pipeline/stage_2_rdh_f3/w{st0_p1_dlw}/p2_sdh_pairs_summary.json", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS)

rule STAGE0_P1_CACHE_DURATION_NORMAL:
    resources:
        mem_mb=4096
    input: 
        config="configs/stage_0_dataset/p1_frozen_config.json",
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
        config="configs/stage_0_dataset/p1_frozen_config.json",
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
        config="configs/stage_0_dataset/p1_frozen_config.json",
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

rule STAGE0_P6_CACHE_SIGNER:
    resources:
        mem_mb=2048
    input: 
        config="configs/stage_0_dataset/p1_frozen_config.json",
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
        mem_mb=4096
    input: 
        config="configs/stage_0_dataset/p1_frozen_config.json",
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
        window_config="configs/stage_0_dataset/p1_frozen_config.json",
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
        parquet="data/pipeline/stage_3_lp_features/w{window}/e6_in_degree_by_payee.parquet",
        summary="data/pipeline/stage_3_lp_features/w{window}/e6_hub_cap_summary.json"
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
        parquet="data/pipeline/stage_2_rdh_f3/w{window}/p1_rdh_pairs.parquet",
        summary="data/pipeline/stage_2_rdh_f3/w{window}/p1_rdh_pairs_summary.json"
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
        parquet="data/pipeline/stage_2_rdh_f3/w{window}/p2_sdh_pairs.parquet",
        summary="data/pipeline/stage_2_rdh_f3/w{window}/p2_sdh_pairs_summary.json"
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
