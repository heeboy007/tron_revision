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

    가중치는 관계 1건이 1표다: 차수가 d 인 노드는 관계를 d 개 가지므로 d 표를 받는다.
    즉 "관계 하나를 골랐을 때 그 끝에 있는 노드의 차수" 의 분포에서, log(차수) 가 두 집단으로
    갈리는 자리를 찾는다: 보통의 노드와 허브.
    가를 수 없으면(차수가 한 가지뿐이면) 상한은 None.
    """
    degree = np.asarray(degree, dtype=np.int64)
    n_relations = degree.astype(np.float64)
    n_pairs = degree * (degree - 1) / 2.0              # 그 노드를 공유하는 쌍의 수 (기록용)

    if len(np.unique(degree)) < 2:
        return {"cap": None, "lower": None, "upper": None, "separability": None, "n_nodes": len(degree),
                "n_above_cap": None, "relation_share_above_cap": None, "pair_share_above_cap": None}

    split = otsu_split(split_by=degree, y=np.log(degree), weights=n_relations)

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
        "relation_share_above_cap": float(n_relations[above].sum() / n_relations.sum()),
        "pair_share_above_cap": float(n_pairs[above].sum() / n_pairs.sum()) if n_pairs.sum() > 0 else 0.0,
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