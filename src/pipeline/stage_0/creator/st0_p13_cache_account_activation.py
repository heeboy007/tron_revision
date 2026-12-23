import argparse
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

def cache_account_activation(con):
    """조회한 주소마다 누가 언제 활성화했는가 (view account_activation: src/store/collect/activation/build.py 의 표).

    반환 : account, activator, block, kind, status  -- account 순. activator 와 block 은 status 가 ok 일 때만 있다
    """
    table = con.execute("SELECT account, activator, block, kind, status FROM account_activation ORDER BY account").df()
    assert table["account"].is_unique, "같은 주소가 두 번 있다"
    return table

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- account activation cache ---")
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
    table = cache_account_activation(con)
    print(f"[stage_0] activations: {len(table):,} accounts, " + ", ".join(f"{name} {n:,}" for name, n in table["status"].value_counts().items()))
    table.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
