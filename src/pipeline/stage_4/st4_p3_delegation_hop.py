import argparse
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_4.snapshot import snapshot_windows, open_work_db, load_window_edges

def recipients_table(con, target: str, kind: str, pairs_path: Path, delegations_path: Path):
    """한 창에서 hop 의 출발점이 되는 recipient 와, 그 창에서의 첫 위임 블록.

    kind = 'rdh'     : RDH pair (stage 2 p1 의 kept) 의 recipient. 첫 위임은 그 pair 의 provider 가 한 것만 본다.
                       그 창에 그 pair 의 위임이 없으면 0 (창 전체가 '위임 이후').
    kind = 'placebo' : 그 창에 위임을 받은 모든 recipient. 첫 위임은 누가 했든 가장 이른 것.
    target 의 열 : r, bn
    """
    if kind == "rdh":
        con.execute(f"""
            CREATE OR REPLACE TABLE {target} AS
            WITH first_delegation AS (SELECT src, dst, min(bn) AS bn FROM read_parquet(?) GROUP BY src, dst)
            SELECT p.dst AS r, min(coalesce(d.bn, 0)) AS bn
            FROM read_parquet(?) p LEFT JOIN first_delegation d USING (src, dst)
            WHERE p.kept
            GROUP BY p.dst
        """, [str(delegations_path), str(pairs_path)])
    elif kind == "placebo":
        con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT dst AS r, min(bn) AS bn FROM read_parquet(?) GROUP BY dst", [str(delegations_path)])
    else:
        raise ValueError(kind)

def collect_hops(con, window_edges: str, pipeline_root: Path, windows: list):
    """창마다 recipient 가 첫 위임 이후 USDT 를 보낸 payee (cap 안) 를 모은다.

    표 hops 의 열 : kind ('rdh' | 'placebo'), account (payee), w (창), r (recipient), n (그 창에서 r 이 account 에게 보낸 건수)
    조건 : 그 창에서 r 이 account 에게 보낸 마지막 전송이 r 의 첫 위임 블록 이후이고, account 가 그 창의 payee cap 안.
    n 은 그 창의 건수 전체다 (p14 는 창 안의 전송을 합쳐 두므로 첫 위임 전의 것을 따로 빼지 못한다).
    """
    con.execute("CREATE OR REPLACE TABLE hops (kind VARCHAR, account INTEGER, w INTEGER, r INTEGER, n BIGINT)")
    for w in windows:
        delegations = Path(pipeline_root) / "stage_0_dataset" / f"w{w}" / "p1_dur_cache.parquet"
        pairs = Path(pipeline_root) / "stage_2_heuristic_component" / f"w{w}" / "p1_rdh_pairs.parquet"
        for kind in ("rdh", "placebo"):
            recipients_table(con, "recipients", kind, pairs, delegations)
            con.execute(f"""
                INSERT INTO hops
                SELECT '{kind}', e.dst, e.w, e.src, e.n
                FROM {window_edges} e JOIN recipients ON recipients.r = e.src
                WHERE e.w = {int(w)} AND e.payee_ok AND e.last_bn >= recipients.bn
            """)

def hop_features(con, end_window: int, lengths: list):
    """hops 를 계정별, 길이별로 합쳐 표 'features' 를 만든다. hop 이 하나도 없는 계정은 표에 없다.

    열 : account, 그리고 kind (rdh, pl = placebo) 와 길이마다
        <kind><길이>_recipients (그런 recipient 수), <kind><길이>_edges (recipient-창 수), <kind><길이>_n (건수)
    """
    columns = []
    for length in lengths:
        first = end_window - length + 1
        for kind, name in (("rdh", "rdh"), ("placebo", "pl")):
            inside = f"kind = '{kind}' AND w >= {int(first)}"
            columns += [
                f"count(DISTINCT r) FILTER (WHERE {inside}) AS {name}{length}_recipients",
                f"count(*) FILTER (WHERE {inside}) AS {name}{length}_edges",
                f"coalesce(sum(n) FILTER (WHERE {inside}), 0) AS {name}{length}_n",
            ]
    con.execute(f"CREATE OR REPLACE TABLE features AS SELECT account, {', '.join(columns)} FROM hops GROUP BY account ORDER BY account")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- stage 4 p3: RDH-recv-hop and its placebo for one snapshot ---")
    parser.add_argument("-e", "--end-window", type=int, help="last window of the snapshot")
    parser.add_argument("-c", "--config", type=Path, help="frozen config: snapshot_windows, lengths")
    parser.add_argument("--pipeline-root", type=Path, default=Path("data/pipeline"), help="folder holding stage_0_dataset, stage_2_heuristic_component, stage_3_pair_relations")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: one row per account with a hop")
    args = parser.parse_args()

    conf = read_json(args.config)
    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    create_dir(args.output.parent)

    con = open_work_db(Path(alterable_conf["st0_duckdb_tmp"]))
    windows = snapshot_windows(args.end_window, conf["snapshot_windows"])
    load_window_edges(con, "win_usdt", args.pipeline_root, "usdt", windows)
    collect_hops(con, "win_usdt", args.pipeline_root, windows)
    hop_features(con, args.end_window, conf["lengths"])
    n_rows, n_rdh = con.execute(f"SELECT count(*), count(*) FILTER (WHERE rdh{conf['snapshot_windows']}_recipients > 0) FROM features").fetchone()
    con.execute(f"COPY features TO '{str(args.output).replace(chr(39), chr(39) * 2)}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    print(f"[stage_4] window {args.end_window}: {n_rows:,} accounts with a hop, {n_rdh:,} with RDH-recv-hop -> {args.output}")
