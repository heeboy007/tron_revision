
configfile:
    "config.json"

STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS = [*range(config["dev_start_window_no"], config["dev_end_window_no"])]
STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS = [*range(config["dev_lag_start_window_no"], config["dev_end_window_no"])]

rule all:
    input:
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p1_dur_cache.parquet", 
            st0_p1_dnw=STAGE0_P1_CACHE_DURATION_NORMAL_WINDOWS),
        expand("data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p1_dur_cache_lagged.parquet", 
            st0_p1_dlw=STAGE0_P1_CACHE_DURATION_LAGGED_WINDOWS)

rule STAGE0_P1_CACHE_DURATION_NORMAL:
    input: 
        config="data/pipeline/stage_0_dataset/p1_frozen_config.json",
        code="src/pipeline/stage_0/provider/st0_p1_cache_duration.py"
    output: 
        "data/pipeline/stage_0_dataset/w{st0_p1_dnw}/p1_dur_cache.parquet",
    wildcard_constraints:
        st0_p1_dnw=r"\d+"
    shell:
        """
        python -m src.pipeline.stage_0.provider.st0_p1_cache_duration \
            --window {wildcards.st0_p1_dnw} \
            --config {input.config} \
            --output {output}
        """

rule STAGE0_P1_CACHE_DURATION_LAGGED:
    input: 
        config="data/pipeline/stage_0_dataset/p1_frozen_config.json",
        code="src/pipeline/stage_0/provider/st0_p1_cache_duration.py"
    output: 
        "data/pipeline/stage_0_dataset/w{st0_p1_dlw}/p1_dur_cache_lagged.parquet"
    wildcard_constraints:
        st0_p1_dlw=r"\d+"
    shell:
        """
        python -m src.pipeline.stage_0.provider.st0_p1_cache_duration \
            --window {wildcards.st0_p1_dlw} \
            --lagged \
            --config {input.config} \
            --output {output}
        """