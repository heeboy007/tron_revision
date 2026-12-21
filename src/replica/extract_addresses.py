"""복제본(2a)에 나오는 주소 id 의 실제 주소 대응표를 뽑는다 (제한 공개 기록 2b 용).

2a 의 parquet 에 등장하는 모든 주소 id (제공자, 수령자, 서명자, 송신자, 수취인)를 모아
tron.db 의 address_identity 와 맞춘다. 출력: address_id, true_address (20바이트 주소 본체).
"""
import argparse
from pathlib import Path

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica 2b: address_id -> real address, for the ids that appear in 2a ---")
    parser.add_argument("--db", type=Path, help="tron.db (read only)")
    parser.add_argument("-i", "--input", type=Path, help="directory written by extract.py (2a parquet)")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("-o", "--output", type=Path, help="output parquet")
    args = parser.parse_args()

    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)
    resource = f"read_parquet('{args.input}/resource_tx/*.parquet')"
    multisig = f"read_parquet('{args.input}/resource_tx_multisig/*.parquet')"
    usdt = f"read_parquet('{args.input}/usdt_tx/*.parquet')"
    con.execute(f"""
        CREATE TEMP TABLE ids AS
        SELECT from_addr AS address_id FROM {resource}
        UNION SELECT to_addr FROM {resource}
        UNION SELECT signer_id FROM {resource} WHERE signer_id IS NOT NULL
        UNION SELECT signer_id FROM {multisig}
        UNION SELECT from_addr FROM {usdt}
        UNION SELECT to_addr FROM {usdt}
    """)
    n_ids = con.execute("SELECT count(*) FROM ids").fetchone()[0]

    args.output.parent.mkdir(parents=True, exist_ok=True)
    partial = args.output.with_name(args.output.name + ".partial")
    con.execute(f"""
        COPY (
            SELECT a.address_id, a.true_address
            FROM address_identity a SEMI JOIN ids ON a.address_id = ids.address_id
            ORDER BY a.address_id
        ) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)
    """)
    n_rows, n_distinct, n_null = con.execute(f"""
        SELECT count(*), count(DISTINCT address_id), count(*) FILTER (WHERE true_address IS NULL OR octet_length(true_address) <> 20)
        FROM read_parquet('{partial}')
    """).fetchone()
    print(f"{n_ids:,} ids in 2a, {n_rows:,} found in address_identity")
    assert n_rows == n_ids, "2a 에 있는 id 가운데 address_identity 에 없는 것이 있다"
    assert n_distinct == n_rows, "address_identity 에 같은 id 가 두 번 있다"
    assert n_null == 0, "20바이트가 아닌 주소가 있다"
    partial.rename(args.output)
    print(f"-> {args.output}")
