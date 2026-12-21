"""tron.db 의 표를 전부 parquet 파일로 나눠 쓴다 (행과 열을 빼지 않는다). tron.db 는 읽기만 한다.

만드는 폴더 ({out} 아래)
  resource_tx/bn_{첫 블록}.parquet       블록 구간(chunk)마다 하나. 해시를 뺀 모든 열.
  resource_tx_hash/bn_{첫 블록}.parquet  block_number, tx_id, tx_hash : 거래마다 한 행.
  usdt_tx/ , usdt_tx_hash/               같은 방식.
  resource_tx_multisig/all.parquet       block_number, tx_id, signer_idx, signer_id
  blocks/bn_{첫 블록}.parquet            열 그대로.
  address_identity/ids_{첫 id}.parquet   id 구간마다 하나. 열 그대로.

tx_id 를 바꾼다: 표의 tx_id 열에는 32바이트 해시 대신 "그 표의 같은 블록 안에서 해시 순서로 매긴 순번"(0부터, 같은 해시는
같은 순번)을 넣고, 해시는 *_hash 폴더에 (block_number, tx_id) 와 함께 따로 둔다. 둘을 (block_number, tx_id) 로 이으면
원래 표가 그대로 나온다. 파이프라인은 tx_id 를 블록 안의 정렬과 resource_tx - resource_tx_multisig 연결에만 쓰므로 결과가 같다.

파일마다 쓴 뒤에 확인한다: 다시 읽어 해시를 이어 붙인 행들의 수와 지문(행마다 hash 를 구해 더한 값)이 tron.db 의 그 구간과 같은지.
이미 있는 파일은 건너뛴다.
"""
import argparse
from pathlib import Path

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

# 해시를 뺀 열 (tron.db 의 열 그대로; ENUM 은 글자로 쓴다)
RESOURCE_COLUMNS = ["time", "from_addr", "to_addr", "amount", "type::VARCHAR AS type", "success", "res_type::VARCHAR AS res_type",
                    "lock", "lock_period", "permission_id", "signer_id", "n_signers"]
USDT_COLUMNS = ["time", "from_addr", "to_addr", "amount", "type::VARCHAR AS type", "success"]
ID_RANGE = 100_000_000


def names(columns: list[str]) -> list[str]:
    return [c.split(" AS ")[-1] for c in columns]


def fingerprint(con, source: str, columns: list[str]) -> tuple:
    """행의 수와, 행마다 구한 hash 의 합. 행의 순서와 무관하고 같은 행이 여러 번 있어도 센다."""
    return con.execute(f"SELECT count(*), coalesce(sum(hash({', '.join(columns)})::HUGEINT), 0) FROM {source}").fetchone()


def write_parquet(con, select_sql: str, path: Path):
    partial = path.with_suffix(".partial")
    con.execute(f"COPY ({select_sql}) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)")
    return partial


