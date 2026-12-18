import numpy as np
import statsmodels.api as sm
import math

def fit_and_predict(
        dur: np.ndarray[np.int64],
        votes: np.ndarray[np.float64],
        mask: np.ndarray[np.bool],
        degree: int
    ):
    """
    blind 창 밖의 점만으로 포아송 회귀를 맞추고, 모든 duration의 기준선 높이를 돌려준다.

    dur: 맞춤 범위의 모든 정수 (오름차순, 빈 곳 없음)
    votes:     duration별 표 수 (표가 없으면 0.0)
    반환:      기준선 (durations와 같은 길이). 수렴 실패면 None.
    """
    # log, minmax to [-1, 1].
    log_d = np.log(dur)
    scaled = 2.0 * (log_d - log_d[0]) / (log_d[-1] - log_d[0]) - 1.0

    X = np.polynomial.legendre.legvander(scaled, degree)
    model = sm.GLM(votes[mask], X[mask], family=sm.families.Poisson()).fit()
    if not model.converged:
        return None

    pred = model.predict(X)
    # 포아송 회귀의 성질: 맞춘 점들에서 기준선의 합 = 실제 표의 합
    assert math.isclose(pred[mask].sum(), votes[mask].sum(), rel_tol=1e-6)
    return pred

def poisson_deviance(actual: np.ndarray, predicted: np.ndarray) -> float:
    """포아송 이탈도의 합. 맞춤이 줄이려는 바로 그 양이다. 작을수록 잘 맞는다.

    한 점의 값: 2 * (actual * log(actual / predicted) - (actual - predicted))
    actual이 0이면 앞 항이 0이 되어 2 * predicted만 남는다.
    """
    log_term = np.zeros_like(actual)
    positive = actual > 0
    log_term[positive] = actual[positive] * np.log(actual[positive] / predicted[positive])
    return float(2.0 * np.sum(log_term - (actual - predicted)))

def define_degree_by_CV(blind_range, dur, votes, mask, candidate_degrees=range(1, 11)):
    """빈 구간을 하나씩 빼는 교차검증으로 차수를 고른다.

    1. 양 끝 빈 구간은 항상 맞춤에 남긴다 (빼면 바깥 연장 예측이 되어 실제 쓰임과 달라진다).
    2. 안쪽 빈 구간을 하나씩 빼고 맞춘 뒤, 뺀 구간에서 포아송 이탈도를 잰다.
    3. 이탈도 평균이 가장 작은 차수(best)를 찾는다.
    4. 낮은 차수부터 보면서, best와 '구별되지 않는' 첫 차수를 고른다.
       구별 기준: 같은 구간끼리 뺀 차이(그 차수 - best)의 평균이 그 차이의 표준오차 이하.

    구간마다 크기가 크게 달라서 이탈도 자체의 표준오차는 쓸 수 없다 (차이를 다 덮어 버린다).
    그래서 같은 구간끼리 짝지어 뺀 차이를 본다.

    반환: (고른 차수, 차수별 {mean, diff_mean, diff_se} 표). 수렴 실패한 차수는 표에서 빠진다.
    """
    inner_gaps = [(blind_range[i][1] - dur[0], blind_range[i+1][0] - dur[0]) for i in range(len(blind_range) - 1)]
    assert len(inner_gaps) >= 2, "안쪽 빈 구간이 2개 이상 있어야 한다"

    scores = {}
    for degree in candidate_degrees:
        fold_scores = []
        for start, end in inner_gaps:
            train_mask = mask.copy()
            train_mask[start:end] = False          # 이 구간을 맞춤에서 뺀다
            pred = fit_and_predict(dur, votes, train_mask, degree)
            if pred is None:                        # 수렴 실패 -> 이 차수는 탈락
                fold_scores = None
                break
            fold_scores.append(poisson_deviance(votes[start:end], pred[start:end]))
        if fold_scores is not None:
            scores[degree] = np.array(fold_scores)

    best = min(scores, key=lambda d: scores[d].mean())
    table, chosen = {}, None
    for degree in sorted(scores):
        diff = scores[degree] - scores[best]        # 같은 구간끼리 뺀다
        diff_mean = diff.mean()
        diff_se = diff.std(ddof=1) / np.sqrt(len(diff))
        table[degree] = {"mean": scores[degree].mean(), "diff_mean": diff_mean, "diff_se": diff_se}
        #most simple, but with less mean than standard error will be selected. 
        if chosen is None and diff_mean <= diff_se:
            chosen = degree
    return chosen, table