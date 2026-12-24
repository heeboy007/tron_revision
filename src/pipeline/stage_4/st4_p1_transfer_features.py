import argparse
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_4.snapshot import snapshot_windows, open_work_db, load_window_edges, merge_edges, load_blacklisted

def activity_table(con, edges: str, target: str):
    """계정별 활동량과 금액. edges : merge_edges 의 표.

    target 의 열 : account,
        out_deg, out_n, out_amt, out_max, out_hub_n  (보낸 쪽: payee 수, 건수, 금액 합, 가장 큰 한 건, cap 을 넘는 payee 로 보낸 건수)
        in_deg, in_n, in_amt, in_max, in_hub_n       (받은 쪽: sender 수, ..., cap 을 넘는 sender 에게서 받은 건수)
    한쪽 활동만 있는 계정은 다른 쪽이 0 이다.
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        WITH sent AS (
            SELECT src AS account, count(*) AS out_deg, sum(n) AS out_n, sum(amount_sum) AS out_amt,
                   max(amount_max) AS out_max, sum(n_hub_payee) AS out_hub_n
            FROM {edges} GROUP BY src
        ), received AS (
            SELECT dst AS account, count(*) AS in_deg, sum(n) AS in_n, sum(amount_sum) AS in_amt,
                   max(amount_max) AS in_max, sum(n_hub_sender) AS in_hub_n
            FROM {edges} GROUP BY dst
        )
        SELECT account,
               coalesce(out_deg, 0) AS out_deg, coalesce(out_n, 0) AS out_n, coalesce(out_amt, 0) AS out_amt,
               coalesce(out_max, 0) AS out_max, coalesce(out_hub_n, 0) AS out_hub_n,
               coalesce(in_deg, 0) AS in_deg, coalesce(in_n, 0) AS in_n, coalesce(in_amt, 0) AS in_amt,
               coalesce(in_max, 0) AS in_max, coalesce(in_hub_n, 0) AS in_hub_n
        FROM sent FULL OUTER JOIN received USING (account)
    """)

def neighbor_table(con, edges: str, activity: str, target: str):
    """계정별 이웃 요약. activity : 같은 edges 로 만든 activity_table.

    target 의 열 : account,
        recip_deg         (서로 주고받은 상대 수)
        snd_outdeg_mean   (sender 들의 log(1 + out-degree) 평균), snd_outdeg_max (sender 들의 out-degree 최댓값)
        pay_indeg_mean    (payee 들의 log(1 + in-degree) 평균),  pay_indeg_max  (payee 들의 in-degree 최댓값)
    해당 이웃이 없으면 NULL 이다 (recip_deg 는 0).
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        WITH reciprocal AS (
            SELECT a.src AS account, count(*) AS recip_deg
            FROM {edges} a JOIN {edges} b ON a.src = b.dst AND a.dst = b.src
            GROUP BY a.src
        ), senders AS (
            SELECT e.dst AS account, avg(ln(1 + s.out_deg)) AS snd_outdeg_mean, max(s.out_deg) AS snd_outdeg_max
            FROM {edges} e JOIN {activity} s ON s.account = e.src
            GROUP BY e.dst
        ), payees AS (
            SELECT e.src AS account, avg(ln(1 + p.in_deg)) AS pay_indeg_mean, max(p.in_deg) AS pay_indeg_max
            FROM {edges} e JOIN {activity} p ON p.account = e.dst
            GROUP BY e.src
        )
        SELECT a.account, coalesce(r.recip_deg, 0) AS recip_deg,
               s.snd_outdeg_mean, s.snd_outdeg_max, p.pay_indeg_mean, p.pay_indeg_max
        FROM {activity} a
        LEFT JOIN reciprocal r USING (account) LEFT JOIN senders s USING (account) LEFT JOIN payees p USING (account)
    """)

