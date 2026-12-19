import argparse
import json
import math
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.otsu import otsu_split

def payee_in_degree(df: pd.DataFrame) -> pd.DataFrame:
    """수취인별 진입 차수 = 그 수취인에게 USDT 를 보낸 서로 다른 송신자 수.

    df : p3 캐시 (src, dst, bn). 반환 : dst, degree
    """
    senders_per_payee = df.groupby("dst")["src"].nunique()
    return senders_per_payee.rename("degree").reset_index()


def select_degree_cap(degree: np.ndarray) -> dict:
    """차수 상한을 정한다. '차수 <= 상한' 인 노드만 공유 대상으로 쓴다. (H, H_S 공용)

    차수가 d 인 노드는 자기를 공유하는 쌍을 d(d-1)/2 개 만든다. 그 쌍 수를 가중치로 해서
    log(차수) 가 두 집단으로 갈리는 자리를 찾는다: 쌍이 몰려 있는 큰 노드들과 나머지.
    차수 1 인 노드는 쌍을 만들지 않으므로(가중치 0) 계산에 들어가지 않는다.
    가를 수 없으면(쌍을 만드는 차수가 한 가지뿐이면) 상한은 None.
    """
    degree = np.asarray(degree, dtype=np.int64)
    n_pairs = degree * (degree - 1) / 2.0

    if len(np.unique(degree[n_pairs > 0])) < 2:
        return {"cap": None, "lower": None, "upper": None, "separability": None,
                "n_nodes": len(degree), "n_above_cap": None, "pair_share_above_cap": None}

    split = otsu_split(split_by=degree, y=np.log(degree), weights=n_pairs)

    # "차수 <= 상한" 이 같은 분할을 주는 정수 상한은 lower ... upper-1. 그 구간의 기하평균을 쓴다.
    smallest, largest = split["lower"], split["upper"] - 1
    cap = math.sqrt(smallest * largest)

    above = degree > cap
    return {
        "cap": cap,
        "lower": split["lower"],
        "upper": split["upper"],
        "separability": split["separability"],
        "n_nodes": len(degree),
        "n_above_cap": int(above.sum()),
        "pair_share_above_cap": float(n_pairs[above].sum() / n_pairs.sum()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e6: payee in-degree cap H ---")
    parser.add_argument("-d", "--data", type=Path, help="p3 parquet (src, dst, bn) of the window")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: in-degree by payee")
    parser.add_argument("-s", "--summary", type=Path, help="output json: H and records")
    args = parser.parse_args()

    df = pd.read_parquet(args.data, columns=["src", "dst"], engine="pyarrow")

    table = payee_in_degree(df)
    result = select_degree_cap(table["degree"].to_numpy())

    summary = {"H": result.pop("cap"), **result, "n_transfers": len(df)}

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(summary)