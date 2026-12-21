"""TRX 이체 수집본을 저장소(src/store)의 표 모양으로 바꿔 창마다 parquet 로 쓴다. 수집본의 열을 하나도 버리지 않는다.

입력: 수집본 w{창}.parquet (block_number, tx_index, tx_id = 32바이트 해시, block_ts_ms, owner_address, to_address, amount;
      주소는 21바이트 원문), --db 의 view address_identity (읽기 전용).
출력 (usdt_tx 와 같은 방식):
  {out}/bn_{창의 첫 블록, 9자리}.parquet       block_number, tx_id, tx_index, time, from_addr, to_addr, amount
  {hash-out}/bn_{창의 첫 블록, 9자리}.parquet  block_number, tx_id, tx_hash
  tx_id 는 해시 대신 "같은 블록의 TRX 이체들 안에서 해시 순서로 매긴 순번"(0부터)이고, 해시는 따로 둔다.
  tx_index 는 그 거래가 블록 안에서 놓인 자리(수집본의 값 그대로)다. 주소는 정수 address_id.
{out} 은 저장소의 trx_tx 폴더, {hash-out} 은 trx_tx_hash 폴더다. src/store/views.py 의 view 가 이 폴더들을 읽는다.

이미 있는 창은 건너뛴다 (예전 모양, 즉 tx_id 열이 없는 파일은 다시 만든다).
address_identity 에 없는 주소가 있으면 멈춘다 (먼저 append_addresses.py 를 돌린다).
창마다 쓴 뒤에 확인한다: 두 파일을 이어 붙인 행들의 수와 지문이 수집본과 같은지.
"""
import argparse
import json
from pathlib import Path

import pyarrow.parquet as pq

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.trx.check_addresses import BODY, completed_windows

WINDOW_BLOCKS = 200_000


def window_file(directory: Path, window: int) -> Path:
    return directory / f"bn_{window * WINDOW_BLOCKS:09d}.parquet"


def converted(table_dir: Path, hash_dir: Path, window: int) -> bool:
    """그 창의 두 파일이 지금 모양으로 다 있는가."""
    body, hashes = window_file(table_dir, window), window_file(hash_dir, window)
    return body.exists() and hashes.exists() and "tx_id" in pq.ParquetFile(body).schema_arrow.names