def split_transactions(con, table: str, columns: list[str], first_bn: int, end_bn: int, out: Path):
    """tx_id(해시)가 있는 표의 한 구간: 본체 파일과 해시 파일."""
    body_path = out / table / f"bn_{first_bn:09d}.parquet"
    hash_path = out / f"{table}_hash" / f"bn_{first_bn:09d}.parquet"
    if body_path.exists() and hash_path.exists():
        return None
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE chunk AS
        SELECT block_number, (dense_rank() OVER (PARTITION BY block_number ORDER BY tx_id) - 1)::INTEGER AS tx_rank, tx_id AS tx_hash,
               {', '.join(columns)}
        FROM {table}
        WHERE block_number >= {first_bn} AND block_number < {end_bn}
    """)
    kept = names(columns)
    body = write_parquet(con, f"SELECT block_number, tx_rank AS tx_id, {', '.join(kept)} FROM chunk ORDER BY block_number, tx_rank", body_path)
    hashes = write_parquet(con, "SELECT DISTINCT block_number, tx_rank AS tx_id, tx_hash FROM chunk ORDER BY block_number, tx_rank", hash_path)

    # 확인: 쓴 두 파일을 이어 붙이면 tron.db 의 그 구간과 같은가
    original_columns = ["block_number", "tx_id"] + columns
    original = fingerprint(con, f"(SELECT * FROM {table} WHERE block_number >= {first_bn} AND block_number < {end_bn})",
                           [c.split(" AS ")[0] for c in original_columns])
    restored = fingerprint(con, f"""(
        SELECT b.block_number, h.tx_hash, {', '.join('b.' + c for c in kept)}
        FROM read_parquet('{body}') b JOIN read_parquet('{hashes}') h ON h.block_number = b.block_number AND h.tx_id = b.tx_id
    )""", ["block_number", "tx_hash"] + kept)
    assert original == restored, f"{table} {first_bn}: 쓴 파일이 tron.db 와 다르다 ({original} != {restored})"
    n_hash, n_key = con.execute(f"SELECT count(*), count(DISTINCT (block_number, tx_id)) FROM read_parquet('{hashes}')").fetchone()
    assert n_hash == n_key, f"{table} {first_bn}: 한 순번에 해시가 둘 이상이다"
    hashes.rename(hash_path)
    body.rename(body_path)
    return original[0]


def split_blocks(con, first_bn: int, end_bn: int, out: Path):
    path = out / "blocks" / f"bn_{first_bn:09d}.parquet"
    if path.exists():
        return None
    columns = ["block_number", "time", "tx_count_external", "tx_count_internal"]
    where = f"block_number >= {first_bn} AND block_number < {end_bn}"
    partial = write_parquet(con, f"SELECT {', '.join(columns)} FROM blocks WHERE {where} ORDER BY block_number", path)
    original = fingerprint(con, f"(SELECT * FROM blocks WHERE {where})", columns)
    assert original == fingerprint(con, f"read_parquet('{partial}')", columns), f"blocks {first_bn}: 쓴 파일이 tron.db 와 다르다"
    partial.rename(path)
    return original[0]


def split_multisig(con, out: Path):
    """다중 서명 행. tx_id 는 resource_tx 와 같은 순번이어야 하므로, 해당 블록들의 순번을 다시 매겨 붙인다."""
    path = out / "resource_tx_multisig" / "all.parquet"
    if path.exists():
        return None
    partial = write_parquet(con, """
        WITH ranked AS (
            SELECT DISTINCT block_number, tx_id AS tx_hash, (dense_rank() OVER (PARTITION BY block_number ORDER BY tx_id) - 1)::INTEGER AS tx_id
            FROM resource_tx WHERE block_number IN (SELECT DISTINCT block_number FROM resource_tx_multisig)
        )
        SELECT m.block_number, r.tx_id, m.signer_idx, m.signer_id
        FROM resource_tx_multisig m JOIN ranked r ON r.block_number = m.block_number AND r.tx_hash = m.tx_id
        ORDER BY m.block_number, r.tx_id, m.signer_idx
    """, path)
    columns = ["block_number", "signer_idx", "signer_id"]
    original = fingerprint(con, "resource_tx_multisig", columns)
    assert original == fingerprint(con, f"read_parquet('{partial}')", columns), "resource_tx_multisig: resource_tx 에 없는 거래가 있거나 행이 다르다"
    partial.rename(path)
    return original[0]


def split_addresses(con, first_id: int, out: Path):
    path = out / "address_identity" / f"ids_{first_id:010d}.parquet"
    if path.exists():
        return None
    columns = ["address_id", "true_address"]
    where = f"address_id >= {first_id} AND address_id < {first_id + ID_RANGE}"
    if con.execute(f"SELECT count(*) FROM address_identity WHERE {where}").fetchone()[0] == 0:
        return 0                                    # 이 구간에는 id 가 없다: 파일을 만들지 않는다
    partial = write_parquet(con, f"SELECT address_id, true_address FROM address_identity WHERE {where} ORDER BY address_id", path)
    original = fingerprint(con, f"(SELECT * FROM address_identity WHERE {where})", columns)
    assert original == fingerprint(con, f"read_parquet('{partial}')", columns), f"address_identity {first_id}: 쓴 파일이 tron.db 와 다르다"
    partial.rename(path)
    return original[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- store: split every table of tron.db into parquet files ---")
    parser.add_argument("--db", type=Path, help="tron.db (read only)")
    parser.add_argument("--chunk", type=int, default=200_000, help="blocks per file")
    parser.add_argument("--tables", nargs="+", default=["address_identity", "blocks", "resource_tx", "resource_tx_multisig", "usdt_tx"])
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("-o", "--output", type=Path, help="output directory")
    args = parser.parse_args()

    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)
    for folder in ["address_identity", "blocks", "resource_tx", "resource_tx_hash", "resource_tx_multisig", "usdt_tx", "usdt_tx_hash"]:
        (args.output / folder).mkdir(parents=True, exist_ok=True)

    def block_chunks(table: str):
        first, last = con.execute(f"SELECT min(block_number), max(block_number) FROM {table}").fetchone()
        return range(first // args.chunk * args.chunk, last + 1, args.chunk)

    for table in args.tables:
        if table == "address_identity":
            first, last = con.execute("SELECT min(address_id), max(address_id) FROM address_identity").fetchone()
            for start in range(first // ID_RANGE * ID_RANGE, last + 1, ID_RANGE):
                rows = split_addresses(con, start, args.output)
                print(f"address_identity {start:,}: " + ("skip" if rows is None else f"{rows:,} rows"), flush=True)
        elif table == "blocks":
            for start in block_chunks("blocks"):
                rows = split_blocks(con, start, start + args.chunk, args.output)
                print(f"blocks {start:,}: " + ("skip" if rows is None else f"{rows:,} rows"), flush=True)
        elif table == "resource_tx_multisig":
            rows = split_multisig(con, args.output)
            print("resource_tx_multisig: " + ("skip" if rows is None else f"{rows:,} rows"), flush=True)
        else:
            columns = {"resource_tx": RESOURCE_COLUMNS, "usdt_tx": USDT_COLUMNS}[table]
            for start in block_chunks(table):
                rows = split_transactions(con, table, columns, start, start + args.chunk, args.output)
                print(f"{table} {start:,}: " + ("skip" if rows is None else f"{rows:,} rows"), flush=True)
