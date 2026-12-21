import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

def cache_account_create(con):
    """성공한 AccountCreateContract 전부: 누가(creator) 어느 계정(account)을 어느 블록(bn)에서 만들었는가.

    계정 하나는 한 번만 만들어진다. TRX 를 처음 받으면서 활성화된 계정은 여기에 없다 (그것은 TRX 이체로 잡힌다).
    반환 : creator, account, bn  -- bn 순으로 정렬
    """
    sql = """
        SELECT owner_address AS creator, account_address AS account, block_number AS bn
        FROM account_create
        WHERE contract_ret = 'SUCCESS'
        ORDER BY bn
    """
    cols = con.execute(sql).fetchnumpy()
    table = pd.DataFrame({c: np.asarray(cols[c]) for c in ("creator", "account", "bn")})
    assert table["account"].is_unique, "같은 계정이 두 번 만들어졌다"
    return table

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- account creation cache ---")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    output_path = Path(args.output)
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    assert "st0_ac_duckdb" in alterable_conf, "STAGE_0_AC_PATH 가 .env 에 없다 (alterable_config 를 다시 만든다)"

    con = get_duckdb_connection(
        db_path=Path(alterable_conf["st0_ac_duckdb"]),
        memory_limit="4GB",
        threads=2,
        temp_directory=Path(alterable_conf["st0_duckdb_tmp"])
    )
    table = cache_account_create(con)
    print(f"[stage_0] account creations: {len(table):,} rows, blocks {table['bn'].min()} ~ {table['bn'].max()}")
    table.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
