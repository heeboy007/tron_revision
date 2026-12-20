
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
    STAGE1_E4_BUCKET_WIDTHS = json.load(f)["bucket_widths"]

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
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p4_cache_interval.parquet", 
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
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS)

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

rule STAGE0_P4_CACHE_INTERVAL:
    resources:
        mem_mb=4096
    input: 
        config="configs/stage_0_dataset/p1_frozen_config.json",
        code="src/pipeline/stage_0/sponsor/st0_p4_cache_interval.py"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p4_cache_interval.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.sponsor.st0_p4_cache_interval \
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