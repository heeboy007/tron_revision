import argparse
import pandas as pd
from pathlib import Path

from src.util.json_as_config import read_json
from src.experiment.stage_0.e1_menu_selection_process.load import (
    build_histogram_by_share, 
    generate_blind_mask,
    generate_blind_range
)
from src.experiment.stage_0.e1_menu_selection_process.baseline import (
    define_degree_by_CV
)
from src.experiment.stage_0.e1_menu_selection_process.significance import (
    fit_and_predict,
    excess_mass,
    bootstrap_excess,
    judge_menus
)
from src.experiment.stage_0.e1_menu_selection_process.peak import (
    count_providers_by_duration,
    find_peak
)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- block histogram(using lag) ---")
    parser.add_argument("-d", "--data", type=Path, help="data parquet contains paired provider-duration count")
    parser.add_argument("-c", "--config", type=Path, help="frozen config path")
    parser.add_argument("-o", "--output", type=Path, help="output path for generated markdown report")
    args = parser.parse_args()

    config_path = args.config
    data_path = args.data
    output_path = args.output

    df = pd.read_parquet(data_path, engine="pyarrow")

    # we can handle each aggregation using pandas with a bit more ease(than numpy).
    total_per_provider = df.groupby("src")["count"].transform("sum")
    df["votes"] = df["count"] / total_per_provider

    conf = read_json(config_path)

    # check rate sanity
    menu_candidates = sorted(conf["hurisitc_menu_choice"]) #just sorting them in case someone stupid enough shoves in random values
    bls, mls = conf["blind_log_space"], conf["max_log_space"]
    assert 0 < bls < mls <= 0.5, "[config] blind_log_space and max_log_space should be less than 0.5"

    min_normal_rate_increase = min((menu_candidates[i + 1] / menu_candidates[i] for i in range(len(menu_candidates) - 1)))
    blind_start_ratio, blind_end_ratio = min_normal_rate_increase ** (-bls), min_normal_rate_increase ** bls
    max_start_ratio, max_end_ratio = min_normal_rate_increase ** (-mls), min_normal_rate_increase ** mls
    cutoff_start, cutoff_end = conf["cutoff_start"], conf["cutoff_end"]
    
    max_duration, _, dur, votes = build_histogram_by_share(df, cutoff_end)

    # ----------- COND 1
    blind_range = generate_blind_range(
        menu_candidates=menu_candidates,
        blind_start_ratio=blind_start_ratio,
        blind_end_ratio=blind_end_ratio,
    )
    mask = generate_blind_mask(
        max_duration=max_duration,
        blind_range=blind_range,
        cutoff_start=cutoff_start,
        cutoff_end=cutoff_end
    )

    in_range = slice(cutoff_start, cutoff_end + 1)
    dur = dur[in_range]
    votes = votes[in_range]
    mask = mask[in_range]

    chosen, _ = define_degree_by_CV(
        blind_range=blind_range, 
        dur=dur,
        votes=votes,
        mask=mask
    )

    baseline_pred = fit_and_predict(dur, votes, mask, chosen)
    
    bs_result = bootstrap_excess(
        df, 
        dur=dur,
        mask=mask,
        degree=chosen,
        menu_candidates=menu_candidates,
        blind_start_ratio=blind_start_ratio,
        blind_end_ratio=blind_end_ratio
    )

    result_1 = judge_menus(bs_result, menu_candidates)

    # ----------- COND 2
    histogram_by_provider_count = count_providers_by_duration(df, dur)

    result_2 = pd.DataFrame()
    for index, menu in enumerate(menu_candidates):
        peak = find_peak(dur, histogram_by_provider_count, menu, blind_start_ratio, blind_end_ratio, max_start_ratio, max_end_ratio)
        basline_comp = excess_mass(dur, votes, baseline_pred, menu, blind_start_ratio, blind_end_ratio)
        raw = { **peak, **basline_comp }
        df_dictionary = pd.DataFrame(raw, index=[index])
        pd.concat([result_2, df_dictionary], ignore_index=True)
        result_2 = pd.concat([result_2, df_dictionary], ignore_index=True)

    merged = pd.merge(result_1, result_2, on="menu", how="inner")
    merged["chosen_degree"] = chosen
    merged["selected"] = merged["passed"] & merged["peak_inside"]
    merged.to_csv(output_path, index=False)