import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.util.otsu import otsu_split

def controller_size_by_provider(relations: pd.DataFrame) -> pd.DataFrame:
    """제공자마다 컨트롤러 크기를 구한다.

    relations : p6 캐시 (provider, signer). 서명자가 그 제공자의 위임·회수에 서명한 적이 있다는 관계.
      컨트롤러 키 : 자기 계정이 아닌 제공자에게 서명해 준 적이 있는 서명자
      함대        : 그 키가 서명해 준 (자기 계정이 아닌) 제공자들. 키의 계정 자신도 제공자이면 함께 넣는다
      키의 크기   : 함대의 제공자 수
      제공자 크기 : 그 제공자가 들어 있는 함대들의 크기 중 가장 큰 값. 어느 함대에도 없으면 NaN
    반환 : provider, size  (관찰 구간의 모든 제공자)
    """
    providers = pd.Index(relations["provider"].unique(), name="provider")

    # 남의 계정에 서명해 준 관계만 남기면, 거기 나오는 서명자가 컨트롤러 키다
    for_others = relations.loc[relations["provider"] != relations["signer"], ["provider", "signer"]].drop_duplicates()
    fleet = for_others.rename(columns={"signer": "key"})

    # 키의 계정 자신이 제공자이면 그 계정도 함대에 넣는다
    keys = pd.Index(fleet["key"].unique())
    own = keys[keys.isin(providers)]
    fleet = pd.concat([fleet, pd.DataFrame({"provider": own, "key": own})], ignore_index=True)

    fleet["key_size"] = fleet.groupby("key")["provider"].transform("size")
    size = fleet.groupby("provider")["key_size"].max()
    return size.reindex(providers).rename("size").reset_index()

def select_c(size: np.ndarray) -> dict:
    """컨트롤러 크기 문턱값 c 를 정한다. '크기 >= c' 인 제공자를 제외한다.

    size : 분석 단위(크기가 정의되고 창 안 위임이 1건 이상인 제공자)의 크기. 제공자 하나가 한 표다.
    '크기 < c' 와 '크기 >= c' 로 나눴을 때 log(크기)의 집단 간 분산이 가장 큰 c 를 고른다:
    작은 묶음과 큰 함대가 갈리는 자리.
    같은 분할을 주는 정수 c 가 여럿이면 가장 작은 값을 쓴다. 가를 수 없으면(크기가 한 가지뿐이면) c 는 None.
    """
    size = np.asarray(size, dtype=np.int64)
    if len(np.unique(size)) < 2:
        return {"c": None, "lower": None, "upper": None, "separability": None, "n_providers": len(size), "n_excluded": None}

    split = otsu_split(split_by=size, y=np.log(size))
    c = split["lower"] + 1
    return {
        "c": c,
        "lower": split["lower"],
        "upper": split["upper"],
        "separability": split["separability"],
        "n_providers": len(size),
        "n_excluded": int((size >= c).sum()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- e5: controller size threshold c ---")
    parser.add_argument("-d", "--data", type=Path, help="p6 parquet: provider-signer relations")
    parser.add_argument("-n", "--counts", type=Path, help="p6 parquet: delegations per provider inside the window")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: size by provider")
    parser.add_argument("-s", "--summary", type=Path, help="output json: c and records")
    args = parser.parse_args()

    relations = pd.read_parquet(args.data, columns=["provider", "signer"], engine="pyarrow")
    counts = pd.read_parquet(args.counts, engine="pyarrow")

    table = controller_size_by_provider(relations)
    table = table.merge(counts, on="provider", how="left")
    table["n_delegations"] = table["n_delegations"].fillna(0).astype(np.int64)

    # 분석 단위: 크기가 정의되고 창 안 위임이 1건 이상인 제공자
    table["used_for_threshold"] = table["size"].notna() & (table["n_delegations"] >= 1)
    used = table[table["used_for_threshold"]]
    result = select_c(used["size"].to_numpy())

    # 문턱값은 분석 단위에서 정하지만, 제외는 크기가 정의된 모든 제공자에게 적용한다
    c = result["c"]
    table["excluded"] = (table["size"] >= c) if c is not None else False

    size_counts = used["size"].astype(np.int64).value_counts().sort_index()
    summary = {
        **result,
        "n_providers_observed": len(table),
        "n_providers_with_size": int(table["size"].notna().sum()),
        "n_providers_in_window": int((table["n_delegations"] >= 1).sum()),
        "n_excluded_in_window": int((table["excluded"] & (table["n_delegations"] >= 1)).sum()),
        "delegation_share_excluded": float(table.loc[table["excluded"], "n_delegations"].sum() / max(table["n_delegations"].sum(), 1)),
        "providers_by_size": {int(k): int(v) for k, v in size_counts.items()},
    }

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps({k: v for k, v in summary.items() if k != "providers_by_size"}, indent=4))
