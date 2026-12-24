import argparse
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json
from src.experiment.stage_4.features import Snapshot, read_blacklist, labels

"""스냅샷 하나에서 학습에 쓸 행을 뽑아 둔다: 양성 전부와, seed 마다 균등하게 뽑은 음성.

행 : 스냅샷의 계정 (stage 4 p1 의 행) 가운데 뽑힌 것. 양성은 스냅샷이 끝난 뒤 라벨 기간 안에 blacklist 에 처음 오르는 계정.
열 : account, label, block (blacklist 에 오르는 블록, 음성은 -1), seed_<번호> (그 seed 의 표본에 드는가; 양성은 모든 seed 에 든다),
     그리고 feature 전부 (p1 의 part 들, p2, p3).
음성은 seed 마다 negatives_per_snapshot 개를 따로 뽑는다 (스냅샷과 seed 가 같으면 같은 표본이다).
"""

def sample_rows(label: np.ndarray, seeds: list, n_negatives: int, end_window: int) -> dict:
    """seed 마다 뽑힌 행 번호 (오름차순). 양성 전부 + 음성 n_negatives 개."""
    positive, negative = np.flatnonzero(label), np.flatnonzero(~label)
    rows = {}
    for seed in seeds:
        rng = np.random.default_rng([seed, end_window])
        chosen = rng.choice(negative, size=min(n_negatives, len(negative)), replace=False)
        rows[seed] = np.sort(np.concatenate([positive, chosen]))
    return rows

def write_sample(snapshot: Snapshot, label: np.ndarray, block: np.ndarray, rows: dict, output: Path) -> int:
    """뽑힌 행의 feature 를 row group 단위로 읽어 parquet 으로 쓴다. 반환 : 쓴 행 수"""
    wanted = np.zeros(snapshot.n_rows, dtype=bool)
    member = {seed: np.zeros(snapshot.n_rows, dtype=bool) for seed in rows}
    for seed, chosen in rows.items():
        member[seed][chosen] = True
        wanted[chosen] = True

    writer, start, n_written = None, 0, 0
    for group in range(snapshot.n_groups):
        accounts, features = snapshot.read_group(group)
        inside = np.flatnonzero(wanted[start:start + len(accounts)])
        index = start + inside
        columns = {"account": accounts[inside], "label": label[index], "block": block[index]}
        columns.update({f"seed_{seed}": member[seed][index] for seed in rows})
        columns.update({name: features[inside, j] for j, name in enumerate(snapshot.columns)})
        table = pa.table(columns)
        if writer is None:
            writer = pq.ParquetWriter(output, table.schema, compression="zstd")
        writer.write_table(table)
        n_written += len(inside)
        start += len(accounts)
    assert start == snapshot.n_rows
    writer.close()
    return n_written

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e17: training sample of one snapshot ---")
    parser.add_argument("-e", "--end-window", type=int, help="last window of the snapshot")
    parser.add_argument("--features", type=Path, help="stage 4 folder of the snapshot (p1_transfer_features/, p2_graph_features.parquet, p3_delegation_hop.parquet)")
    parser.add_argument("--blacklist", type=Path, help="p16 parquet (account, block)")
    parser.add_argument("--feature-config", type=Path, help="stage 4 p1 frozen config: window_block_size, label_windows, lengths")
    parser.add_argument("-c", "--config", type=Path, help="e18 frozen config: seeds, negatives_per_snapshot")
    parser.add_argument("-o", "--output", type=Path, help="output parquet")
    args = parser.parse_args()

    feature_conf, conf = read_json(args.feature_config), read_json(args.config)
    window_size = feature_conf["window_block_size"]
    end_block = (args.end_window + 1) * window_size

    snapshot = Snapshot(args.features, feature_conf["lengths"])
    label, block = labels(snapshot.accounts(), read_blacklist(args.blacklist), end_block, feature_conf["label_windows"] * window_size)
    rows = sample_rows(label, conf["seeds"], conf["negatives_per_snapshot"], args.end_window)

    create_dir(args.output.parent)
    unfinished = args.output.with_name(args.output.name + ".tmp")
    n_written = write_sample(snapshot, label, block, rows, unfinished)
    unfinished.replace(args.output)
    print(f"[e17] window {args.end_window}: {snapshot.n_rows:,} accounts, {int(label.sum()):,} positives in {len(np.unique(block[label])):,} batches; "
          f"{n_written:,} rows, {len(snapshot.columns)} features -> {args.output}")
