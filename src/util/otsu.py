import numpy as np

SAME_SCORE_TOLERANCE = 1e-12        # 집단 간 분산이 이 비율 안에서 같으면 동률로 본다

def otsu_split(split_by, y, weights=None) -> dict:
    """집단 간 분산이 최대인 자리를 찾는다.

    split_by : 가르는 기준 값 (예: 지속 시간, 진입 차수, 컨트롤러 크기)
    y        : 두 집단으로 갈렸는지 보려는 값 (예: log(지속 시간 + 1))
    weights  : 각 원소의 가중치. None 이면 전부 1

    반환 (dict)
      lower        : 아래 집단에서 가장 큰 split_by 값
      upper        : 위 집단에서 가장 작은 split_by 값   -> 경계는 lower 와 upper 사이 어디든 같은 분할이다
      separability : 집단 간 분산 / 전체 분산 (0~1)
      n_candidates : 시험한 자리의 수
    동률(같은 점수의 자리가 여럿)이면 lower 는 가장 낮은 자리, upper 는 가장 높은 자리의 것이다.
    """
    split_by = np.asarray(split_by)
    y = np.asarray(y, dtype=np.float64)
    weights = np.ones(len(y)) if weights is None else np.asarray(weights, dtype=np.float64)
    assert len(split_by) == len(y) == len(weights)
    assert (weights >= 0).all(), "가중치는 음수일 수 없다"

    # 1. split_by 값이 같은 원소끼리 합친다: 값마다 (가중치 합, 가중치*y 합, 가중치*y^2 합)
    levels, level_no = np.unique(split_by, return_inverse=True)
    w = np.bincount(level_no, weights=weights, minlength=len(levels))
    wy = np.bincount(level_no, weights=weights * y, minlength=len(levels))
    wyy = np.bincount(level_no, weights=weights * y * y, minlength=len(levels))

    has_weight = w > 0                       # 가중치가 0인 값은 후보에서 뺀다
    levels, w, wy, wyy = levels[has_weight], w[has_weight], wy[has_weight], wyy[has_weight]
    assert len(levels) >= 2, "서로 다른 값이 2개 이상 있어야 가를 수 있다"

    # 2. i번째 자리 = levels[0..i] 가 아래 집단, levels[i+1..] 가 위 집단
    total_w, total_wy = w.sum(), wy.sum()
    lower_w = np.cumsum(w)[:-1]
    lower_wy = np.cumsum(wy)[:-1]
    upper_w = total_w - lower_w
    upper_wy = total_wy - lower_wy

    lower_mean = lower_wy / lower_w
    upper_mean = upper_wy / upper_w
    between = (lower_w / total_w) * (upper_w / total_w) * (lower_mean - upper_mean) ** 2

    # 3. 최대인 자리. 동률이면 가장 낮은 자리부터 가장 높은 자리까지를 한 구간으로 본다
    best = between.max()
    tied = np.flatnonzero(between >= best * (1 - SAME_SCORE_TOLERANCE))
    first, last = tied[0], tied[-1]

    total_variance = wyy.sum() / total_w - (total_wy / total_w) ** 2
    return {
        "lower": levels[first].item(),
        "upper": levels[last + 1].item(),
        "separability": float(best / total_variance) if total_variance > 0 else 0.0,
        "n_candidates": len(between),
    }

def otsu_with_bins(x, bins=100, lo=0.0, hi=1.0):
    h, e = np.histogram(x, bins=bins, range=(lo, hi))
    c = (e[:-1] + e[1:]) / 2
    w0 = np.cumsum(h); w1 = w0[-1] - w0
    s0 = np.cumsum(h * c)
    mu0 = s0 / np.maximum(w0, 1); mu1 = (s0[-1] - s0) / np.maximum(w1, 1)
    return float(e[np.argmax(w0 * w1 * (mu0 - mu1) ** 2) + 1])