"""순위 지표. 양성마다 '자기보다 점수가 높거나 같은 음성의 수' 를 한 번 구해 두고, 지표와 재추출을 그것으로 계산한다."""
import numpy as np

def positive_ranks(scores: np.ndarray, label: np.ndarray) -> tuple:
    """반환 : (order, negatives_above)
    order           : 양성의 행 번호, 점수가 높은 것부터
    negatives_above : 그 양성보다 점수가 높거나 같은 음성의 수 (order 와 같은 순서)
    """
    positive = np.flatnonzero(label)
    order = positive[np.argsort(-scores[positive], kind="stable")]
    negatives = np.sort(scores[~label])
    negatives_above = len(negatives) - np.searchsorted(negatives, scores[order], side="left")
    return order, negatives_above

def average_precision(negatives_above: np.ndarray, weights: np.ndarray = None) -> float:
    """average precision. 양성은 점수가 높은 순서로 놓여 있어야 한다. weights 는 양성마다의 가중치 (재추출에서 그 양성이 뽑힌 횟수)."""
    weights = np.ones(len(negatives_above)) if weights is None else weights
    positives_so_far = np.cumsum(weights)
    denominator = positives_so_far + negatives_above
    precision = np.divide(positives_so_far, denominator, out=np.zeros(len(weights)), where=denominator > 0)    # 가중치가 0 인 양성만 있는 앞머리는 0
    total = weights.sum()
    return float((weights * precision).sum() / total) if total > 0 else float("nan")

def top_k(negatives_above: np.ndarray, batches: np.ndarray, k: int) -> dict:
    """상위 k 개에서의 precision, recall, 그리고 찾은 blacklist batch 의 비율 (batch 안의 계정이 하나라도 상위 k 에 들면 찾은 것).

    batches : 양성마다의 batch (negatives_above 와 같은 순서)
    """
    rank = negatives_above + np.arange(1, len(negatives_above) + 1)       # 전체에서의 순위 (1 부터)
    inside = rank <= k
    n_batches = len(np.unique(batches))
    return {"k": int(k), "hits": int(inside.sum()), "precision": float(inside.sum() / k), "recall": float(inside.mean()) if len(inside) else float("nan"),
            "batch_recall": float(len(np.unique(batches[inside])) / n_batches) if n_batches else float("nan")}

def evaluate(scores: np.ndarray, label: np.ndarray, block: np.ndarray, multiples: list) -> dict:
    """한 모델의 지표. block : 행마다 blacklist 에 오르는 블록 (양성만 의미가 있다)."""
    order, negatives_above = positive_ranks(scores, label)
    n_positive = len(order)
    return {"n": int(len(scores)), "n_positive": int(n_positive), "n_batches": int(len(np.unique(block[order]))),
            "average_precision": average_precision(negatives_above),
            "top": [top_k(negatives_above, block[order], multiple * n_positive) for multiple in multiples]}

def bootstrap_difference(scores_a: np.ndarray, scores_b: np.ndarray, label: np.ndarray, block: np.ndarray, resamples: int, seed: int) -> dict:
    """average precision 의 차이 (a - b) 를 blacklist batch 단위로 다시 뽑아 95% 구간을 낸다. 음성은 그대로 둔다."""
    order_a, above_a = positive_ranks(scores_a, label)
    order_b, above_b = positive_ranks(scores_b, label)
    batches, batch_of = np.unique(block[label], return_inverse=True)     # 양성 (행 번호 순) 마다의 batch 번호
    positive = np.flatnonzero(label)
    place = {row: i for i, row in enumerate(positive)}
    index_a = np.array([place[row] for row in order_a])
    index_b = np.array([place[row] for row in order_b])
    rng = np.random.default_rng(seed)
    differences = np.empty(resamples)
    for r in range(resamples):
        times = np.bincount(rng.integers(0, len(batches), len(batches)), minlength=len(batches))      # batch 마다 뽑힌 횟수
        weights = times[batch_of].astype(float)
        differences[r] = average_precision(above_a, weights[index_a]) - average_precision(above_b, weights[index_b])
    observed = average_precision(above_a) - average_precision(above_b)
    low, high = np.percentile(differences, [2.5, 97.5])
    return {"difference": float(observed), "low": float(low), "high": float(high), "n_batches": int(len(batches)), "resamples": int(resamples)}
