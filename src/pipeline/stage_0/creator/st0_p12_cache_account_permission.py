import argparse
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

def cache_account_permission(con):
    """권한 변경 기록 전부 (view account_permission): 변경마다, 그 변경으로 권한에 올라간 key 마다 한 줄.

    계정의 어느 시점 권한은 그 시점 이전의 마지막 변경 (같은 account, 가장 큰 block) 의 줄들이다.
    반환 : account, block, kind (owner / witness / active), permission_id, key, weight, threshold, operations  -- account, block 순
    """
    return con.execute("""
        SELECT account, block, kind, permission_id, key, weight, threshold, operations
        FROM account_permission
        ORDER BY account, block, kind, permission_id, key
    """).df()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- account permission cache ---")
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
    table = cache_account_permission(con)
    print(f"[stage_0] permission keys: {len(table):,} rows of {table['account'].nunique():,} accounts, blocks {table['block'].min()} ~ {table['block'].max()}")
    table.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
