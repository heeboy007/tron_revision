import argparse
import numpy as np
import pandas as pd
import igraph
from pathlib import Path
from scipy.sparse import csr_matrix

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_4.snapshot import snapshot_windows, open_work_db, load_window_edges, merge_edges, load_blacklisted

def node_index(src: np.ndarray, dst: np.ndarray):
    """계정 id 를 0 ... N-1 의 번호로 바꾼다. 반환 : accounts (번호 -> 계정 id, 오름차순), src 의 번호, dst 의 번호"""
    accounts = np.unique(np.concatenate([src, dst]))
    return accounts, np.searchsorted(accounts, src), np.searchsorted(accounts, dst)

def pagerank(src_i: np.ndarray, dst_i: np.ndarray, n_nodes: int, damping: float, iterations: int) -> np.ndarray:
    """방향 그래프 (sender -> payee, 관계 하나가 edge 하나) 의 PageRank. 정해진 횟수만큼 반복한다.

    payee 가 없는 노드의 값은 모든 노드에 고르게 나눈다. 반환값의 합은 1 이다.
    """
    transfer = csr_matrix((np.ones(len(src_i), dtype=np.float64), (dst_i, src_i)), shape=(n_nodes, n_nodes))
    out_degree = np.bincount(src_i, minlength=n_nodes).astype(np.float64)
    has_payee = out_degree > 0
    rank = np.full(n_nodes, 1.0 / n_nodes)
    for _ in range(iterations):
        per_edge = np.where(has_payee, rank / np.maximum(out_degree, 1.0), 0.0)
        dangling = rank[~has_payee].sum()
        rank = damping * (transfer @ per_edge + dangling / n_nodes) + (1.0 - damping) / n_nodes
    return rank

def undirected_simple(src_i: np.ndarray, dst_i: np.ndarray, n_nodes: int) -> csr_matrix:
    """방향과 중복을 없앤 인접 행렬 (대칭, 값은 1)."""
    ones = np.ones(len(src_i), dtype=np.float64)
    adjacency = csr_matrix((ones, (src_i, dst_i)), shape=(n_nodes, n_nodes))
    adjacency = adjacency + adjacency.T
    adjacency.data[:] = 1.0
    return adjacency

def personalized_pagerank(adjacency: csr_matrix, seeds: np.ndarray, restart: float, iterations: int) -> np.ndarray:
    """seeds 에서 출발하는 personalized PageRank (무방향 그래프). 정해진 횟수만큼 반복한다.

    매 단계 restart 의 확률로 seeds 중 하나로 돌아가고, 아니면 이웃 하나로 고르게 옮겨 간다.
    이웃이 없는 노드에 있던 값은 seeds 로 돌아간다. seeds 가 없으면 모두 0 이다.
    """
    n_nodes = adjacency.shape[0]
    if len(seeds) == 0:
        return np.zeros(n_nodes)
    start = np.zeros(n_nodes)
    start[seeds] = 1.0 / len(seeds)
    degree = np.asarray(adjacency.sum(axis=1)).ravel()
    has_neighbor = degree > 0
    score = start.copy()
    for _ in range(iterations):
        per_edge = np.where(has_neighbor, score / np.maximum(degree, 1.0), 0.0)
        stuck = score[~has_neighbor].sum()
        score = (1.0 - restart) * (adjacency @ per_edge) + (restart + (1.0 - restart) * stuck) * start
    return score

def coreness(adjacency: csr_matrix) -> np.ndarray:
    """무방향 단순 그래프의 coreness (k-core 번호)."""
    upper = adjacency.tocoo()
    keep = upper.row < upper.col
    edges = np.column_stack([upper.row[keep], upper.col[keep]])
    graph = igraph.Graph(n=adjacency.shape[0], edges=edges, directed=False)
    return np.asarray(graph.coreness(), dtype=np.int32)

def graph_features(src: np.ndarray, dst: np.ndarray, inside_cap: np.ndarray, blacklisted: np.ndarray,
                   damping: float, pagerank_iterations: int, restart: float, ppr_iterations: int) -> pd.DataFrame:
    """스냅샷의 USDT 그래프에서 계정별 위치 feature.

    src, dst    : (sender, payee) 관계 (중복 없음)
    inside_cap  : 그 관계의 payee 와 sender 가 모두 cap 안이었는가. personalized PageRank 와 coreness 는 이런 관계만 쓴다.
    blacklisted : 스냅샷 끝 전에 blacklist 에 오른 계정 id (seed)
    반환 : account, pagerank (전체 관계, 방향 있음), ppr_blacklist (cap 안의 관계, 방향 없음), coreness (cap 안의 관계, 방향 없음)
    """
    accounts, src_i, dst_i = node_index(src, dst)
    n_nodes = len(accounts)
    rank = pagerank(src_i, dst_i, n_nodes, damping, pagerank_iterations)

    adjacency = undirected_simple(src_i[inside_cap], dst_i[inside_cap], n_nodes)
    seeds = np.flatnonzero(np.isin(accounts, blacklisted))
    return pd.DataFrame({
        "account": accounts,
        "pagerank": rank,
        "ppr_blacklist": personalized_pagerank(adjacency, seeds, restart, ppr_iterations),
        "coreness": coreness(adjacency),
    })

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- stage 4 p2: graph position features of one snapshot (USDT, whole snapshot) ---")
    parser.add_argument("-e", "--end-window", type=int, help="last window of the snapshot")
    parser.add_argument("-c", "--config", type=Path, help="frozen config: snapshot_windows, pagerank_*, ppr_*")
    parser.add_argument("--pipeline-root", type=Path, default=Path("data/pipeline"), help="folder holding stage_0_dataset, stage_3_pair_relations")
    parser.add_argument("--blacklist", type=Path, help="p16 parquet (account, block)")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: one row per account in the graph")
    args = parser.parse_args()

    conf = read_json(args.config)
    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    create_dir(args.output.parent)

    end_block = (args.end_window + 1) * conf["window_block_size"]
    windows = snapshot_windows(args.end_window, conf["snapshot_windows"])
    con = open_work_db(Path(alterable_conf["st0_duckdb_tmp"]))
    load_blacklisted(con, "blacklisted", args.blacklist, end_block)
    load_window_edges(con, "win_usdt", args.pipeline_root, "usdt", windows)
    merge_edges(con, "win_usdt", "edges", windows[0])

    cols = con.execute("SELECT src, dst, (payee_ok AND sender_ok) AS inside_cap FROM edges").fetchnumpy()
    blacklisted = np.sort(con.execute("SELECT account FROM blacklisted").fetchnumpy()["account"])
    con.close()
    print(f"[stage_4] window {args.end_window}: {len(cols['src']):,} relations, {int(cols['inside_cap'].sum()):,} inside the caps", flush=True)

    table = graph_features(np.asarray(cols["src"]), np.asarray(cols["dst"]), np.asarray(cols["inside_cap"], dtype=bool), blacklisted,
                           damping=conf["pagerank_damping"], pagerank_iterations=conf["pagerank_iterations"],
                           restart=conf["ppr_restart"], ppr_iterations=conf["ppr_iterations"])
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    print(f"[stage_4] window {args.end_window}: {len(table):,} accounts -> {args.output}")
