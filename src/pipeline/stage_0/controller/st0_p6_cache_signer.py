import argparse
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window

def signer_relations(con, first_bn: int, end_bn: int) -> pd.DataFrame:
    """[first_bn, end_bn) 안에서 제공자가 보낸 성공한 delegate / undelegate (ENERGY, BANDWIDTH 모두) 의 서명 관계.

    서명자가 한 명인 트랜잭션은 resource_tx.signer_id 에, 여럿인 트랜잭션은 resource_tx_multisig 에 전부 있다.
    반환 : provider, signer, n_tx (그 서명자가 그 제공자의 트랜잭션에 서명한 횟수)
    """
    sql = """
        WITH tx AS (
            SELECT tx_id, block_number, from_addr AS provider, signer_id, n_signers
            FROM resource_tx
            WHERE block_number >= $first_bn AND block_number < $end_bn
                AND success
                AND (type == 'delegate' OR type == 'undelegate')
        ),
        signed AS (
            SELECT provider, signer_id AS signer FROM tx WHERE n_signers = 1
            UNION ALL
            SELECT tx.provider, m.signer_id AS signer
            FROM tx JOIN resource_tx_multisig m USING (tx_id, block_number)
            WHERE tx.n_signers > 1
        )
        SELECT provider, signer, count(*) AS n_tx
        FROM signed GROUP BY provider, signer ORDER BY provider, signer
    """
    return con.execute(sql, {"first_bn": first_bn, "end_bn": end_bn}).df()

def window_delegation_counts(con, start_bn: int, end_bn: int) -> pd.DataFrame:
    """창 [start_bn, end_bn) 안의 성공한 ENERGY delegate 건수. 반환 : provider, n_delegations"""
    sql = """
        SELECT from_addr AS provider, count(*) AS n_delegations
        FROM resource_tx
        WHERE block_number >= $start_bn AND block_number < $end_bn
            AND success AND type == 'delegate' AND res_type == 'ENERGY'
        GROUP BY provider ORDER BY provider
    """
    return con.execute(sql, {"start_bn": start_bn, "end_bn": end_bn}).df()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- signer relation cache ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-o", "--output", type=str, help="output parquet: provider-signer relations (warm-up start ~ window end)")
    parser.add_argument("-n", "--counts", type=str, help="output parquet: delegations per provider inside the window")
    args = parser.parse_args()

    window_no = args.window
    output_path = Path(args.output)
    counts_path = Path(args.counts)

    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    conf = read_json(Path(args.config))

    assert check_if_in_dev_window(
        window_no,
        config=conf
    ), f"window_no {window_no}, {conf} should stay inbound"

    con = get_duckdb_connection(
        db_path=db_path,
        memory_limit="2GB",
        threads=2,
        temp_directory=db_tmp_path
    )

    start = window_no * conf["window_block_size"]
    end = (window_no + 1) * conf["window_block_size"]
    first = start - conf["warmup_window_block_size"]
    print(f"[stage_0] Signer relations {first} ~ {end}, delegation counts {start} ~ {end}")

    signer_relations(con, first_bn=first, end_bn=end).to_parquet(path=output_path, compression="zstd", engine="pyarrow")
    window_delegation_counts(con, start_bn=start, end_bn=end).to_parquet(path=counts_path, compression="zstd", engine="pyarrow")
