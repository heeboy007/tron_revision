
configfile:
    "config.json"

STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS = [*range(config["dev_start_window_no"], config["dev_end_window_no"] + 1)]
STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS = [*range(config["dev_lag_start_window_no"], config["dev_end_window_no"] + 1)]

wildcard_constraints:
    window=r"\d+"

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
        config="data/pipeline/stage_0_dataset/p1_frozen_config.json",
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
        config="data/pipeline/stage_0_dataset/p1_frozen_config.json",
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