def active_windows_table(con, window_edges: str, target: str, first_window: int):
    """계정별로 활동(보냄 또는 받음)이 있던 창 수. target 의 열 : account, active_windows"""
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        SELECT account, count(DISTINCT w) AS active_windows
        FROM (
            SELECT src AS account, w FROM {window_edges} WHERE w >= {int(first_window)}
            UNION ALL
            SELECT dst AS account, w FROM {window_edges} WHERE w >= {int(first_window)}
        )
        GROUP BY account
    """)

def blacklist_neighbor_table(con, edges: str, blacklisted: str, target: str):
    """계정별로, 이미 blacklist 에 오른 계정과의 관계. blacklisted : load_blacklisted 의 표.

    target 의 열 : account,
        bl_senders       (blacklist 계정인 sender 수)
        bl_payees        (blacklist 계정인 payee 수)
        ra_bl_by_sender  sender s 를 함께 둔 blacklist 계정에 대한 노출:
                         계정의 sender s (cap 안) 마다 [s 의 payee 중 blacklist 계정 수 / s 의 payee 수] 를 더한 값
        ra_bl_by_payee   payee p 를 함께 둔 blacklist 계정에 대한 노출:
                         계정의 payee p (cap 안) 마다 [p 의 sender 중 blacklist 계정 수 / p 의 sender 수] 를 더한 값
    관계가 없는 계정은 표에 없다.
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        WITH direct_senders AS (
            SELECT e.dst AS account, count(*) AS bl_senders
            FROM {edges} e JOIN {blacklisted} b ON b.account = e.src GROUP BY e.dst
        ), direct_payees AS (
            SELECT e.src AS account, count(*) AS bl_payees
            FROM {edges} e JOIN {blacklisted} b ON b.account = e.dst GROUP BY e.src
        ), sender_share AS (       -- sender s : 그 payee 중 blacklist 계정의 비율
            SELECT e.src AS s, count(b.account) * 1.0 / count(*) AS share
            FROM {edges} e LEFT JOIN {blacklisted} b ON b.account = e.dst
            WHERE e.sender_ok GROUP BY e.src HAVING count(b.account) > 0
        ), by_sender AS (
            SELECT e.dst AS account, sum(ss.share) AS ra_bl_by_sender
            FROM {edges} e JOIN sender_share ss ON ss.s = e.src
            WHERE e.sender_ok GROUP BY e.dst
        ), payee_share AS (        -- payee p : 그 sender 중 blacklist 계정의 비율
            SELECT e.dst AS p, count(b.account) * 1.0 / count(*) AS share
            FROM {edges} e LEFT JOIN {blacklisted} b ON b.account = e.src
            WHERE e.payee_ok GROUP BY e.dst HAVING count(b.account) > 0
        ), by_payee AS (
            SELECT e.src AS account, sum(ps.share) AS ra_bl_by_payee
            FROM {edges} e JOIN payee_share ps ON ps.p = e.dst
            WHERE e.payee_ok GROUP BY e.src
        ), accounts AS (
            SELECT account FROM direct_senders UNION SELECT account FROM direct_payees
            UNION SELECT account FROM by_sender UNION SELECT account FROM by_payee
        )
        SELECT a.account,
               coalesce(ds.bl_senders, 0) AS bl_senders, coalesce(dp.bl_payees, 0) AS bl_payees,
               coalesce(bs.ra_bl_by_sender, 0) AS ra_bl_by_sender, coalesce(bp.ra_bl_by_payee, 0) AS ra_bl_by_payee
        FROM accounts a
        LEFT JOIN direct_senders ds USING (account) LEFT JOIN direct_payees dp USING (account)
        LEFT JOIN by_sender bs USING (account) LEFT JOIN by_payee bp USING (account)
    """)

def one_funder_table(con, usdt_edges: str, trx_activity: str, target: str):
    """계정의 USDT sender 가운데 TRX 를 한 계정에게서만 받은 sender. trx_activity : TRX edges 의 activity_table.

    target 의 열 : account, snd_one_funder (그런 sender 수), snd_one_funder_share (sender 중 비율)
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        SELECT e.dst AS account,
               count(*) FILTER (WHERE t.in_deg = 1) AS snd_one_funder,
               count(*) FILTER (WHERE t.in_deg = 1) * 1.0 / count(*) AS snd_one_funder_share
        FROM {usdt_edges} e LEFT JOIN {trx_activity} t ON t.account = e.src
        GROUP BY e.dst
    """)

def creation_table(con, creations_path: Path, blacklisted: str, target: str, end_block: int):
    """계정 생성 기록에서 온 값. 스냅샷 끝(end_block) 전의 생성만 쓴다. 생성 기록이 없는 계정은 표에 없다.

    target 의 열 : account,
        age_blocks          (end_block - 생성 블록)
        creator_n           (같은 생성자가 만든 계정 수, 자신 포함)
        creator_bl          (같은 생성자가 만든 계정 중 blacklist 계정 수)
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE {target} AS
        WITH created AS (
            SELECT creator, account, bn FROM read_parquet(?) WHERE bn < {int(end_block)}
        ), per_creator AS (
            SELECT c.creator, count(*) AS creator_n, count(b.account) AS creator_bl
            FROM created c LEFT JOIN {blacklisted} b ON b.account = c.account
            GROUP BY c.creator
        )
        SELECT c.account, {int(end_block)} - c.bn AS age_blocks, p.creator_n, p.creator_bl
        FROM created c JOIN per_creator p USING (creator)
    """, [str(creations_path)])

ACTIVITY = ["out_deg", "out_n", "out_amt", "out_max", "out_hub_n", "in_deg", "in_n", "in_amt", "in_max", "in_hub_n"]
AMOUNTS = {"out_amt", "out_max", "in_amt", "in_max"}
NEIGHBOR = ["recip_deg", "snd_outdeg_mean", "snd_outdeg_max", "pay_indeg_mean", "pay_indeg_max"]
BLACKLIST = ["bl_senders", "bl_payees", "ra_bl_by_sender", "ra_bl_by_payee"]
ROW_GROUP_SIZE = 1_048_576      # 모든 part 가 같은 행 순서, 같은 row group 경계를 갖게 한다

def feature_columns(letter: str, length: int) -> dict:
    """한 layer, 한 길이의 part 에 들어갈 열. 반환 : {열 이름: SQL 식}. 열 이름은 '<u|t><길이>_<이름>'.

    식은 combine_pieces 가 만든 표의 열을 가리킨다: a_* (activity), nb_* (neighbor), aw_* (active windows), bl_* (blacklist 이웃).
    금액은 log(1 + 값) 으로 넣는다. 비율은 분모가 0 이면 NULL 이다.
    """
    p = f"{letter}{length}"
    columns = {}
    for name in ACTIVITY:
        value = f"coalesce(a_{name}, 0)"
        columns[f"{p}_{name}"] = f"ln(1 + {value})" if name in AMOUNTS else value
    columns[f"{p}_active_windows"] = "coalesce(aw_active_windows, 0)"
    columns[f"{p}_in_share"] = "a_in_n * 1.0 / nullif(a_in_n + a_out_n, 0)"                # 받은 건수 / 전체 건수
    columns[f"{p}_in_per_sender"] = "a_in_n * 1.0 / nullif(a_in_deg, 0)"                   # sender 당 받은 건수
    columns[f"{p}_out_per_payee"] = "a_out_n * 1.0 / nullif(a_out_deg, 0)"                 # payee 당 보낸 건수
    columns[f"{p}_in_amt_mean"] = "ln(1 + a_in_amt / nullif(a_in_n, 0))"                   # 건당 평균 금액
    columns[f"{p}_out_amt_mean"] = "ln(1 + a_out_amt / nullif(a_out_n, 0))"
    columns[f"{p}_out_hub_share"] = "a_out_hub_n * 1.0 / nullif(a_out_n, 0)"               # cap 을 넘는 payee 로 보낸 비율
    columns[f"{p}_in_hub_share"] = "a_in_hub_n * 1.0 / nullif(a_in_n, 0)"                  # cap 을 넘는 sender 에게서 받은 비율
    columns[f"{p}_recip_share"] = "nb_recip_deg * 1.0 / nullif(a_in_deg + a_out_deg - nb_recip_deg, 0)"   # 양방향 상대 / 전체 상대
    for name in NEIGHBOR:
        columns[f"{p}_{name}"] = f"nb_{name}"
    for name in BLACKLIST:
        columns[f"{p}_{name}"] = f"coalesce(bl_{name}, 0)"
    return columns

def combine_pieces(con, target: str, pieces: list):
    """units 의 계정마다 pieces 의 열을 옆으로 붙인 표 target 을 만든다. 표를 하나씩 차례로 붙인다.

    pieces : [(표 이름, 접두어)]. 표는 account 가 유일해야 한다. 표의 열 x 는 target 에서 '<접두어>_x' 가 된다.
    한 번에 다 붙이면 메모리와 임시 파일이 크게 든다. 그래서 한 번에 표 하나만 붙이고, 붙이기 전에 units 의 계정만 남긴다.
    """
    con.execute(f"CREATE OR REPLACE TABLE {target} AS SELECT account FROM units")
    for table, prefix in pieces:
        names = [row[0] for row in con.execute(f"DESCRIBE {table}").fetchall() if row[0] != "account"]
        renamed = ", ".join(f"piece.{name} AS {prefix}_{name}" for name in names)
        con.execute(f"""
            CREATE OR REPLACE TABLE combine_next AS
            SELECT base.*, {renamed}
            FROM {target} base
            LEFT JOIN (SELECT * FROM {table} WHERE account IN (SELECT account FROM units)) piece ON piece.account = base.account
        """)
        con.execute(f"DROP TABLE {target}")
        con.execute(f"ALTER TABLE combine_next RENAME TO {target}")

def write_part(con, source: str, columns: dict, output: Path) -> int:
    """표 source (combine_pieces 의 결과) 에서 columns 를 계산해 parquet 하나로 쓴다. 행은 account 오름차순이다.

    columns : {열 이름: SQL 식}. 값은 모두 FLOAT 로 쓴다.
    다 쓴 뒤에 이름을 바꾸므로, 중간에 멈춰도 output 자리에 덜 쓴 파일이 남지 않는다. 반환 : 쓴 행 수
    """
    select = ", ".join(f"CAST({expression} AS FLOAT) AS {name}" for name, expression in columns.items())
    unfinished = output.with_name(output.name + ".tmp")
    target = str(unfinished).replace("'", "''")
    con.execute(f"""
        COPY (SELECT account, {select} FROM {source} ORDER BY account)
        TO '{target}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE {ROW_GROUP_SIZE})
    """)
    n_rows, = con.execute(f"SELECT count(*) FROM read_parquet('{target}')").fetchone()
    unfinished.replace(output)
    return n_rows

def drop_tables(con, names: list):
    for name in names:
        con.execute(f"DROP TABLE IF EXISTS {name}")

def build_features(con, pipeline_root: Path, blacklist_path: Path, creations_path: Path, output_dir: Path,
                   end_window: int, lengths: list, snapshot_length: int, window_size: int) -> dict:
    """스냅샷 하나의 계정별 전송 feature 를 part 파일들로 쓴다.

    행 (모든 part 공통, account 오름차순) :
        스냅샷 전체(snapshot_length 창)에서 USDT 활동이 있고, 스냅샷 끝까지 blacklist 에 오르지 않은 계정.
    part : <u|t><길이>.parquet (u = USDT, t = TRX; 길이마다 하나), creation.parquet (계정 생성 feature)
    part 를 하나씩 쓰고 그때그때 중간 표를 지운다. 이미 있는 part 는 다시 만들지 않는다 (멈춘 뒤 이어서 돌릴 수 있다).
    반환 : {새로 쓴 part 이름: 열 수}
    """
    assert snapshot_length in lengths and 1 in lengths, "lengths 에 1 과 스냅샷 전체 길이가 있어야 한다"
    end_block = (end_window + 1) * window_size
    windows = snapshot_windows(end_window, snapshot_length)

    load_blacklisted(con, "blacklisted", blacklist_path, end_block)
    load_window_edges(con, "win_usdt", pipeline_root, "usdt", windows)
    load_window_edges(con, "win_trx", pipeline_root, "trx", windows)
    con.execute("""
        CREATE OR REPLACE TABLE units AS
        SELECT account FROM (SELECT src AS account FROM win_usdt UNION SELECT dst AS account FROM win_usdt)
        WHERE account NOT IN (SELECT account FROM blacklisted)
    """)
    n_units, = con.execute("SELECT count(*) FROM units").fetchone()

    written = {}
    for length in sorted(lengths):          # 길이 1 을 먼저: 마지막 1 창의 비중에 act_u1, act_t1 이 쓰인다
        first = end_window - length + 1
        missing = [letter for letter in ("t", "u") if not (output_dir / f"{letter}{length}.parquet").exists()]
        if not missing and length != 1:
            print(f"[stage_4] window {end_window}: length {length} already written", flush=True)
            continue

        # TRX 의 activity 는 USDT part 에도 쓰인다 (TRX 를 한 계정에게서만 받은 sender)
        merge_edges(con, "win_trx", f"edges_t{length}", first)
        activity_table(con, f"edges_t{length}", f"act_t{length}")
        merge_edges(con, "win_usdt", f"edges_u{length}", first)
        activity_table(con, f"edges_u{length}", f"act_u{length}")

        for layer, letter in (("trx", "t"), ("usdt", "u")):
            if letter not in missing:
                continue
            p = f"{letter}{length}"
            neighbor_table(con, f"edges_{p}", f"act_{p}", "nb")
            active_windows_table(con, f"win_{layer}", "aw", first)
            blacklist_neighbor_table(con, f"edges_{p}", "blacklisted", "bl")
            pieces = [(f"act_{p}", "a"), ("nb", "nb"), ("aw", "aw"), ("bl", "bl")]
            columns = feature_columns(letter, length)
            if letter == "u":
                one_funder_table(con, f"edges_u{length}", f"act_t{length}", "fund")
                pieces.append(("fund", "fund"))
                columns[f"{p}_snd_one_funder"] = "coalesce(fund_snd_one_funder, 0)"
                columns[f"{p}_snd_one_funder_share"] = "fund_snd_one_funder_share"
            if length > 1:                  # 마지막 1 창의 건수 / 이 길이의 건수
                con.execute(f"CREATE OR REPLACE TABLE last_window AS SELECT account, in_n, out_n FROM act_{letter}1")
                pieces.append(("last_window", "last"))
                columns[f"{p}_last_window_share"] = "coalesce(last_in_n + last_out_n, 0) * 1.0 / nullif(a_in_n + a_out_n, 0)"
            combine_pieces(con, "combined", pieces)
            n_rows = write_part(con, "combined", columns, output_dir / f"{p}.parquet")
            assert n_rows == n_units, f"part {p}: {n_rows} 행, units 는 {n_units}"
            written[p] = len(columns)
            drop_tables(con, ["combined", "nb", "aw", "bl", "fund", "last_window"])
            print(f"[stage_4] window {end_window}: part {p} written", flush=True)

        drop_tables(con, [f"edges_t{length}", f"edges_u{length}"] + ([] if length == 1 else [f"act_t{length}", f"act_u{length}"]))

    drop_tables(con, ["win_usdt", "win_trx"])
    if not (output_dir / "creation.parquet").exists():
        creation_table(con, creations_path, "blacklisted", "creation", end_block)
        combine_pieces(con, "combined", [("creation", "c")])
        columns = {"age_blocks": "c_age_blocks", "creator_n": "c_creator_n", "creator_bl": "c_creator_bl"}
        n_rows = write_part(con, "combined", columns, output_dir / "creation.parquet")
        assert n_rows == n_units
        written["creation"] = len(columns)
    return written

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- stage 4 p1: transfer features of one snapshot ---")
    parser.add_argument("-e", "--end-window", type=int, help="last window of the snapshot")
    parser.add_argument("-c", "--config", type=Path, help="frozen config: window_block_size, snapshot_windows, lengths")
    parser.add_argument("--pipeline-root", type=Path, default=Path("data/pipeline"), help="folder holding stage_0_dataset, stage_3_pair_relations")
    parser.add_argument("--blacklist", type=Path, help="p16 parquet (account, block)")
    parser.add_argument("--creations", type=Path, help="p10 parquet (creator, account, bn)")
    parser.add_argument("-o", "--output", type=Path, help="output folder: one parquet per part, all with the same rows in the same order")
    parser.add_argument("--memory-limit", type=str, default="8GB", help="DuckDB memory limit")
    parser.add_argument("--threads", type=int, default=4, help="DuckDB threads")
    args = parser.parse_args()

    conf = read_json(args.config)
    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    create_dir(args.output)

    con = open_work_db(Path(alterable_conf["st0_duckdb_tmp"]), memory_limit=args.memory_limit, threads=args.threads)
    written = build_features(con, args.pipeline_root, args.blacklist, args.creations, args.output, args.end_window,
                             lengths=conf["lengths"], snapshot_length=conf["snapshot_windows"], window_size=conf["window_block_size"])
    n_units, = con.execute("SELECT count(*) FROM units").fetchone()
    print(f"[stage_4] window {args.end_window}: {n_units:,} accounts, {len(written)} parts newly written ({sum(written.values())} columns) -> {args.output}")
