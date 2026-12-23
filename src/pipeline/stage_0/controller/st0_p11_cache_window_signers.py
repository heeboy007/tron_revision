import argparse
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window

def window_signers(con, start_bn: int, end_bn: int) -> pd.DataFrame:
    """창 [start_bn, end_bn) 에서, 계정이 낸 거래에 그 계정이 아닌 key 가 서명한 관계를 모은다.

    layer = 'usdt'       : USDT 컨트랙트를 직접 부른 거래 (view usdt_signer; 거래를 낸 계정은 owner)
    layer = 'delegation' : 성공한 delegate / undelegate (ENERGY, BANDWIDTH 모두; p6 과 같은 거래). 거래를 낸 계정은 provider
    반환 : layer, account (거래를 낸 계정), signer (서명한 key 의 계정),
           n_tx (그 key 가 그 계정의 거래에 서명한 횟수), n_tx_sole (그 가운데 그 key 혼자 서명한 거래)
    자기 key 로 서명한 것은 넣지 않는다. 여럿이 서명한 거래는 서명자마다 한 줄이다.
    """
    sql = """
        WITH delegation_tx AS (
            SELECT tx_id, block_number, from_addr AS account, signer_id, n_signers
            FROM resource_tx
            WHERE block_number >= $start_bn AND block_number < $end_bn
                AND success
                AND (type == 'delegate' OR type == 'undelegate')
        ),
        signed AS (
            SELECT 'usdt' AS layer, owner AS account, signer_id AS signer, n_signers
            FROM usdt_signer
            WHERE block_number >= $start_bn AND block_number < $end_bn
            UNION ALL
            SELECT 'delegation', account, signer_id, n_signers FROM delegation_tx WHERE n_signers = 1
            UNION ALL
            SELECT 'delegation', tx.account, m.signer_id, tx.n_signers
            FROM delegation_tx tx JOIN resource_tx_multisig m USING (tx_id, block_number)
            WHERE tx.n_signers > 1
        )
        SELECT layer, account, signer, count(*) AS n_tx, count(*) FILTER (WHERE n_signers = 1) AS n_tx_sole
        FROM signed
        WHERE signer <> account
        GROUP BY layer, account, signer ORDER BY layer, account, signer
    """
    return con.execute(sql, {"start_bn": start_bn, "end_bn": end_bn}).df()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- signers of one window: USDT calls and delegations signed by another account's key ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-o", "--output", type=str, help="output parquet: layer, account, signer, n_tx, n_tx_sole")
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
    has_view = con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = 'usdt_signer'").fetchone()[0] == 1
    assert has_view, "view usdt_signer 가 없다 (저장소에 usdt_signer 폴더를 두고 src/store/views.py 를 다시 돌린다)"

    start = window_no * conf["window_block_size"]
    end = (window_no + 1) * conf["window_block_size"]
    print(f"[stage_0] Signers of {start} ~ {end}")

    signers = window_signers(con, start_bn=start, end_bn=end)
    assert (signers["layer"] == "usdt").any(), f"창 {window_no} 의 서명자가 usdt_signer 에 없다 (extract_usdt_signers.py 로 그 창을 먼저 뽑는다)"
    signers.to_parquet(path=output_path, compression="zstd", engine="pyarrow")
