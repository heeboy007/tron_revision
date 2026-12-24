import argparse
import json
import os
import numpy as np
import pandas as pd
import lightgbm as lgb
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json
from src.experiment.stage_4.features import Snapshot, read_blacklist, labels, column_groups
from src.experiment.stage_4.metrics import evaluate, bootstrap_difference

"""전송만 쓰는 baseline 에 RDH-recv-hop (또는 placebo) 을 더했을 때 blacklist 예측이 나아지는지 잰다 (documents/baseline_rational.md).

모델 : baseline                      전송·계정 생성·blacklist 이웃 feature 만 쓴 LightGBM
       <family>_joint                baseline 의 feature 와 새 feature 를 한 모델에
       <family>_joint_monotone       같은 것, 새 feature 가 커지면 점수가 내려가지 않게 제약
       <family>_odds                 baseline 의 점수 + (새 feature 가 켜진 계정에만) 숫자 하나
       <family>_residual             baseline 의 점수 + 새 feature 만으로 맞춘 얕은 나무들
       family 는 rdh (RDH-recv-hop) 와 placebo (위임을 받은 모든 recipient 로 만든 같은 feature).
점수는 모두 logit 이다. seed 마다 (음성 표본이 다르다) 따로 학습하고, 최종 순위는 seed 들의 점수 평균으로 낸다.

odds 와 residual 은 baseline 의 점수를 밑값 (offset) 으로 두고 맞춘다. 학습 행에 대한 밑값은 그 행을 빼고 학습한 baseline 의 점수다
(계정을 둘로 나눠, 한쪽으로 학습한 모델로 다른 쪽을 잰다): 자기가 학습에 쓰인 모델의 점수는 양성에 너무 높아서, 그대로 쓰면 새 feature 가 맡을 몫이 없어진다.

--phase validation : 학습 스냅샷들로 학습하고, 검증 스냅샷 전체에 점수를 매긴다. 나무 수는 검증 스냅샷의 표본에서 조기 종료로 정한다.
                     먼저 baseline 의 설정을 고른다: config 의 baseline_grid 의 조합마다 baseline 만 학습해서, 검증 스냅샷 표본의 average precision
                     (seed 평균) 이 가장 높은 조합. 그 설정을 baseline 과 joint 계열에 똑같이 쓴다 (baseline 에 가장 유리한 설정에서 비교한다).
                     family 마다 네 방식 가운데 average precision 이 가장 높은 것을 고른다.
--phase final      : 검증 스냅샷까지 넣어 다시 학습하고 (나무 수와 고른 방식은 validation 의 요약에서), 평가 스냅샷 전체에 점수를 매긴다.
                     baseline 의 설정도 validation 의 요약에서 읽는다.
                     baseline 과의 차이, placebo 와의 차이를 blacklist batch 단위 재추출로 낸다.
"""

META = ["account", "label", "block"]
METHODS = ["joint", "joint_monotone", "odds", "residual"]
FAMILIES = ["rdh", "placebo"]

def load_sample(paths: list, seed: int) -> tuple:
    """e17 의 표본들에서 그 seed 의 행만. 반환 : (accounts, y, X, columns)"""
    frames = []
    for path in paths:
        frame = pd.read_parquet(path, engine="pyarrow")
        frames.append(frame[frame[f"seed_{seed}"]])
    table = pd.concat(frames, ignore_index=True)
    columns = [name for name in table.columns if name not in META and not name.startswith("seed_")]
    return table["account"].to_numpy(), table["label"].to_numpy(dtype=np.float64), table[columns].to_numpy(dtype=np.float32), columns

def fold_of(accounts: np.ndarray) -> np.ndarray:
    """계정을 둘로 나눈다 (0 또는 1). 같은 계정은 어느 스냅샷에서든 같은 쪽이다."""
    return ((accounts.astype(np.uint64) * np.uint64(2654435761)) >> np.uint64(16)) & np.uint64(1)

def fit(X, y, params: dict, seed: int, rounds: int, valid: tuple = None, early: int = None,
        offset=None, valid_offset=None, monotone: list = None) -> tuple:
    """LightGBM 하나를 학습한다. valid = (X, y) 를 주면 그 표본의 average precision 으로 조기 종료한다. 반환 : (모델, 쓴 나무 수)"""
    settings = dict(params, seed=seed)
    if monotone is not None:
        settings["monotone_constraints"] = monotone
    train = lgb.Dataset(X, label=y, init_score=offset)
    if valid is None:
        return lgb.train(settings, train, num_boost_round=rounds), rounds
    valid_set = lgb.Dataset(valid[0], label=valid[1], init_score=valid_offset, reference=train)
    model = lgb.train(settings, train, num_boost_round=rounds, valid_sets=[valid_set], callbacks=[lgb.early_stopping(early, verbose=False)])
    return model, int(model.best_iteration)

