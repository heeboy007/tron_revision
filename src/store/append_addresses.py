"""address_identity 에 없는 주소에 새 address_id 를 주고, address_identity 폴더에 parquet 파일 하나로 더한다.

address_identity 는 parquet 폴더(src/store)이고 --db 의 view 로 읽는다. 기존 파일은 건드리지 않는다.
새 id 는 현재 최댓값 + 1 부터, 주소 본체(20바이트)의 바이트 순서대로 붙인다. 그렇게 해서 2,100,000,000 을 넘게 되면
(INTEGER 의 상한 2,147,483,647 까지 쓰지 않는다) 비어 있는 구간 (1,000,000,000 ~ 1,999,999,999) 에서 그 구간의 마지막 id 다음부터 붙인다.
이미 있는 주소는 건너뛰므로, 다시 돌리면 그때 새로 나온 주소만 추가된다.

이 파일을 직접 돌리면 TRX 이체 수집본의 주소를 넣는다. 다른 출처(예: src/store/collect 의 build.py 들)는 append_missing 을 불러 쓴다.
--write 를 주지 않으면 추가할 수와 id 범위만 센다.
출력: {out}/ids_{첫 id, 10자리}.parquet (address_id, true_address), 기록 json (출처, 추가한 수, 첫 id, 마지막 id; 주소는 적지 않는다).
"""
import argparse
import json
from datetime import datetime
from pathlib import Path

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.store.check_addresses import BODY, WELL_FORMED, completed_windows

TOP_LAST = 2_100_000_000                                # 이 번호까지만 쓴다. INTEGER 의 상한(2,147,483,647)에 붙이지 않는다
GAP_FIRST, GAP_LAST = 1_000_000_000, 1_999_999_999      # 기존 id 가 없는 구간
BODY = "unhex(substr(hex({col}), 3))"  # 21바이트 주소에서 앞의 0x41 을 뗀 본체
WELL_FORMED = "octet_length({col}) = 21 AND hex({col})[1:2] = '41'"

def completed_windows(trx_dir: Path, first: int, last: int) -> list[int]:
    return [w for w in range(first, last + 1) if (trx_dir / f"w{w}.done.json").exists() and (trx_dir / f"w{w}.parquet").exists()]


def first_new_id(con, n_new: int) -> int:
    """새 id 묶음의 첫 번호. 최댓값 다음부터 넣을 자리가 있으면 거기, 없으면 빈 구간."""
    max_id = con.execute("SELECT max(address_id) FROM address_identity").fetchone()[0]
    if max_id + n_new <= TOP_LAST:
        return max_id + 1
    max_in_gap = con.execute(f"SELECT max(address_id) FROM address_identity WHERE address_id BETWEEN {GAP_FIRST} AND {GAP_LAST}").fetchone()[0]
    first = GAP_FIRST if max_in_gap is None else max_in_gap + 1
    assert first + n_new - 1 <= GAP_LAST, "빈 구간에도 자리가 모자란다"
    return first


