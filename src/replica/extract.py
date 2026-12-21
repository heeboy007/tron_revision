"""tron.db 에서 파이프라인이 읽는 행과 열만 뽑아 parquet 로 쓴다 (공개용 복제본의 원본 파일).

뽑는 것
  resource_tx           성공한 delegate / undelegate (ENERGY, BANDWIDTH). stage 0 의 모든 질의가 이 조건으로만 읽는다.
  resource_tx_multisig  위 행 가운데 다중 서명 거래의 서명자.
  usdt_tx               성공한 transfer 호출, 자기 자신에게 보낸 것 제외 (p3 의 조건).
바꾸는 것
  tx_id  원래의 32바이트 해시 대신 "같은 블록 안에서 해시 순서로 매긴 순번"(0부터)을 넣는다.
         파이프라인은 tx_id 를 (1) 같은 블록 안의 정렬, (2) resource_tx 와 resource_tx_multisig 의 연결
         (tx_id, block_number) 에만 쓰므로 결과가 같다.
  주소   tron.db 와 같은 정수 address_id 그대로. address_identity 는 뽑지 않는다.
읽지 않는 열(lock, lock_period, permission_id, USDT 의 time / amount / tx_id)은 넣지 않는다.

파일은 블록 구간(chunk)별로 나뉘고, 이미 있는 파일은 건너뛴다 (중간에 끊겨도 이어서 돌릴 수 있다).
"""
import argparse
from pathlib import Path

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

KEPT_RESOURCE_ROWS = "success AND (type == 'delegate' OR type == 'undelegate')"

def copy_to_parquet(con, select_sql: str, path: Path):
    """질의 결과를 parquet 로 쓴다. 임시 이름으로 쓴 뒤 이름을 바꿔, 끊긴 파일이 완성본으로 남지 않게 한다."""
    partial = path.with_suffix(".partial")
    con.execute(f"COPY ({select_sql}) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)")
    partial.rename(path)

def extract_resource(con, first_bn: int, end_bn: int, path: Path):
    copy_to_parquet(con, f"""
        SELECT
            block_number,
            (rank() OVER (PARTITION BY block_number ORDER BY tx_id) - 1)::INTEGER AS tx_id,
            time, from_addr, to_addr, amount,
            type::VARCHAR AS type, res_type::VARCHAR AS res_type,
            success, signer_id, n_signers
        FROM resource_tx
        WHERE block_number >= {first_bn} AND block_number < {end_bn} AND {KEPT_RESOURCE_ROWS}
        ORDER BY block_number, tx_id
    """, path)

def extract_usdt(con, first_bn: int, end_bn: int, path: Path):
    copy_to_parquet(con, f"""
        SELECT block_number, from_addr, to_addr, type::VARCHAR AS type, success
        FROM usdt_tx
        WHERE block_number >= {first_bn} AND block_number < {end_bn}
            AND success AND type == 'transfer' AND from_addr <> to_addr
        ORDER BY block_number
    """, path)

def extract_multisig(con, first_bn: int, end_bn: int, path: Path):
    """다중 서명 행. tx_id 는 extract_resource 와 같은 방식의 순번이어야 하므로, 해당 블록들의 순번을 다시 매겨 붙인다."""
    copy_to_parquet(con, f"""
        WITH multisig AS (
            SELECT * FROM resource_tx_multisig WHERE block_number >= {first_bn} AND block_number < {end_bn}
        ), ranked AS (
            SELECT block_number, tx_id AS real_tx_id,
                   (rank() OVER (PARTITION BY block_number ORDER BY tx_id) - 1)::INTEGER AS tx_id
            FROM resource_tx
            WHERE block_number IN (SELECT DISTINCT block_number FROM multisig) AND {KEPT_RESOURCE_ROWS}
        )
        SELECT m.block_number, r.tx_id, m.signer_idx, m.signer_id
        FROM multisig m JOIN ranked r ON r.block_number = m.block_number AND r.real_tx_id = m.tx_id
        ORDER BY m.block_number, r.tx_id, m.signer_idx
    """, path)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica: extract the rows the pipeline reads from tron.db ---")
    parser.add_argument("--db", type=Path, help="tron.db (read only)")
    parser.add_argument("--resource-first", type=int, help="first block of resource_tx (the start of the delegation history)")
    parser.add_argument("--usdt-first", type=int, help="first block of usdt_tx (first block of the first window)")
    parser.add_argument("--end", type=int, help="end block (exclusive)")
    parser.add_argument("--chunk", type=int, default=200_000, help="blocks per file")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("-o", "--output", type=Path, help="output directory")
    args = parser.parse_args()

    con = get_duckdb_connection(args.db, memory_limit="8GB", threads=4, temp_directory=args.temp)
    jobs = [("resource_tx", extract_resource, args.resource_first), ("usdt_tx", extract_usdt, args.usdt_first)]
    for table, extract, first in jobs:
        (args.output / table).mkdir(parents=True, exist_ok=True)
        for start in range(first, args.end, args.chunk):
            path = args.output / table / f"bn_{start:09d}.parquet"
            if path.exists():
                continue
            extract(con, start, min(start + args.chunk, args.end), path)
            print(f"{table} {start} -> {path}", flush=True)

    (args.output / "resource_tx_multisig").mkdir(parents=True, exist_ok=True)
    path = args.output / "resource_tx_multisig" / "all.parquet"
    if not path.exists():
        extract_multisig(con, args.resource_first, args.end, path)
        print(f"resource_tx_multisig -> {path}", flush=True)