def raw(model, X, rounds: int) -> np.ndarray:
    """모델의 점수 (logit). 밑값을 주고 학습한 모델이면 밑값은 들어 있지 않다."""
    return model.predict(X, raw_score=True, num_iteration=rounds)

def out_of_fold(X, y, accounts, params: dict, seed: int, rounds: int) -> np.ndarray:
    """학습 행마다, 그 계정이 속하지 않은 쪽으로 학습한 baseline 의 점수."""
    fold = fold_of(accounts)
    scores = np.empty(len(y))
    for held_out in (0, 1):
        inside = fold == held_out
        model, _ = fit(X[~inside], y[~inside], params, seed, rounds)
        scores[inside] = raw(model, X[inside], rounds)
    return scores

def odds_shift(offset: np.ndarray, y: np.ndarray, on: np.ndarray) -> float:
    """켜진 계정의 점수에 더할 숫자 d: 켜진 계정에서 sum(y) = sum(sigmoid(offset + d)) 가 되는 값 (-20 ... 20 안에서)."""
    if on.sum() == 0:
        return 0.0
    target, base = y[on].sum(), offset[on]
    low, high = -20.0, 20.0
    for _ in range(60):
        middle = (low + high) / 2.0
        if (1.0 / (1.0 + np.exp(-(base + middle)))).sum() < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0

def grid_settings(grid: dict) -> list:
    """baseline_grid ({이름: [값, ...]}) 의 모든 조합. 반환 : [{이름: 값}, ...]"""
    settings = [{}]
    for name, values in grid.items():
        settings = [dict(setting, **{name: value}) for setting in settings for value in values]
    return settings

def choose_baseline(train_paths: list, valid_path: Path, conf: dict, snapshot_length: int) -> tuple:
    """baseline 의 설정을 고른다. 반환 : (고른 설정, 조합마다의 기록)"""
    candidates = grid_settings(conf["baseline_grid"])
    scores = [[] for _ in candidates]
    for seed in conf["seeds"]:
        _, y, X, columns = load_sample(train_paths, seed)
        _, yv, Xv, _ = load_sample([valid_path], seed)
        index = {name: j for j, name in enumerate(columns)}
        base = [index[name] for name in column_groups(columns, snapshot_length)["baseline"]]
        Xb, Xvb = X[:, base], Xv[:, base]
        del X, Xv
        for i, candidate in enumerate(candidates):
            model, _ = fit(Xb, y, dict(conf["model"], **candidate), seed, conf["max_rounds"], valid=(Xvb, yv), early=conf["early_stopping_rounds"])
            scores[i].append(float(model.best_score["valid_0"]["average_precision"]))
            print(f"[e18] grid seed {seed} {candidate}: {scores[i][-1]:.6f}", flush=True)
    record = [{"settings": candidate, "average_precision_by_seed": values, "average_precision": float(np.mean(values))} for candidate, values in zip(candidates, scores)]
    best = max(range(len(candidates)), key=lambda i: record[i]["average_precision"])     # 같으면 앞의 조합
    return candidates[best], record

