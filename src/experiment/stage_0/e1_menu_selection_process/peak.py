import math

import numpy as np
import pandas as pd

def count_providers_by_duration(df: pd.DataFrame, dur: np.ndarray) -> np.ndarray:
    """duration마다, 그 duration으로 한 번이라도 위임한 서로 다른 제공자의 수.

    df:  p2 표 (src, dur, count). (src, dur) 쌍마다 한 줄이어야 한다.
    dur: 맞춤 범위의 모든 정수 (main의 dur[in_range])
    반환: dur와 같은 길이의 정수 배열.

    위임이 1건이든 1000건이든 한 duration에서는 1명으로 센다.
    그래서 어떤 제공자도 한 자리의 값을 1보다 많이 바꾸지 못한다.
    """
    #this assertions is not really needed... but LLM insists anyway.
    assert not df.duplicated(["src", "dur"]).any(), "(src, dur) pair dulication detected, check data sanity"
    in_range = (df["dur"] >= dur[0]) & (df["dur"] <= dur[-1])
    position = (df.loc[in_range, "dur"] - dur[0]).to_numpy()
    return np.bincount(position, minlength=len(dur))

def find_peak(dur: np.ndarray, provider_count: np.ndarray, menu: int,
              blind_start_ratio: float, blind_end_ratio: float,
              max_start_ratio: float, max_end_ratio: float) -> dict:
    """조건 2: 탐색 범위(max) 안에서 제공자가 가장 많이 일치한 duration이 판정선(blind 창) 안쪽에 있는가.

    최고점 = 탐색 범위에서 provider_count가 가장 큰 duration.
    같은 값이 여럿이면 가장 짧은 duration을 최고점으로 본다.
    판정선의 양 끝 블록에 걸린 최고점은 통과시키지 않는다.
    """
    search_lo, search_hi = math.ceil(menu * max_start_ratio), math.floor(menu * max_end_ratio)
    blind_lo, blind_hi = math.ceil(menu * blind_start_ratio), math.floor(menu * blind_end_ratio)
    assert dur[0] <= search_lo and search_hi <= dur[-1], "탐색 범위가 맞춤 범위를 벗어난다"

    in_search = (dur >= search_lo) & (dur <= search_hi)
    peak_position = np.argmax(provider_count[in_search])    # 동점이면 가장 앞(가장 짧은 duration)
    peak_dur = int(dur[in_search][peak_position])

    return {
        "menu": menu,
        "search_lo": search_lo, "search_hi": search_hi,
        "blind_lo": blind_lo, "blind_hi": blind_hi,
        "peak_dur": peak_dur,
        "peak_providers": int(provider_count[in_search][peak_position]),
        "peak_inside": blind_lo < peak_dur < blind_hi,
    }