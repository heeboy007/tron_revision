"""extract_usdt_signers.py 가 뽑은 조각들을 address_id 로 바꿔 저장소의 표 usdt_signer 에 넣는다.

입력 : {parts}/block_*.parquet (주소 21바이트 원문) 와 그 done.json, --db 의 view address_identity
출력 : {out}/all.parquet        block_number, tx_id, owner, signer_idx, signer_id, n_signers, permission_id
       {hash-out}/all.parquet   block_number, tx_id, tx_hash
  한 줄은 서명자 하나다. USDT 컨트랙트를 직접 부른 거래 가운데 거래를 낸 계정(owner)이 아닌 키가 서명한 거래만 들어 있고,
  그런 거래는 서명자 전원이 들어 있다. 여기 없는 거래는 자기 키로만 서명한 것이다 (조각을 뽑은 블록 범위 안에서).
  tx_id 는 "같은 블록의 이 표 거래들 안에서 해시 순서로 매긴 순번"(0부터)이고, 해시는 따로 둔다.
  signer_idx, n_signers, permission_id 의 뜻은 resource_tx, resource_tx_multisig 와 같다.

하는 일:
  1. 조각에 나오는 주소 가운데 address_identity 에 없는 것을 추가한다 (src/trx/append_addresses.py 의 append_missing).
  2. 조각을 address_id 로 바꿔, 이미 있는 all.parquet 뒤에 더해 다시 쓴다. 조각의 블록이 이미 들어 있으면 멈춘다.
  3. 쓴 파일을 확인한 뒤, 원문 주소가 든 조각 parquet 을 지운다. done.json 은 남는다 (어느 블록 범위를 뽑았는지의 기록).
--write 를 주지 않으면 1번에서 세기만 하고 끝낸다.
"""
import argparse
from pathlib import Path

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.store.append_addresses import append_missing
from src.store.check_addresses import BODY, WELL_FORMED

