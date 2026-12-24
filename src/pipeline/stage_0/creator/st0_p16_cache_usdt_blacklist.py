import argparse
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

def cache_usdt_blacklist(con):
    """계정마다 USDT blacklist 에 처음 오른 블록 (view usdt_blacklist: src/store/collect/blacklist/build.py 의 표).

    AddedBlackList 이벤트만 쓴다. 한 계정이 여러 번 올랐으면 가장 이른 블록이다.
    반환 : account, block  -- account 순
    """
    table = con.execute("""
        SELECT account, min(block) AS block
        FROM usdt_blacklist
        WHERE event = 'added'
        GROUP BY account
        ORDER BY account
    """).df()
    assert table["account"].is_unique, "같은 계정이 두 번 있다"
    return table

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- USDT blacklist cache ---")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    output_path = Path(args.output)
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    con = get_duckdb_connection(
        db_path=Path(alterable_conf["st0_duckdb"]),
        memory_limit="4GB",
        threads=2,
        temp_directory=Path(alterable_conf["st0_duckdb_tmp"])
    )
    table = cache_usdt_blacklist(con)
    print(f"[stage_0] blacklist: {len(table):,} accounts, blocks {table['block'].min():,} ~ {table['block'].max():,}")
    table.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
