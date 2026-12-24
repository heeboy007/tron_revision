"""stage 4 의 feature 캐시 (p1 의 part 들, p2, p3) 를 스냅샷 단위로 읽는 공용 코드와, blacklist 라벨."""
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pathlib import Path

GRAPH_COLUMNS = ["pagerank", "ppr_blacklist", "coreness"]

def lookup(sorted_accounts: np.ndarray, values: np.ndarray, accounts: np.ndarray, fill: float) -> np.ndarray:
    """accounts 마다 sorted_accounts 에서 같은 계정의 values 행을 찾는다. 없으면 fill 로 채운다."""
    out = np.full((len(accounts), values.shape[1]), fill, dtype=np.float32)
    position = np.searchsorted(sorted_accounts, accounts)
    position[position == len(sorted_accounts)] = 0
    found = sorted_accounts[position] == accounts
    out[found] = values[position[found]]
    return out

class Snapshot:
    """스냅샷 하나의 feature. 행은 p1 의 계정들 (모든 part 가 같은 순서), 열은 p1 의 part 들 + p2 + p3.

    p2 (그래프 위치) 는 그래프에 없는 계정이면 NaN, p3 (RDH-recv-hop 과 placebo) 는 hop 이 없는 계정이면 0 이다.
    columns : 열 이름 (read_group 의 X 의 열 순서)
    """
    def __init__(self, folder: Path, lengths: list):
        names = [f"{letter}{length}" for length in lengths for letter in ("t", "u")] + ["creation"]
        self.parts = [pq.ParquetFile(folder / "p1_transfer_features" / f"{name}.parquet") for name in names]
        first = self.parts[0]
        self.n_rows, self.n_groups = first.metadata.num_rows, first.num_row_groups
        for part in self.parts:
            assert part.metadata.num_rows == self.n_rows and part.num_row_groups == self.n_groups, "part 들의 행 수나 row group 수가 다르다"
        self.part_columns = [[name for name in part.schema_arrow.names if name != "account"] for part in self.parts]

        graph = pd.read_parquet(folder / "p2_graph_features.parquet", engine="pyarrow").sort_values("account")
        self.graph_accounts = graph["account"].to_numpy()
        self.graph_values = graph[GRAPH_COLUMNS].to_numpy(dtype=np.float32)
        hop = pd.read_parquet(folder / "p3_delegation_hop.parquet", engine="pyarrow").sort_values("account")
        self.hop_columns = [name for name in hop.columns if name != "account"]
        self.hop_accounts = hop["account"].to_numpy()
        self.hop_values = hop[self.hop_columns].to_numpy(dtype=np.float32)
        self.columns = [name for columns in self.part_columns for name in columns] + GRAPH_COLUMNS + self.hop_columns

    def accounts(self) -> np.ndarray:
        """모든 행의 계정 (part 의 순서 그대로)."""
        return self.parts[0].read(columns=["account"]).column("account").to_numpy()

    def read_group(self, group: int) -> tuple:
        """row group 하나. 반환 : (계정들, X: 행 x columns 의 float32 행렬)"""
        accounts, blocks = None, []
        for part, columns in zip(self.parts, self.part_columns):
            table = part.read_row_group(group)
            part_accounts = table.column("account").to_numpy()
            if accounts is None:
                accounts = part_accounts
            assert np.array_equal(accounts, part_accounts), "part 들의 계정 순서가 다르다"
            blocks.append(np.column_stack([table.column(name).to_numpy(zero_copy_only=False) for name in columns]).astype(np.float32))
        blocks.append(lookup(self.graph_accounts, self.graph_values, accounts, fill=np.nan))
        blocks.append(lookup(self.hop_accounts, self.hop_values, accounts, fill=0.0))
        return accounts, np.hstack(blocks)

def read_blacklist(path: Path) -> tuple:
    """p16 -> (계정들 (오름차순), 그 계정이 blacklist 에 처음 오른 블록)"""
    table = pd.read_parquet(path, engine="pyarrow").sort_values("account")
    return table["account"].to_numpy(), table["block"].to_numpy(dtype=np.int64)

def labels(accounts: np.ndarray, blacklist: tuple, end_block: int, label_blocks: int) -> tuple:
    """계정마다 라벨: 스냅샷 끝 (end_block) 부터 label_blocks 안에 blacklist 에 처음 오르는가.

    반환 : (label: bool, block: 오르는 블록, 라벨이 False 이면 -1). block 이 같은 계정들이 한 blacklist batch 다.
    """
    listed_accounts, listed_blocks = blacklist
    position = np.searchsorted(listed_accounts, accounts)
    position[position == len(listed_accounts)] = 0
    found = listed_accounts[position] == accounts
    block = np.where(found, listed_blocks[position], -1)
    label = found & (block >= end_block) & (block < end_block + label_blocks)
    return label, np.where(label, block, -1)

def column_groups(columns: list, snapshot_length: int) -> dict:
    """열 이름을 역할로 나눈다. 반환 : {'baseline': [...], 'rdh': [...], 'placebo': [...]} 와, 켜짐을 정하는 열 이름 {'rdh_on', 'placebo_on'}"""
    rdh = [name for name in columns if name.startswith("rdh")]
    placebo = [name for name in columns if name.startswith("pl")]
    baseline = [name for name in columns if name not in rdh and name not in placebo]
    return {"baseline": baseline, "rdh": rdh, "placebo": placebo,
            "rdh_on": f"rdh{snapshot_length}_recipients", "placebo_on": f"pl{snapshot_length}_recipients"}
