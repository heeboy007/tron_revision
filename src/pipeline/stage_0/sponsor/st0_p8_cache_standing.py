import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window
from src.pipeline.stage_0.sponsor.st0_p7_initial_balance import balance_change

def balance_change_by_block(con, first_bn: int, end_bn: int) -> pd.DataFrame:
    """[first_bn, end_bn) 안에서 쌍별·블록별 잔액 변화량. 한 블록 안의 사건은 합쳐서 한 줄로 만든다
    (블록 안의 순서는 알 수 없으므로 잔액은 블록이 끝난 시점에서만 본다).
    반환 : src, dst, bn, amt   정렬 : src, dst, bn
    """
    sql = """
        SELECT
            from_addr AS src,
            to_addr AS dst,
            block_number AS bn,
            sum(CASE WHEN type == 'delegate' THEN amount ELSE -amount END)::BIGINT AS amt
        FROM resource_tx
        WHERE block_number >= $first_bn AND block_number < $end_bn
            AND success
            AND (type == 'delegate' OR type == 'undelegate')
            AND res_type == 'ENERGY'
        GROUP BY src, dst, bn
        ORDER BY src, dst, bn
    """
    return con.execute(sql, {"first_bn": first_bn, "end_bn": end_bn}).df()

def standing_pairs(balance_at_start: pd.DataFrame, changes: pd.DataFrame) -> pd.DataFrame:
    """창 전체에 걸쳐 위임 잔액이 유지된 (제공자, 수령자) 쌍을 고른다.

    balance_at_start : 창의 첫 블록 직전의 잔액 (src, dst, amt). 0 인 쌍은 없어도 된다.
    changes          : 창 안의 쌍별·블록별 잔액 변화량 (src, dst, bn, amt). 쌍 안에서 bn 순으로 정렬되어 있어야 한다.
    유지된 쌍 = 창 직전 잔액이 0 보다 크고, 창 안 모든 블록의 끝에서 잔액이 0 보다 큰 쌍.
    반환 : src, dst, balance_start, balance_lowest (창 안에서 가장 낮았던 잔액; 변화가 없었으면 balance_start)
    """
    start = balance_at_start.loc[balance_at_start["amt"] > 0].set_index(["src", "dst"])["amt"]

    # 쌍별로 창 안 누적 변화량이 가장 낮았던 값 (변화가 없던 쌍은 여기에 없다)
    running = changes.groupby(["src", "dst"], sort=False)["amt"].cumsum()
    lowest_change = running.groupby([changes["src"], changes["dst"]], sort=False).min()

    lowest = start + lowest_change.reindex(start.index).fillna(0).clip(upper=0).astype(np.int64)
    kept = lowest > 0
    result = pd.DataFrame({"balance_start": start[kept], "balance_lowest": lowest[kept]}).reset_index()
    return result.sort_values(["src", "dst"]).reset_index(drop=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- standing delegation cache ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-i", "--initial", type=str, help="p7 parquet: balance before the first dev window")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    window_no = args.window
    output_path = Path(args.output)
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    conf = read_json(Path(args.config))

    assert check_if_in_dev_window(
        window_no,
        config=conf
    ), f"window_no {window_no} should stay inbound"

    con = get_duckdb_connection(
        db_path=db_path,
        memory_limit="2GB",
        threads=2,
        temp_directory=db_tmp_path
    )

    base_bn = conf["dev_start_window_no"] * conf["window_block_size"]
    start = window_no * conf["window_block_size"]
    end = (window_no + 1) * conf["window_block_size"]
    print(f"[stage_0] Standing delegations over {start} ~ {end} (balance carried from {base_bn})")

    # 창 직전 잔액 = 기준 블록 직전 잔액 + 기준 블록부터 창 시작까지의 변화량
    initial = pd.read_parquet(args.initial, engine="pyarrow")
    since_base = balance_change(con, first_bn=base_bn, end_bn=start)
    at_start = pd.concat([initial, since_base]).groupby(["src", "dst"], as_index=False)["amt"].sum()
    assert (at_start["amt"] >= 0).all(), "창 직전 잔액이 음수인 쌍이 있다"

    changes = balance_change_by_block(con, first_bn=start, end_bn=end)
    standing_pairs(at_start, changes).to_parquet(path=output_path, compression="zstd", engine="pyarrow")