def append_missing(con, output: Path, log: Path, source: dict, write: bool) -> int:
    """임시 표 body (true_address: 주소 본체 20바이트, 서로 다른 값) 가운데 address_identity 에 없는 주소를 더한다.

    output : view 가 읽는 address_identity 폴더. 새 파일 하나를 쓴다
    log    : 기록 json 을 둘 폴더
    source : 기록 json 에 함께 적을 출처 정보
    write  : False 이면 세기만 한다
    반환   : 아직 address_identity 에 없는 주소의 수 (더했거나 처음부터 없었으면 0)
    """
    con.execute("CREATE OR REPLACE TEMP TABLE missing AS SELECT b.true_address FROM body b ANTI JOIN address_identity a ON a.true_address = b.true_address")
    n_body = con.execute("SELECT count(*) FROM body").fetchone()[0]
    n_new = con.execute("SELECT count(*) FROM missing").fetchone()[0]
    rows_before, max_id = con.execute("SELECT count(*), max(address_id) FROM address_identity").fetchone()
    print(f"{n_body:,} addresses, {n_new:,} not in address_identity")
    print(f"address_identity: {rows_before:,} rows, max id {max_id:,}")
    if n_new == 0:
        print("nothing to append")
        return 0
    first_id = first_new_id(con, n_new)
    last_id = first_id + n_new - 1
    taken = con.execute(f"SELECT count(*) FROM address_identity WHERE address_id BETWEEN {first_id} AND {last_id}").fetchone()[0]
    assert taken == 0, "새 id 범위에 이미 쓰인 id 가 있다"
    print(f"new ids {first_id:,}..{last_id:,}")
    if not write:
        print("count only (no --write): nothing was written")
        return n_new

    out = output / f"ids_{first_id:010d}.parquet"
    assert not out.exists(), f"{out} 가 이미 있다"
    partial = out.with_suffix(".partial")
    con.execute(f"""
        COPY (
            SELECT ({first_id} - 1 + row_number() OVER (ORDER BY true_address))::INTEGER AS address_id, true_address
            FROM missing ORDER BY true_address
        ) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)
    """)
    n_file, n_id, n_address, low, high = con.execute(f"""
        SELECT count(*), count(DISTINCT address_id), count(DISTINCT true_address), min(address_id), max(address_id) FROM read_parquet('{partial}')
    """).fetchone()
    assert n_file == n_id == n_address == n_new and low == first_id and high == last_id, "쓴 파일의 id 나 주소가 맞지 않는다"
    partial.rename(out)

    # view 가 새 파일을 읽는지, 이제 없는 주소가 남지 않는지
    rows_after = con.execute("SELECT count(*) FROM address_identity").fetchone()[0]
    left = con.execute("SELECT count(*) FROM body b ANTI JOIN address_identity a ON a.true_address = b.true_address").fetchone()[0]
    assert rows_after == rows_before + n_new and left == 0, \
        f"view 가 새 파일을 읽지 않는다: {out} 는 남겨 두었다. output 이 view 가 읽는 폴더인지 확인하고 src/store/views.py 를 다시 돌린다"
    print(f"appended {n_new:,} rows -> {out}; address_identity has {rows_after:,} rows")

    record = {"appended_at": datetime.now().isoformat(timespec="seconds"), **source, "file": str(out),
              "rows_before": rows_before, "appended": n_new, "first_id": first_id, "last_id": last_id, "rows_after": rows_after}
    log.mkdir(parents=True, exist_ok=True)
    path = log / f"address_append_{first_id}_{last_id}.json"
    path.write_text(json.dumps(record, indent=2))
    print(f"-> {path}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- TRX transfers: give ids to the addresses missing from address_identity ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the view address_identity (made by src/store/views.py)")
    parser.add_argument("--trx", type=Path, help="directory of the collected TRX transfers (w{window}.parquet)")
    parser.add_argument("--windows", type=int, nargs=2, help="first and last window")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("--write", action="store_true", help="write the new file (without it: count only)")
    parser.add_argument("-o", "--output", type=Path, help="the address_identity folder that gets the new file (one the view already reads)")
    parser.add_argument("--log", type=Path, help="directory for the record of what was appended")
    args = parser.parse_args()

    windows = completed_windows(args.trx, *args.windows)
    assert windows, "완료된 창이 없다"
    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)

    # 수집본의 서로 다른 주소 본체
    con.execute("CREATE TEMP TABLE raw_address (address BLOB)")
    for w in windows:
        file = f"read_parquet('{args.trx}/w{w}.parquet')"
        con.execute(f"INSERT INTO raw_address SELECT owner_address FROM {file} UNION SELECT to_address FROM {file}")
    n_bad = con.execute(f"SELECT count(*) FROM raw_address WHERE address IS NULL OR NOT ({WELL_FORMED.format(col='address')})").fetchone()[0]
    assert n_bad == 0, f"빈 주소나 형식이 틀린 주소가 {n_bad}개 있다"
    con.execute(f"CREATE TEMP TABLE body AS SELECT DISTINCT {BODY.format(col='address')} AS true_address FROM raw_address")
    con.execute("DROP TABLE raw_address")

    print(f"windows {windows[0]}..{windows[-1]} ({len(windows)} completed)")
    append_missing(con, output=args.output, log=args.log, source={"source": str(args.trx), "windows": windows}, write=args.write)
