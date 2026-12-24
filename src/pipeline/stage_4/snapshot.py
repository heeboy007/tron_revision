"""스냅샷(연속한 창 묶음)의 전송 그래프를 DuckDB 표로 올리는 공용 함수.

스냅샷은 끝 창 end_window 와 길이로 정해진다: 창 end_window - 길이 + 1 ... end_window.
표 이름과 열 이름은 코드가 정한 것만 쓰이고, 바깥에서 받은 문자열이 SQL 에 들어가지 않는다.
"""
import os
import atexit
import duckdb
from pathlib import Path

from src.util.json_as_config import read_json

LAYERS = {
    # layer : (stage 0 의 edge 캐시, payee cap 요약, sender cap 요약)
    "usdt": ("p14_usdt_edge_amounts.parquet", "e6_hub_cap_summary.json", "e13_usdt_funder_cap_summary.json"),
    "trx": ("p15_trx_edge_amounts.parquet", "e6_trx_hub_cap_summary.json", "e13_trx_funder_cap_summary.json"),
}

def snapshot_windows(end_window: int, length: int) -> list:
    """스냅샷에 드는 창 번호들 (오름차순)."""
    return list(range(end_window - length + 1, end_window + 1))

def open_work_db(temp_directory: Path, memory_limit: str = "8GB", threads: int = 4):
    """작업용 DuckDB 파일을 temp_directory 아래에 만들어 연다. 프로세스가 끝나면 지운다.

    스냅샷의 edge 표는 메모리에 다 올리기엔 크므로 파일에 둔다.
    """
    folder = Path(temp_directory) / f"st4_pid_{os.getpid()}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "work.duckdb"

    def cleanup():
        for p in list(folder.iterdir()):
            if p.is_file():
                p.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()

    atexit.register(cleanup)
    con = duckdb.connect(str(path))
    con.execute(f"SET memory_limit='{memory_limit}'")
    con.execute(f"SET threads={int(threads)}")
    con.execute(f"SET temp_directory='{folder}'")
    con.execute("SET preserve_insertion_order=false")      # 행 순서를 지키느라 메모리에 쌓아 두지 않게 한다 (순서는 ORDER BY 로만 정한다)
    return con

def cap_condition(column: str, cap) -> str:
    """'차수 <= cap' 조건. cap 이 없으면(그 창에서 가를 수 없었으면) 모두 통과."""
    return "TRUE" if cap is None else f"{column} <= {float(cap)}"

def load_window_edges(con, table: str, pipeline_root: Path, layer: str, windows: list):
    """창마다 (sender, payee) 표를 읽어 한 표에 쌓는다. 창마다 그 창의 cap 으로 표시를 붙인다.

    table 의 열 : src, dst, n, amount_sum, amount_max, first_bn, last_bn,
                  w (창), payee_ok (그 창에서 payee 의 in-degree 가 payee cap 이하), sender_ok (sender 의 out-degree 가 sender cap 이하)
    in-degree 와 out-degree 는 그 창의 서로 다른 상대 수다 (e6, e13 과 같은 정의).
    """
    edge_file, payee_cap_file, sender_cap_file = LAYERS[layer]
    con.execute(f"""
        CREATE TABLE {table} (
            src INTEGER, dst INTEGER, n BIGINT, amount_sum DOUBLE, amount_max DOUBLE,
            first_bn INTEGER, last_bn INTEGER, w INTEGER, payee_ok BOOLEAN, sender_ok BOOLEAN
        )
    """)
    for w in windows:
        edges = Path(pipeline_root) / "stage_0_dataset" / f"w{w}" / edge_file
        relations = Path(pipeline_root) / "stage_3_pair_relations" / f"w{w}"
        payee_cap = read_json(relations / payee_cap_file)["H"]
        sender_cap = read_json(relations / sender_cap_file)["H"]
        con.execute(f"""
            INSERT INTO {table}
            WITH e AS (SELECT * FROM read_parquet(?)),
                 in_degree AS (SELECT dst, count(*) AS d FROM e GROUP BY dst),
                 out_degree AS (SELECT src, count(*) AS d FROM e GROUP BY src)
            SELECT e.src, e.dst, e.n, e.amount_sum, e.amount_max, e.first_bn, e.last_bn, {int(w)},
                   {cap_condition("in_degree.d", payee_cap)}, {cap_condition("out_degree.d", sender_cap)}
            FROM e JOIN in_degree USING (dst) JOIN out_degree USING (src)
        """, [str(edges)])

def merge_edges(con, source: str, target: str, first_window: int):
    """source 에서 창 first_window 이후만 골라 (sender, payee) 별로 합친다.

    target 의 열 : src, dst, n, amount_sum, amount_max, n_windows (이 관계가 있던 창 수),
                   payee_ok, sender_ok (어느 한 창에서라도 cap 안이었는가),
                   n_hub_payee (payee 가 cap 을 넘던 창의 건수), n_hub_sender (sender 가 cap 을 넘던 창의 건수)
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        SELECT src, dst,
               sum(n) AS n, sum(amount_sum) AS amount_sum, max(amount_max) AS amount_max, count(*) AS n_windows,
               bool_or(payee_ok) AS payee_ok, bool_or(sender_ok) AS sender_ok,
               coalesce(sum(n) FILTER (WHERE NOT payee_ok), 0) AS n_hub_payee,
               coalesce(sum(n) FILTER (WHERE NOT sender_ok), 0) AS n_hub_sender
        FROM {source}
        WHERE w >= {int(first_window)}
        GROUP BY src, dst
    """)

def load_blacklisted(con, table: str, blacklist_path: Path, end_block: int):
    """스냅샷 끝(end_block) 전에 blacklist 에 오른 계정들. table 의 열 : account"""
    con.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT account FROM read_parquet(?) WHERE block < {int(end_block)}", [str(blacklist_path)])
