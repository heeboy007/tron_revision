import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window

COLUMNS = ("src", "dst", "n", "amount_sum", "amount_max", "first_bn", "last_bn")

def cache_trx_edge_amounts(
        window_no,
        con,
        window_size: int = 200_000
    ):
    """창 [window_no * window_size, (window_no + 1) * window_size) 의 TRX 이체를 (송신자, 수취인) 별로 합친다.

    p9 와 같은 조건이다: trx_tx 는 성공한 TransferContract 만 담고 있다. 자기 자신에게 보낸 것은 제외.
    금액 단위는 trx_tx.amount 그대로 (sun = TRX 의 10^-6).
    반환 : src (송신자), dst (수취인), n (건수), amount_sum (금액 합), amount_max (가장 큰 한 건),
           first_bn, last_bn (첫·마지막 블록)  -- (src, dst) 순으로 정렬
    """
    assert con is not None

    start = window_no * window_size
    end = (window_no + 1) * window_size

    print(f"[stage_0] TRX edge amounts of {start} ~ {end}")

    sql = """
        SELECT
            from_addr AS src,
            to_addr AS dst,
            count(*) AS n,
            sum(amount::DOUBLE) AS amount_sum,
            max(amount)::DOUBLE AS amount_max,
            min(block_number) AS first_bn,
            max(block_number) AS last_bn
        FROM trx_tx
        WHERE block_number >= $start AND block_number < $end
            AND from_addr <> to_addr
        GROUP BY from_addr, to_addr
        ORDER BY src, dst
    """
    cols = con.execute(sql, {"start": start, "end": end}).fetchnumpy()
    return pd.DataFrame({c: np.asarray(cols[c]) for c in COLUMNS})

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- TRX transfers per (sender, payee) with amounts ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    window_no = args.window
    output_path = Path(args.output)
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    conf = read_json(Path(args.config))

    assert check_if_in_dev_window(window_no, config=conf), f"window_no {window_no} should stay inbound"

    con = get_duckdb_connection(
        db_path=Path(alterable_conf["st0_duckdb"]),
        memory_limit="4GB",
        threads=2,
        temp_directory=Path(alterable_conf["st0_duckdb_tmp"])
    )

    edges = cache_trx_edge_amounts(window_no, con, window_size=conf["window_block_size"])
    assert len(edges) > 0, f"창 {window_no} 의 TRX 이체가 trx_tx 에 없다 (to_ids.py 로 그 창을 먼저 만든다)"
    edges.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
