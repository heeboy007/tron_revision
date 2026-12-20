import argparse
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.json_as_config import read_json

from src.pipeline.stage_0.db_conncet import get_duckdb_connection
from src.pipeline.stage_0.provider.check_window import check_if_in_dev_window

def delegation_events(con, first_bn: int, end_bn: int) -> pd.DataFrame:
    """[first_bn, end_bn) 안의 ENERGY delegate / undelegate 전부 (금액으로 거르지 않는다).

    반환 : src (제공자), dst (수령자), bn, signed_amt (delegate +금액, undelegate -금액, SUN 단위 정수)
    정렬 : src, dst, bn, time, tx_id
    """
    sql = """
        SELECT
            from_addr AS src,
            to_addr AS dst,
            block_number AS bn,
            CASE WHEN type == 'delegate' THEN amount ELSE -amount END AS signed_amt
        FROM resource_tx
        WHERE block_number >= $first_bn AND block_number < $end_bn
            AND success
            AND (type == 'delegate' OR type == 'undelegate')
            AND res_type == 'ENERGY'
        ORDER BY src, dst, bn, time, tx_id
    """
    return con.execute(sql, {"first_bn": first_bn, "end_bn": end_bn}).df()

def balance_intervals(events: pd.DataFrame, last_bn: int) -> pd.DataFrame:
    """(제공자, 수령자) 쌍마다 위임 잔액이 0 보다 큰 구간을 만든다.

    events  : delegation_events 의 반환 (쌍 안에서 시간순으로 정렬되어 있어야 한다)
    last_bn : 관찰 범위의 마지막 블록. 끝까지 잔액이 남은 구간은 여기서 끝나는 것으로 적는다.

    잔액 = 위임 금액 합 - 회수 금액 합.
    관찰 범위 이전부터 있던 잔액은 알 수 없으므로, 누적합이 음수로 내려가면 그만큼이 원래 있었던 것으로 보고
    바닥을 0 으로 맞춘다 (잔액 = 누적합 - min(0, 누적 최솟값)).
    반환 : src, dst, start_bn, end_bn (양 끝 포함), closed (잔액이 0 으로 돌아와 끝난 구간인지)
    """
    if len(events) == 0:
        return pd.DataFrame({"src": [], "dst": [], "start_bn": [], "end_bn": [], "closed": []}).astype(
            {"src": np.int64, "dst": np.int64, "start_bn": np.int64, "end_bn": np.int64, "closed": bool})

    pair = [events["src"], events["dst"]]
    total = events["signed_amt"].groupby(pair, sort=False).cumsum()
    floor = total.groupby(pair, sort=False).cummin().clip(upper=0)
    balance_after = (total - floor).to_numpy()

    # 직전 잔액: 한 칸 밀고, 쌍의 첫 사건에서는 0
    first_of_pair = (events["src"].ne(events["src"].shift()) | events["dst"].ne(events["dst"].shift())).to_numpy()
    balance_before = np.empty_like(balance_after)
    balance_before[0] = 0
    balance_before[1:] = balance_after[:-1]
    balance_before[first_of_pair] = 0

    opens = np.flatnonzero((balance_before == 0) & (balance_after > 0))
    closes = np.flatnonzero((balance_before > 0) & (balance_after == 0))

    # 쌍 안에서 열림과 닫힘은 번갈아 나온다. 열림마다 그 뒤에 처음 나오는 닫힘을 찾고, 같은 쌍의 것일 때만 쓴다.
    pair_no = np.cumsum(first_of_pair) - 1
    close_at = np.searchsorted(closes, opens)
    found = close_at < len(closes)
    close_event = np.append(closes, 0)[close_at]         # 뒤에 닫힘이 없으면 0 번 사건을 가리키지만 found 로 걸러진다
    closed = found & (pair_no[close_event] == pair_no[opens])

    bn = events["bn"].to_numpy()
    return pd.DataFrame({
        "src": events["src"].to_numpy()[opens],
        "dst": events["dst"].to_numpy()[opens],
        "start_bn": bn[opens],
        "end_bn": np.where(closed, bn[close_event], last_bn),
        "closed": closed,
    })

def cache_balance_intervals(
        window_no,
        con,
        window_size: int          = 200_000,
        warmup_window_blocks: int = 403_200
    ):
    """창과 겹치는 스폰서 구간을 쌍별 잔액으로 만든다 (pairing 을 쓰지 않는다).

    warm-up 시작부터 창 끝까지의 delegate / undelegate 로 잔액을 따라가고, 창과 한 블록이라도 겹치는 구간만 남긴다.
    한 수령자에게 여러 제공자의 구간이 겹쳐 있어도 그대로 둔다 (그 동안은 스폰서가 여럿이다).
    반환 : src, dst, start_bn, end_bn, closed
    """
    assert con is not None

    start = window_no * window_size
    end = (window_no + 1) * window_size
    first = start - warmup_window_blocks

    print(f"[stage_0] Balance intervals overlapping {start} ~ {end} (balance from {first})")

    events = delegation_events(con, first_bn=first, end_bn=end)
    intervals = balance_intervals(events, last_bn=end - 1)
    del events

    # 창이 시작하기 전에 끝난 구간은 버린다
    return intervals[intervals["end_bn"] >= start].reset_index(drop=True)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- balance interval cache ---")
    parser.add_argument("-w", "--window", type=int, help="window number")
    parser.add_argument("-c", "--config", type=str, help="frozen config path (p1: window sizes)")
    parser.add_argument("-o", "--output", type=str, help="output path for generated parquet")
    args = parser.parse_args()

    window_no = args.window
    output_path = Path(args.output)
    config_path = Path(args.config)

    create_dir(output_path.parent)

    alterable_conf = read_json("configs/stage_0_dataset/common_alterable_config.json")
    db_path = Path(alterable_conf["st0_duckdb"])
    db_tmp_path = Path(alterable_conf["st0_duckdb_tmp"])

    conf = read_json(config_path)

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

    cache_balance_intervals(
        window_no,
        con,
        window_size=conf["window_block_size"],
        warmup_window_blocks=conf["warmup_window_block_size"]
    ).to_parquet(
        path=output_path,
        compression="zstd",
        engine="pyarrow"
    )