def train_seed(seed: int, train: tuple, valid: tuple, groups: dict, conf: dict, methods: dict, fixed_rounds: dict) -> tuple:
    """seed 하나의 모델들을 학습한다.

    train, valid : (accounts, y, X, columns). valid 는 조기 종료용 표본 (final 에서는 None)
    methods      : family -> 학습할 방식들
    fixed_rounds : 모델 이름 -> 나무 수 (final: validation 에서 정한 값). valid 가 있으면 쓰지 않는다
    반환 : (score: X -> {모델 이름: 점수}, 나무 수 {모델 이름: n}, odds 의 숫자 {family: d})
    """
    accounts, y, X, columns = train
    index = {name: j for j, name in enumerate(columns)}
    base = [index[name] for name in groups["baseline"]]
    early = valid is not None
    rounds_of = lambda name, limit: limit if early else fixed_rounds[name]
    Xv, yv = (valid[2], valid[1]) if early else (None, None)

    model, n = fit(X[:, base], y, conf["model"], seed, rounds_of("baseline", conf["max_rounds"]),
                   valid=(Xv[:, base], yv) if early else None, early=conf["early_stopping_rounds"])
    rounds = {"baseline": n}
    baseline = (model, n)
    offset = out_of_fold(X[:, base], y, accounts, conf["model"], seed, n)
    valid_offset = raw(model, Xv[:, base], n) if early else None

    fitted, shifts = {}, {}
    for family, chosen in methods.items():
        new = [index[name] for name in groups[family]]
        on_column = index[groups[f"{family}_on"]]
        for method in chosen:
            name = f"{family}_{method}"
            if method in ("joint", "joint_monotone"):
                monotone = [0] * len(base) + [1] * len(new) if method == "joint_monotone" else None
                model, n = fit(X[:, base + new], y, conf["model"], seed, rounds_of(name, conf["max_rounds"]),
                               valid=(Xv[:, base + new], yv) if early else None, early=conf["early_stopping_rounds"], monotone=monotone)
                fitted[name] = ("joint", base + new, model, n)
            elif method == "odds":
                shifts[family] = odds_shift(offset, y, X[:, on_column] > 0)
                fitted[name] = ("odds", on_column, shifts[family], 0)
                n = 0
            elif method == "residual":
                model, n = fit(X[:, new], y, conf["residual_model"], seed, rounds_of(name, conf["residual_max_rounds"]),
                               valid=(Xv[:, new], yv) if early else None, early=conf["residual_early_stopping_rounds"],
                               offset=offset, valid_offset=valid_offset)
                fitted[name] = ("residual", new, model, n)
            rounds[name] = n

    def score(X_all: np.ndarray) -> dict:
        base_score = raw(baseline[0], X_all[:, base], baseline[1])
        scores = {"baseline": base_score}
        for name, (kind, columns_or_column, piece, n) in fitted.items():
            if kind == "joint":
                scores[name] = raw(piece, X_all[:, columns_or_column], n)
            elif kind == "odds":
                scores[name] = base_score + piece * (X_all[:, columns_or_column] > 0)
            else:
                scores[name] = base_score + raw(piece, X_all[:, columns_or_column], n)
        return scores

    return score, rounds, shifts

def score_snapshot(snapshot: Snapshot, scorers: dict, names: list, columns: list, on_columns: dict, temp: Path) -> tuple:
    """스냅샷의 모든 계정에 모든 seed 의 모든 모델로 점수를 매긴다. 점수는 temp 의 파일에 둔다 (메모리에 다 올리지 않는다).

    반환 : (accounts, scores: {모델 이름: seed x 계정 의 float32 배열}, on: {family: 그 계정에 새 feature 가 켜져 있는가})
    """
    assert snapshot.columns == columns, "평가 스냅샷의 열이 학습 표본의 열과 다르다"
    seeds = sorted(scorers)
    scores = {name: np.lib.format.open_memmap(temp / f"{name}.npy", mode="w+", dtype=np.float32, shape=(len(seeds), snapshot.n_rows)) for name in names}
    accounts = np.empty(snapshot.n_rows, dtype=np.int64)
    on = {family: np.zeros(snapshot.n_rows, dtype=bool) for family in on_columns}
    start = 0
    for group in range(snapshot.n_groups):
        group_accounts, X = snapshot.read_group(group)
        stop = start + len(group_accounts)
        accounts[start:stop] = group_accounts
        for family, name in on_columns.items():
            on[family][start:stop] = X[:, columns.index(name)] > 0
        for i, seed in enumerate(seeds):
            for name, values in scorers[seed](X).items():
                scores[name][i, start:stop] = values
        start = stop
        print(f"[e18] scored {stop:,} / {snapshot.n_rows:,}", flush=True)
    return accounts, scores, on

