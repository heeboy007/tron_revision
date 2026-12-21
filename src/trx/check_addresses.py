"""TRX 이체 수집본의 주소가 tron.db 의 address_identity 에 얼마나 들어 있는지 확인한다.

수집본 (collect1): 창마다 w{창}.parquet, 완료 표시는 w{창}.done.json.
  열: block_number, tx_index, tx_id, block_ts_ms, owner_address, to_address, amount
  주소는 21바이트 원문 (0x41 + 본체 20바이트). address_identity.true_address 는 본체 20바이트다.

하는 일 (읽기만 한다. tron.db 에는 아무것도 쓰지 않는다):
  1. 완료된 창의 보낸 주소·받은 주소를 모아 서로 다른 주소를 센다. 21바이트가 아니거나 0x41 로 시작하지 않는 것은 따로 센다.
  2. 본체 20바이트를 address_identity 와 맞춰, 있는 주소와 없는 주소를 센다.
  3. 창마다 이체 행을 셋으로 나눈다: 양쪽 주소가 다 있는 행, 한쪽만 있는 행, 양쪽 다 없는 행.
출력: 요약 json 하나.
"""
import argparse
import json
from pathlib import Path

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

BODY = "unhex(substr(hex({col}), 3))"  # 21바이트 주소에서 앞의 0x41 을 뗀 본체
WELL_FORMED = "octet_length({col}) = 21 AND hex({col})[1:2] = '41'"


def completed_windows(trx_dir: Path, first: int, last: int) -> list[int]:
    return [w for w in range(first, last + 1) if (trx_dir / f"w{w}.done.json").exists() and (trx_dir / f"w{w}.parquet").exists()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- TRX transfers: how many of their addresses are in address_identity ---")
    parser.add_argument("--db", type=Path, help="tron.db (read only)")
    parser.add_argument("--trx", type=Path, help="directory of the collected TRX transfers (w{window}.parquet)")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("-o", "--output", type=Path, help="output json")
    args = parser.parse_args()

    windows = completed_windows(args.trx, *args.windows)
    missing_windows = [w for w in range(args.windows[0], args.windows[1] + 1) if w not in windows]
    assert windows, "완료된 창이 없다"
    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)

    # 1. 서로 다른 주소 (원문 21바이트)
    con.execute("CREATE TEMP TABLE raw_address (address BLOB)")
    for w in windows:
        file = f"read_parquet('{args.trx}/w{w}.parquet')"
        con.execute(f"INSERT INTO raw_address SELECT owner_address FROM {file} UNION SELECT to_address FROM {file}")
    con.execute("CREATE TEMP TABLE address AS SELECT DISTINCT address FROM raw_address")
    con.execute("DROP TABLE raw_address")
    n_address, n_null, n_malformed = con.execute(f"""
        SELECT count(address), count(*) FILTER (WHERE address IS NULL),
               count(*) FILTER (WHERE address IS NOT NULL AND NOT ({WELL_FORMED.format(col='address')}))
        FROM address
    """).fetchone()

    # 2. address_identity 와 맞춘다
    con.execute(f"""
        CREATE TEMP TABLE known AS
        SELECT t.address, a.address_id
        FROM (SELECT address, {BODY.format(col='address')} AS body FROM address WHERE {WELL_FORMED.format(col='address')}) t
        JOIN address_identity a ON a.true_address = t.body
    """)
    n_known, n_known_distinct = con.execute("SELECT count(*), count(DISTINCT address) FROM known").fetchone()
    assert n_known == n_known_distinct, "address_identity 에 같은 주소가 두 번 있다"

    # 3. 창마다 이체 행을 나눈다
    by_window = []
    for w in windows:
        rows, both, one, neither = con.execute(f"""
            SELECT count(*),
                   count(*) FILTER (WHERE f.address IS NOT NULL AND t.address IS NOT NULL),
                   count(*) FILTER (WHERE (f.address IS NULL) <> (t.address IS NULL)),
                   count(*) FILTER (WHERE f.address IS NULL AND t.address IS NULL)
            FROM read_parquet('{args.trx}/w{w}.parquet') x
            LEFT JOIN known f ON f.address = x.owner_address
            LEFT JOIN known t ON t.address = x.to_address
        """).fetchone()
        expected = json.loads((args.trx / f"w{w}.done.json").read_text())["rows"]["trx"]
        assert rows == expected, f"창 {w}: 행 수가 done.json 과 다르다 ({rows} != {expected})"
        by_window.append({"window": w, "rows": rows, "both_known": both, "one_known": one, "neither_known": neither})
        print(f"w{w}: rows {rows:,}  both {both:,}  one {one:,}  neither {neither:,}")

    total = {key: sum(r[key] for r in by_window) for key in ["rows", "both_known", "one_known", "neither_known"]}
    summary = {
        "windows": windows,
        "windows_not_completed": missing_windows,
        "distinct_addresses": n_address,
        "null_addresses": n_null,
        "malformed_addresses": n_malformed,
        "addresses_in_address_identity": n_known,
        "addresses_not_in_address_identity": n_address - n_malformed - n_known,
        "transfers": total,
        "by_window": by_window,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2))
    print(json.dumps({k: v for k, v in summary.items() if k != "by_window"}, indent=2))
    print(f"-> {args.output}")
