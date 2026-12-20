import numpy as np
import pandas as pd

def filtered_delegation(con, 
        warmup_start: int, warmup_end: int, 
        group_start: int, group_end: int,
        cutoff: int) -> dict[str, np.ndarray]:
    """
    [warmup_start, warmup_end) 의 del / undel 전체를 가져와,
    [group_start, group_end) 안의 del 조합(src, dst, amount)가 한번이라도 있었던 경우의 del / undel만으로 필터링한다.
    모든 범위는 시작 블록을 포함하고 끝 블록을 포함하지 않는다 (끝 = 다음 창의 첫 블록).
    다만 warmup구간이 group구간을 포함하게 쓰는 것이 맞고, del의 경우에는 한번더 cutoff로 잘린다 (bn >= cutoff 인 del 은 버린다).
    FIFO에 넣어서 페어링 할건데 굳이 이후의 delegation은 필요 없이 자르고 닫는 undelegation만을 남긴다고 생각하면 된다.
    """
    assert warmup_start <= group_start
    assert group_end <= warmup_end
    assert cutoff <= warmup_end

    sql = """
        WITH 
        ev AS (
            SELECT 
                from_addr AS src, 
                to_addr AS dst, 
                amount AS amt, 
                block_number AS bn, 
                time, 
                tx_id,
                CASE WHEN type == 'delegate' THEN 1 ELSE -1 END::TINYINT AS is_d
            FROM resource_tx
            WHERE block_number >= $warmup_start AND block_number < $warmup_end
                AND success
                AND (type == 'delegate' OR type == 'undelegate') 
                AND res_type == 'ENERGY'
        ), 
        groups AS (
            SELECT DISTINCT src, dst, amt FROM ev WHERE is_d = 1 AND bn >= $group_start AND bn < $group_end
        ) -- ever was a delegation in [group_start, group_end] in the first place?
        SELECT src, dst, amt, bn, is_d
        FROM ev SEMI JOIN groups USING (src, dst, amt)
        WHERE NOT (is_d = 1 AND bn >= $cutoff)
        ORDER BY src, dst, amt, bn, time, tx_id
    """
    # .df()는 DuckDB 결과와 pandas 사본이 동시에 생기므로 numpy로 바로!
    cols = con.execute(sql, {
        "group_start": group_start, 
        "group_end": group_end, 
        "warmup_start": warmup_start, 
        "warmup_end": warmup_end, 
        "cutoff": cutoff
    }).fetchnumpy()
    ev = {c: np.asarray(cols[c]) for c in ("src", "dst", "amt", "bn", "is_d")}
    return ev