FINGERPRINT = "SELECT count(*), coalesce(sum(hash(block_number, tx_index, tx_hash, block_ts_ms, amount)::HUGEINT), 0) FROM {source}"

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- TRX transfers: the collection -> store tables trx_tx and trx_tx_hash ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the views address_identity and trx_tx (made by src/store/views.py)")
    parser.add_argument("--trx", type=Path, help="directory of the collected TRX transfers (w{window}.parquet)")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("-o", "--output", type=Path, help="the trx_tx folder of the store")
    parser.add_argument("--hash-output", type=Path, help="the trx_tx_hash folder of the store")
    args = parser.parse_args()

    table_dir, hash_dir = args.output, args.hash_output
    table_dir.mkdir(parents=True, exist_ok=True)
    hash_dir.mkdir(parents=True, exist_ok=True)
    completed = completed_windows(args.trx, *args.windows)
    todo = [w for w in completed if not converted(table_dir, hash_dir, w)]
    print(f"windows {args.windows[0]}..{args.windows[1]}: collected {len(completed)}, already converted {len(completed) - len(todo)}, to do {len(todo)}")

    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)
    if todo:
        # 바꿀 창들에 나오는 주소의 id 를 한 번에 찾아 둔다
        con.execute("CREATE TEMP TABLE raw_address (address BLOB)")
        for w in todo:
            file = f"read_parquet('{args.trx}/w{w}.parquet')"
            con.execute(f"INSERT INTO raw_address SELECT owner_address FROM {file} UNION SELECT to_address FROM {file}")
        con.execute(f"""
            CREATE TEMP TABLE known AS
            SELECT t.address, a.address_id
            FROM (SELECT DISTINCT address, {BODY.format(col='address')} AS body FROM raw_address) t
            JOIN address_identity a ON a.true_address = t.body
        """)
        n_address = con.execute("SELECT count(DISTINCT address) FROM raw_address").fetchone()[0]
        n_known = con.execute("SELECT count(*) FROM known").fetchone()[0]
        assert n_known == n_address, f"address_identity 에 없는 주소가 {n_address - n_known:,}개 있다. append_addresses.py 를 먼저 돌린다"
        con.execute("DROP TABLE raw_address")

        for w in todo:
            source = f"read_parquet('{args.trx}/w{w}.parquet')"
            out, hash_out = window_file(table_dir, w), window_file(hash_dir, w)
            partial, hash_partial = out.with_name(out.name + ".partial"), hash_out.with_name(hash_out.name + ".partial")
            con.execute(f"""
                CREATE OR REPLACE TEMP TABLE chunk AS
                SELECT x.block_number::INTEGER AS block_number,
                       (dense_rank() OVER (PARTITION BY x.block_number ORDER BY x.tx_id) - 1)::INTEGER AS tx_rank,
                       x.tx_index, x.tx_id::BLOB AS tx_hash, x.block_ts_ms,
                       f.address_id AS from_addr, t.address_id AS to_addr, x.amount
                FROM {source} x
                JOIN known f ON f.address = x.owner_address
                JOIN known t ON t.address = x.to_address
            """)
            con.execute(f"""
                COPY (
                    SELECT block_number, tx_rank AS tx_id, tx_index, to_timestamp(block_ts_ms // 1000) + to_milliseconds(block_ts_ms % 1000) AS time, from_addr, to_addr, amount
                    FROM chunk ORDER BY block_number, tx_index
                ) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)
            """)
            con.execute(f"""
                COPY (SELECT DISTINCT block_number, tx_rank AS tx_id, tx_hash FROM chunk ORDER BY block_number, tx_rank)
                TO '{hash_partial}' (FORMAT parquet, COMPRESSION zstd)
            """)

            # 확인: 쓴 두 파일을 이어 붙이면 수집본과 같은가
            original = con.execute(FINGERPRINT.format(source=f"(SELECT block_number, tx_index, tx_id::BLOB AS tx_hash, block_ts_ms, amount FROM {source})")).fetchone()
            restored = con.execute(FINGERPRINT.format(source=f"""(
                SELECT b.block_number::BIGINT AS block_number, b.tx_index, h.tx_hash, epoch_ms(b.time) AS block_ts_ms, b.amount
                FROM read_parquet('{partial}') b JOIN read_parquet('{hash_partial}') h ON h.block_number = b.block_number AND h.tx_id = b.tx_id
            )""")).fetchone()
            assert original == restored, f"창 {w}: 쓴 파일이 수집본과 다르다 ({original} != {restored})"
            rows, first, last = con.execute(f"SELECT count(*), min(block_number), max(block_number) FROM read_parquet('{partial}')").fetchone()
            expected = json.loads((args.trx / f"w{w}.done.json").read_text())["rows"]["trx"]
            assert rows == expected, f"창 {w}: 행 수가 done.json 과 다르다 ({rows} != {expected})"
            assert w * WINDOW_BLOCKS <= first and last < (w + 1) * WINDOW_BLOCKS, f"창 {w}: 블록이 창 밖에 있다"
            hash_partial.rename(hash_out)
            partial.rename(out)
            print(f"w{w}: {rows:,} rows -> {out.name}", flush=True)

    # view trx_tx 가 이 폴더를 읽고 있는지 확인한다
    n_files = len(list(table_dir.glob("bn_*.parquet")))
    has_view = con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = 'trx_tx'").fetchone()[0] == 1
    assert has_view, "view trx_tx 가 없다: src/store/views.py 를 다시 돌린다"
    n_view, first, last = con.execute(f"SELECT count(DISTINCT block_number // {WINDOW_BLOCKS}), min(block_number), max(block_number) FROM trx_tx").fetchone()
    assert n_view == n_files, f"view trx_tx 가 읽는 창 수({n_view})가 폴더의 파일 수({n_files})와 다르다: src/store/views.py 를 다시 돌린다"
    print(f"view trx_tx: {n_files} windows, blocks {first:,}..{last:,}")
