"""tron.db 에서 파이프라인이 읽는 행과 열만 뽑아 parquet 로 쓴다 (공개용 복제본의 원본 파일).

뽑는 것
  resource_tx           성공한 delegate / undelegate (ENERGY, BANDWIDTH). stage 0 의 모든 질의가 이 조건으로만 읽는다.
  resource_tx_multisig  위 행 가운데 다중 서명 거래의 서명자.
  usdt_tx               성공한 transfer 호출, 자기 자신에게 보낸 것 제외 (p3 의 조건).
  trx_tx                TRX 이체 (성공한 TransferContract), 자기 자신에게 보낸 것 제외 (p9 의 조건). 열은 block_number, from_addr, to_addr.
  usdt_signer           USDT 컨트랙트를 직접 부른 거래 가운데 다른 key 가 서명한 거래의 서명자 (p11 이 읽는 열: block_number, owner, signer_id, n_signers).
  account_create        성공한 AccountCreateContract (p10 의 조건), 처음 블록부터. 열 이름은 p10 이 읽는 그대로 둔다.
  account_permission    권한 변경 기록 (p12 가 읽는 열 그대로), 처음 블록부터.
뒤의 네 표는 --trx-first / --signers / --ac-db / --permissions 를 준 것만 뽑는다. 앞의 두 표도 --resource-first / --usdt-first 를 준 것만 뽑는다.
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

def extract_trx(con, first_bn: int, end_bn: int, path: Path):
    copy_to_parquet(con, f"""
        SELECT block_number, from_addr, to_addr
        FROM trx_tx
        WHERE block_number >= {first_bn} AND block_number < {end_bn} AND from_addr <> to_addr
        ORDER BY block_number
    """, path)

def extract_usdt_signer(con, first_bn: int, end_bn: int, path: Path):
    """서명자마다 한 줄 (여럿이 서명한 거래는 여러 줄). 자기 key 의 줄도 그대로 둔다: p11 이 읽은 뒤에 거른다."""
    copy_to_parquet(con, f"""
        SELECT block_number, owner, signer_id, n_signers
        FROM usdt_signer
        WHERE block_number >= {first_bn} AND block_number < {end_bn}
        ORDER BY block_number, owner, signer_id
    """, path)

def extract_account_create(con, path: Path):
    copy_to_parquet(con, """
        SELECT block_number, owner_address, account_address, contract_ret::VARCHAR AS contract_ret
        FROM account_create
        WHERE contract_ret = 'SUCCESS'
        ORDER BY block_number, account_address
    """, path)

def extract_account_permission(con, path: Path):
    copy_to_parquet(con, """
        SELECT account, block, kind::VARCHAR AS kind, permission_id, key, weight, threshold, operations::VARCHAR AS operations
        FROM account_permission
        ORDER BY account, block, kind, permission_id, key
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
    parser = argparse.ArgumentParser(description="--- replica: extract the rows the pipeline reads ---")
    parser.add_argument("--db", type=Path, help="database with resource_tx, usdt_tx, usdt_signer (read only)")
    parser.add_argument("--resource-first", type=int, help="first block of resource_tx (the start of the delegation history); omit to skip resource_tx and resource_tx_multisig")
    parser.add_argument("--usdt-first", type=int, help="first block of usdt_tx (first block of the first window); omit to skip")
    parser.add_argument("--trx-db", type=Path, help="database with trx_tx (default: --db)")
    parser.add_argument("--trx-first", type=int, help="first block of trx_tx; omit to skip")
    parser.add_argument("--signers", type=int, help="first block of usdt_signer; omit to skip")
    parser.add_argument("--ac-db", type=Path, help="database with account_create; omit to skip")
    parser.add_argument("--permissions", action="store_true", help="extract account_permission from --db")
    parser.add_argument("--end", type=int, help="end block (exclusive)")
    parser.add_argument("--chunk", type=int, default=200_000, help="blocks per file")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("-o", "--output", type=Path, help="output directory")
    args = parser.parse_args()

    def connect(path: Path):
        return get_duckdb_connection(path, memory_limit="8GB", threads=4, temp_directory=args.temp)

    # 표, 뽑는 함수, 읽을 DB, 첫 블록 (첫 블록을 주지 않은 표는 건너뛴다)
    jobs = [("resource_tx", extract_resource, args.db, args.resource_first),
            ("usdt_tx", extract_usdt, args.db, args.usdt_first),
            ("trx_tx", extract_trx, args.trx_db or args.db, args.trx_first)]
    for table, extract, db, first in jobs:
        if first is None:
            continue
        con = connect(db)
        (args.output / table).mkdir(parents=True, exist_ok=True)
        for start in range(first, args.end, args.chunk):
            path = args.output / table / f"bn_{start:09d}.parquet"
            if path.exists():
                continue
            extract(con, start, min(start + args.chunk, args.end), path)
            print(f"{table} {start} -> {path}", flush=True)
        con.close()

    # 파일 하나로 쓰는 표들
    whole = [("resource_tx_multisig", args.resource_first is not None, args.db, lambda con, path: extract_multisig(con, args.resource_first, args.end, path)),
             ("usdt_signer", args.signers is not None, args.db, lambda con, path: extract_usdt_signer(con, args.signers, args.end, path)),
             ("account_create", args.ac_db is not None, args.ac_db, extract_account_create),
             ("account_permission", args.permissions, args.db, extract_account_permission)]
    for table, wanted, db, extract in whole:
        path = args.output / table / "all.parquet"
        if not wanted or path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        con = connect(db)
        extract(con, path)
        con.close()
        print(f"{table} -> {path}", flush=True)
