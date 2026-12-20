import argparse
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection

def balance_change(con, first_bn, end_bn: int) -> pd.DataFrame:
    """[first_bn, end_bn) 동안 (제공자, 수령자) 쌍별 ENERGY 위임 잔액의 변화량 = 위임 금액 합 - 회수 금액 합.

    first_bn 이 None 이면 DB 의 처음부터 더한다 (그러면 변화량이 곧 end_bn 직전의 잔액이다).
    반환 : src, dst, amt (SUN 단위 정수, 0 인 쌍은 빠진다)
    """
    sql = """
        SELECT
            from_addr AS src,
            to_addr AS dst,
            sum(CASE WHEN type == 'delegate' THEN amount ELSE -amount END)::BIGINT AS amt
        FROM resource_tx
        WHERE block_number < $end_bn
            AND ($first_bn IS NULL OR block_number >= $first_bn)
            AND success
            AND (type == 'delegate' OR type == 'undelegate')
            AND res_type == 'ENERGY'
        GROUP BY src, dst
        HAVING amt <> 0
        ORDER BY src, dst
    """
    return con.execute(sql, {"first_bn": first_bn, "end_bn": end_bn}).df()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- initial delegation balance (before the first dev window) ---")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes, dev start window)")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    output_path = Path(args.output)
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    conf = read_json(Path(args.config))

    con = get_duckdb_connection(
        db_path=db_path,
        memory_limit="4GB",
        threads=4,
        temp_directory=db_tmp_path
    )

    # 기준 블록 = 개발 구간 첫 창의 첫 블록. 그 직전까지의 잔액을 한 번만 만들어 둔다.
    base_bn = conf["dev_start_window_no"] * conf["window_block_size"]
    print(f"[stage_0] Initial delegation balance before block {base_bn}")

    balance = balance_change(con, first_bn=None, end_bn=base_bn)
    assert (balance["amt"] > 0).all(), "잔액이 음수인 쌍이 있다: DB 가 위임 이력의 처음부터 들어 있지 않다"
    balance.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