def measure(scores: dict, label: np.ndarray, block: np.ndarray, on: dict, multiples: list) -> dict:
    """모델마다 지표. seed 평균 점수의 지표, seed 마다의 average precision, 새 feature 가 켜진 계정만 놓고 본 지표."""
    result = {}
    for name, by_seed in scores.items():
        mean = np.asarray(by_seed).mean(axis=0)
        entry = evaluate(mean, label, block, multiples)
        entry["average_precision_by_seed"] = [evaluate(np.asarray(row), label, block, [])["average_precision"] for row in by_seed]
        entry["where_on"] = {family: evaluate(mean[mask], label[mask], block[mask], multiples) for family, mask in on.items()}
        result[name] = entry
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e18: blacklist prediction, baseline against baseline + RDH-recv-hop ---")
    parser.add_argument("--phase", choices=["validation", "final"], help="validation: choose rounds and methods; final: evaluate once")
    parser.add_argument("--train-samples", type=Path, nargs="+", help="e17 parquets of the training snapshots")
    parser.add_argument("--valid-sample", type=Path, help="validation only: e17 parquet of the evaluated snapshot (early stopping)")
    parser.add_argument("--validation-summary", type=Path, help="final only: summary json of the validation phase")
    parser.add_argument("--eval-features", type=Path, help="stage 4 folder of the evaluated snapshot")
    parser.add_argument("--eval-end-window", type=int, help="last window of the evaluated snapshot")
    parser.add_argument("--blacklist", type=Path, help="p16 parquet (account, block)")
    parser.add_argument("--feature-config", type=Path, help="stage 4 p1 frozen config")
    parser.add_argument("-c", "--config", type=Path, help="e18 frozen config")
    parser.add_argument("--temp", type=Path, default=Path("data/temp"), help="folder for the score files (removed at the end)")
    parser.add_argument("-o", "--output", type=Path, help="output json")
    args = parser.parse_args()

    feature_conf, conf = read_json(args.feature_config), read_json(args.config)
    window_size, snapshot_length = feature_conf["window_block_size"], feature_conf["snapshot_windows"]

    if args.phase == "validation":
        methods, fixed_rounds = {family: METHODS for family in FAMILIES}, {}
        baseline_settings, grid_record = choose_baseline(args.train_samples, args.valid_sample, conf, snapshot_length)
    else:
        chosen = read_json(args.validation_summary)
        baseline_settings, grid_record = chosen["baseline_settings"], None
        methods = {family: [chosen["chosen"][family]] for family in FAMILIES}
        fixed_rounds = chosen["rounds"]

    conf["model"] = dict(conf["model"], **baseline_settings)
    print(f"[e18] baseline settings {baseline_settings}", flush=True)

    scorers, rounds, shifts, columns = {}, {}, {}, None
    for seed in conf["seeds"]:
        train = load_sample(args.train_samples, seed)
        valid = load_sample([args.valid_sample], seed) if args.phase == "validation" else None
        columns = train[3]
        assert valid is None or valid[3] == columns
        groups = column_groups(columns, snapshot_length)
        seed_rounds = {name: by_seed[str(seed)] for name, by_seed in fixed_rounds.items()}
        scorers[seed], rounds[seed], shifts[seed] = train_seed(seed, train, valid, groups, conf, methods, seed_rounds)
        print(f"[e18] seed {seed}: {len(train[1]):,} training rows, {int(train[1].sum()):,} positive; rounds {rounds[seed]}", flush=True)

    names = ["baseline"] + [f"{family}_{method}" for family in FAMILIES for method in methods[family]]
    temp = args.temp / f"e18_pid_{os.getpid()}"
    temp.mkdir(parents=True, exist_ok=True)
    snapshot = Snapshot(args.eval_features, feature_conf["lengths"])
    on_columns = {family: groups[f"{family}_on"] for family in FAMILIES}
    accounts, scores, on = score_snapshot(snapshot, scorers, names, columns, on_columns, temp)
    end_block = (args.eval_end_window + 1) * window_size
    label, block = labels(accounts, read_blacklist(args.blacklist), end_block, feature_conf["label_windows"] * window_size)

    summary = {
        "phase": args.phase, "eval_end_window": args.eval_end_window, "n_features": len(columns),
        "n_baseline_features": len(groups["baseline"]), "seeds": conf["seeds"], "baseline_settings": baseline_settings,
        "n_on": {family: int(mask.sum()) for family, mask in on.items()},
        "n_positive_on": {family: int((mask & label).sum()) for family, mask in on.items()},
        "rounds": {name: {str(seed): rounds[seed][name] for seed in conf["seeds"]} for name in names},
        "odds_shift": {family: {str(seed): shifts[seed][family] for seed in conf["seeds"] if family in shifts[seed]} for family in FAMILIES},
        "models": measure(scores, label, block, on, conf["top_k_multiples"]),
    }
    if args.phase == "validation":
        summary["baseline_grid"] = grid_record
        summary["chosen"] = {family: max(METHODS, key=lambda method: summary["models"][f"{family}_{method}"]["average_precision"]) for family in FAMILIES}
    else:
        summary["chosen"] = {family: methods[family][0] for family in FAMILIES}
        mean = {name: np.asarray(scores[name]).mean(axis=0) for name in names}
        rdh, placebo = f"rdh_{methods['rdh'][0]}", f"placebo_{methods['placebo'][0]}"
        compare = lambda a, b: bootstrap_difference(mean[a], mean[b], label, block, conf["bootstrap_resamples"], conf["bootstrap_seed"])
        summary["differences"] = {"rdh_minus_baseline": compare(rdh, "baseline"), "rdh_minus_placebo": compare(rdh, placebo),
                                  "placebo_minus_baseline": compare(placebo, "baseline")}

    del scores
    for file in temp.iterdir():
        file.unlink()
    temp.rmdir()
    create_dir(args.output.parent)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps({name: round(entry["average_precision"], 6) for name, entry in summary["models"].items()}, indent=2))
    print(f"[e18] chosen {summary['chosen']} -> {args.output}")