FINGERPRINT = "SELECT count(*), coalesce(sum(hash(block_number, tx_hash, signer_idx, n_signers, permission_id)::HUGEINT), 0) FROM {source}"

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- USDT signers: raw parts -> store table usdt_signer ---")
    parser.add_argument("--db", type=Path, help="DuckDB file with the view address_identity (made by src/store/views.py)")
    parser.add_argument("--parts", type=Path, help="directory of the parts written by extract_usdt_signers.py")
    parser.add_argument("-o", "--output", type=Path, help="the usdt_signer folder of the store")
    parser.add_argument("--hash-output", type=Path, help="the usdt_signer_hash folder of the store")
    parser.add_argument("--address-output", type=Path, help="the address_identity folder of the store (gets a new file if addresses are missing)")
    parser.add_argument("--log", type=Path, help="directory for the record of appended addresses")
    parser.add_argument("--temp", type=Path, help="DuckDB spill directory")
    parser.add_argument("--memory-limit", default="16GB", help="DuckDB memory limit")
    parser.add_argument("--write", action="store_true", help="append the addresses and write the table (without it: count only)")
    args = parser.parse_args()

    parts = sorted(file for file in args.parts.glob("block_*.parquet") if file.with_name(file.name.replace(".parquet", ".done.json")).exists())
    if not parts:
        print("no parts to convert")
        raise SystemExit(0)
    raw = "read_parquet([" + ", ".join(f"'{file}'" for file in parts) + "])"
    con = get_duckdb_connection(args.db, memory_limit=args.memory_limit, threads=4, temp_directory=args.temp)

    n_rows, n_tx = con.execute(f"SELECT count(*), count(DISTINCT (block_number, tx_hash)) FROM {raw}").fetchone()
    n_bad = con.execute(f"""
        SELECT count(*) FROM {raw}
        WHERE owner IS NULL OR signer IS NULL OR NOT ({WELL_FORMED.format(col='owner')}) OR NOT ({WELL_FORMED.format(col='signer')})
    """).fetchone()[0]
    assert n_bad == 0, f"빈 주소나 형식이 틀린 주소가 든 줄이 {n_bad}개 있다"
    print(f"{len(parts)} parts ({parts[0].stem} .. {parts[-1].stem}): {n_rows:,} rows, {n_tx:,} transactions")

    # 1. 없는 주소를 address_identity 에 더한다
    con.execute(f"""
        CREATE TEMP TABLE body AS
        SELECT DISTINCT true_address FROM (
            SELECT {BODY.format(col='owner')} AS true_address FROM {raw} UNION ALL SELECT {BODY.format(col='signer')} FROM {raw}
        )
    """)
    left = append_missing(con, output=args.address_output, log=args.log,
                          source={"source": str(args.parts), "parts": [file.stem for file in parts]}, write=args.write)
    if not args.write:
        raise SystemExit(0)
    assert left == 0

    # 2. address_id 로 바꾼다. tx_id 는 블록 안에서 해시 순서로 매긴 순번
    con.execute(f"""
        CREATE TEMP TABLE added AS
        SELECT x.block_number,
               (dense_rank() OVER (PARTITION BY x.block_number ORDER BY x.tx_hash) - 1)::INTEGER AS tx_id,
               x.tx_hash, o.address_id AS owner, x.signer_idx, s.address_id AS signer_id, x.n_signers, x.permission_id
        FROM {raw} x
        JOIN address_identity o ON o.true_address = {BODY.format(col='x.owner')}
        JOIN address_identity s ON s.true_address = {BODY.format(col='x.signer')}
    """)
    assert con.execute("SELECT count(*) FROM added").fetchone()[0] == n_rows, "address_id 로 바꾸다가 줄 수가 달라졌다"
    assert con.execute(FINGERPRINT.format(source="added")).fetchone() == con.execute(FINGERPRINT.format(source=raw)).fetchone(), "바꾼 줄이 조각과 다르다"
    per_tx_ok, has_other = con.execute("""
        SELECT bool_and(n = n_signers AND low = 1 AND high = n_signers AND n_owner = 1), bool_and(other)
        FROM (
            SELECT count(*) AS n, min(signer_idx) AS low, max(signer_idx) AS high, any_value(n_signers) AS n_signers,
                   count(DISTINCT owner) AS n_owner, bool_or(signer_id != owner) AS other
            FROM added GROUP BY block_number, tx_id
        )
    """).fetchone()
    assert per_tx_ok, "서명자 줄 수가 n_signers 와 다르거나, 한 거래에 owner 가 둘이다 (같은 거래가 조각에 두 번 들어 있지 않은지 본다)"
    assert has_other, "자기 키로만 서명한 거래가 들어 있다"

    args.output.mkdir(parents=True, exist_ok=True)
    args.hash_output.mkdir(parents=True, exist_ok=True)
    out, hash_out = args.output / "all.parquet", args.hash_output / "all.parquet"
    assert out.exists() == hash_out.exists(), f"{out} 와 {hash_out} 가운데 하나만 있다"
    old_rows, old_tx = 0, 0
    table = "SELECT block_number, tx_id, owner, signer_idx, signer_id, n_signers, permission_id FROM added"
    hashes = "SELECT DISTINCT block_number, tx_id, tx_hash FROM added"
    if out.exists():
        old_rows = con.execute(f"SELECT count(*) FROM read_parquet('{out}')").fetchone()[0]
        old_tx = con.execute(f"SELECT count(*) FROM read_parquet('{hash_out}')").fetchone()[0]
        overlap = con.execute(f"SELECT count(*) FROM (SELECT DISTINCT block_number FROM added) SEMI JOIN read_parquet('{out}') USING (block_number)").fetchone()[0]
        assert overlap == 0, f"조각의 블록 {overlap:,}개가 이미 {out} 에 들어 있다. 지난번에 넣고 지우지 못한 조각 parquet 이 남아 있는지 본다"
        table = f"SELECT * FROM read_parquet('{out}') UNION ALL {table}"
        hashes = f"SELECT * FROM read_parquet('{hash_out}') UNION ALL {hashes}"
    partial, hash_partial = out.with_name("all.partial"), hash_out.with_name("all.partial")
    con.execute(f"COPY (SELECT * FROM ({table}) ORDER BY block_number, tx_id, signer_idx) TO '{partial}' (FORMAT parquet, COMPRESSION zstd)")
    con.execute(f"COPY (SELECT * FROM ({hashes}) ORDER BY block_number, tx_id) TO '{hash_partial}' (FORMAT parquet, COMPRESSION zstd)")

    # 3. 쓴 두 파일을 확인한다: 줄 수, 거래마다 해시 하나, 두 파일을 이으면 조각과 같은가
    rows, tx = con.execute(f"SELECT count(*), count(DISTINCT (block_number, tx_id)) FROM read_parquet('{partial}')").fetchone()
    hash_rows, hash_tx = con.execute(f"SELECT count(*), count(DISTINCT (block_number, tx_id)) FROM read_parquet('{hash_partial}')").fetchone()
    assert rows == old_rows + n_rows and tx == hash_rows == hash_tx == old_tx + n_tx, "쓴 파일의 줄 수나 거래 수가 맞지 않는다"
    restored = con.execute(FINGERPRINT.format(source=f"""(
        SELECT t.block_number, h.tx_hash, t.signer_idx, t.n_signers, t.permission_id
        FROM read_parquet('{partial}') t JOIN read_parquet('{hash_partial}') h USING (block_number, tx_id)
        SEMI JOIN (SELECT DISTINCT block_number FROM added) USING (block_number)
    )""")).fetchone()
    assert restored == con.execute(FINGERPRINT.format(source=raw)).fetchone(), "쓴 파일에서 되읽은 줄이 조각과 다르다"
    hash_partial.rename(hash_out)
    partial.rename(out)
    for file in parts:
        file.unlink()
    n_done = len(list(args.parts.glob("block_*.done.json")))
    print(f"usdt_signer: {rows:,} rows, {tx:,} transactions (added {n_rows:,} rows) -> {out}, {hash_out}")
    print(f"removed {len(parts)} raw parts; {n_done} block files extracted so far")
    if con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = 'usdt_signer'").fetchone()[0] == 0:
        print("view usdt_signer 가 아직 없다: src/store/views.py 를 다시 돌린다")
