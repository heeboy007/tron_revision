import numpy as np
import pandas as pd
import math

def generate_blind_range(
        menu_candidates: list[int], 
        blind_start_ratio: float, 
        blind_end_ratio: float
    ):
    bl = []
    for mc in menu_candidates:
        filter_start, filter_end = math.ceil(blind_start_ratio * mc), math.floor(blind_end_ratio * mc) + 1
        bl.append((filter_start, filter_end))
    return bl

def generate_blind_mask(
        max_duration: int,
        blind_range: list[(int, int)],
        cutoff_start: int,
        cutoff_end: int
    ):
    mask = np.ones((max_duration + 1,), dtype=np.bool)

    for filter_start, filter_end in blind_range:
        mask[filter_start:filter_end] = False

    mask[:cutoff_start] = False
    mask[cutoff_end+1:] = False
    return mask

def build_histogram_by_share(df:pd.DataFrame, cutoff_end: int):
    # so we have a histogram, based on shared votes
    histogram_by_share_wo_fill = df.groupby("dur")["votes"].sum().sort_index()
    raw_dur, raw_votes = histogram_by_share_wo_fill.index.to_numpy(), histogram_by_share_wo_fill.to_numpy(np.float64)
    max_duration = max(raw_dur.max(), cutoff_end)

    if raw_dur.min() == -1:
        undefined_durations = raw_votes[0]
        raw_dur, raw_votes = raw_dur[1:], raw_votes[1:] 
    else:
        undefined_durations = 0

    dur = np.arange(0, max_duration + 1)
    votes = np.zeros((max_duration + 1,), dtype=np.float64)
    votes[raw_dur] = raw_votes

    return max_duration, undefined_durations, dur, votes
