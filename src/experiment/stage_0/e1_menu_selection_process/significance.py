import numpy as np
import pandas as pd
import math
from statsmodels.stats.multitest import multipletests

from src.experiment.stage_0.e1_menu_selection_process.baseline import fit_and_predict

def excess_mass(
        dur: np.ndarray, 
        votes: np.ndarray, 
        baseline_pred: np.ndarray,
        menu: int, 
        blind_start_ratio: float, 
        blind_end_ratio: float) -> dict:
    """
    초과 질량 비교.
    """
    low, high = math.ceil(blind_start_ratio * menu), math.floor(blind_end_ratio * menu)
    inside = (dur >= low) & (dur <= high)
    actual = votes[inside].sum()
    expected = baseline_pred[inside].sum()
    return {
        "menu": menu, 
        "lo": low, 
        "hi": high, 
        "actual": actual, 
        "expected": expected,
        "excess": actual - expected, 
        "ratio": (actual - expected) / expected
    }

def bootstrap_excess(df: pd.DataFrame, dur: np.ndarray, mask: np.ndarray, degree: int,
                     menu_candidates: list[int], blind_start_ratio: float, blind_end_ratio: float,
                     n_boot: int = 2000, seed: int = 0) -> np.ndarray:
    """제공자를 다시 뽑아(복원 추출) 초과 질량을 n_boot번 다시 계산한다.

    df:   p2 표에 votes 열이 붙은 것 (src, dur, count, votes). 자르기 전의 전체 표.
    dur:  맞춤 범위의 모든 정수 (main의 dur[in_range])
    mask: 같은 길이. True = 맞출 때 쓰는 점 (main의 mask[in_range])
    반환: (n_boot, 메뉴 수) 배열. 수렴 실패한 반복은 그 줄 전체가 NaN.

    제공자의 표(votes)는 고정이다. 바뀌는 것은 '어느 제공자가 몇 번 뽑혔는가'뿐이다.
    차수도 고정이다 (전체 데이터에서 한 번 고른 값을 넘긴다).
    """
    # 제공자마다 0..N-1 번호를 붙인다. 범위 안에 위임이 없는 제공자도 뽑힐 수 있어야 하므로
    # 번호는 자르기 전의 전체 표에서 붙인다.
    provider_no, providers = pd.factorize(df["src"])
    n_providers = len(providers)

    in_range = ((df["dur"] >= dur[0]) & (df["dur"] <= dur[-1])).to_numpy()
    position = (df["dur"].to_numpy()[in_range] - dur[0])      # 배열 안에서의 위치
    row_provider = provider_no[in_range]
    row_votes = df["votes"].to_numpy()[in_range]

    rng = np.random.default_rng(seed)
    result = np.full((n_boot, len(menu_candidates)), np.nan)
    for b in range(n_boot):
        # N명 중 N명을 복원 추출 = 제공자별로 '몇 번 뽑혔는지' (합이 N)
        times_drawn = rng.multinomial(n_providers, np.full(n_providers, 1.0 / n_providers))
        votes_b = np.bincount(position, weights=times_drawn[row_provider] * row_votes, minlength=len(dur))

        pred = fit_and_predict(dur, votes_b, mask, degree)
        if pred is None:
            continue
        result[b] = [excess_mass(dur, votes_b, pred, menu, blind_start_ratio, blind_end_ratio)["excess"]
                     for menu in menu_candidates]
    return result

def judge_menus(boot_excess: np.ndarray, menu_candidates: list[int], alpha: float = 0.05) -> pd.DataFrame:
    """부트스트랩 결과에서 메뉴별 p값을 내고 BH-FDR로 판정한다.

    p값 = (초과 질량이 0 이하인 반복 수 + 1) / (유효한 반복 수 + 1)
    """
    valid = boot_excess[~np.isnan(boot_excess).any(axis=1)]
    n_valid = len(valid)
    p_values = ((valid <= 0).sum(axis=0) + 1) / (n_valid + 1)
    passed, p_adjusted, _, _ = multipletests(p_values, alpha=alpha, method="fdr_bh")
    return pd.DataFrame({
        "menu": menu_candidates,
        "boot_mean": valid.mean(axis=0),
        "boot_sd": valid.std(axis=0, ddof=1),
        "p_value": p_values,
        "p_adjusted": p_adjusted,
        "passed": passed,
        "n_valid": n_valid,
    })