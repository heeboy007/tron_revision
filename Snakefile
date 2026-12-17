
configfile:
    "config.json"
wildcard_constraints:
    window=r"\d+",
    menu_candidates=r"\d+"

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

rule all:
    input:
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p1_dur_cache.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p1_dur_cache_lagged.parquet", 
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
        mem_mb=4096
    input: 
        config="configs/stage_0_dataset/p2_frozen_config.json",
        code="src/pipeline/stage_0/provider/st0_p2_block_hist.py",
        data="data/pipeline/stage_0_dataset/w{window}/p1_dur_cache_lagged.parquet"
    output: 
        "data/pipeline/stage_0_dataset/w{window}/p2_lagged_prov_dur_count.parquet"
    shell:
        """
        python -m src.pipeline.stage_0.provider.st0_p2_block_hist \
            --data {wildcards.data} \
            --config {input.config} \
            --output {output}
        """