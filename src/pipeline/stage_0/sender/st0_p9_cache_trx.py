import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window

def cache_trx_transfers(
        window_no,
        con,
        window_size: int = 200_000
    ):
    """창 [window_no * window_size, (window_no + 1) * window_size) 의 TRX 이체를 가져온다 (p3 의 TRX 판).

    trx_tx 는 성공한 TransferContract 만 담고 있다. 자기 자신에게 보낸 것은 제외한다.
    반환 : src (송신자), dst (수취인), bn (블록)  -- (src, bn) 순으로 정렬
    """
    assert con is not None

    start = window_no * window_size
    end = (window_no + 1) * window_size

    print(f"[stage_0] TRX transfers of {start} ~ {end}")

    sql = """
        SELECT
            from_addr AS src,
            to_addr AS dst,
            block_number AS bn
        FROM trx_tx
        WHERE block_number >= $start AND block_number < $end
            AND from_addr <> to_addr
        ORDER BY src, bn
    """
    cols = con.execute(sql, {"start": start, "end": end}).fetchnumpy()
    return pd.DataFrame({c: np.asarray(cols[c]) for c in ("src", "dst", "bn")})

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- TRX transfer cache ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    window_no = args.window
    output_path = Path(args.output)
    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    assert "st0_trx_duckdb" in alterable_conf, "STAGE_0_TRX_PATH 가 .env 에 없다 (alterable_config 를 다시 만든다)"
    conf = read_json(Path(args.config))

    assert check_if_in_dev_window(window_no, config=conf), f"window_no {window_no} should stay inbound"

    con = get_duckdb_connection(
        db_path=Path(alterable_conf["st0_trx_duckdb"]),
        memory_limit="4GB",
        threads=2,
        temp_directory=Path(alterable_conf["st0_duckdb_tmp"])
    )

    transfers = cache_trx_transfers(window_no, con, window_size=conf["window_block_size"])
    assert len(transfers) > 0, f"창 {window_no} 의 TRX 이체가 trx_tx 에 없다 (to_ids.py 로 그 창을 먼저 만든다)"
    transfers.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
