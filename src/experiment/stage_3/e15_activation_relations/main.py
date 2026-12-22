import argparse
import json
import numpy as np
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir

"""e12 의 쌍 표에 활성화 관계를 붙인다: provider 와 recipient 가운데 한쪽이 다른 쪽을 활성화했는가, 같은 계정이 둘을 활성화했는가.

활성화 = 계정에 처음 TRX (또는 TRC-10) 를 보내거나 계정 생성 거래를 내서 그 계정을 체인에 올린 것. 그렇게 한 계정이 활성화 주체다
(src/store/collect/activation/build.py 의 표). 관찰 창의 끝보다 뒤에 일어난 활성화는 쓰지 않는다.

같은 활성화 주체에는 상한을 두지 않는다. 활성화 주체가 활성화한 계정의 수는 우리가 조회한 주소들 안에서만 알 수 있어서
(그 계정이 체인 전체에서 활성화한 수가 아니다) 상한을 세울 값이 없기 때문이다. 대신 대조 쌍에서 같은 것을 세어 나란히 둔다.
"""

def activation_relations(provider: np.ndarray, recipient: np.ndarray, activation: pd.DataFrame, end_block: int) -> pd.DataFrame:
    """쌍마다 활성화 관계를 잰다.

    activation : account, activator, block, status (build.py 의 표)
    end_block  : 이 블록 이전의 활성화만 쓴다
    반환 (쌍과 같은 순서)
      provider_looked_up, recipient_looked_up : 그 주소를 조회했는가 (표에 있는가)
      provider_activator, recipient_activator : 활성화 주체 (모르면 -1: 조회하지 않았거나, 찾지 못했거나, end_block 이후)
      provider_activated_recipient, recipient_activated_provider
      same_activator          : 둘의 활성화 주체가 같다 (둘 다 알 때만)
      activation_direct       : 한쪽이 다른 쪽을 활성화했다
    """
    looked_up = set(activation["account"].tolist())
    known = activation[(activation["status"] == "ok") & (activation["block"] < end_block)]
    activator_of = pd.Series(known["activator"].to_numpy(np.int64), index=known["account"].to_numpy(np.int64))
    provider_activator = activator_of.reindex(provider).fillna(-1).to_numpy(np.int64)
    recipient_activator = activator_of.reindex(recipient).fillna(-1).to_numpy(np.int64)

    table = pd.DataFrame({
        "provider_looked_up": np.fromiter((a in looked_up for a in provider), bool, len(provider)),
        "recipient_looked_up": np.fromiter((a in looked_up for a in recipient), bool, len(recipient)),
        "provider_activator": provider_activator,
        "recipient_activator": recipient_activator,
        "provider_activated_recipient": recipient_activator == provider,
        "recipient_activated_provider": provider_activator == recipient,
        "same_activator": (provider_activator >= 0) & (provider_activator == recipient_activator),
    })
    table["activation_direct"] = table["provider_activated_recipient"] | table["recipient_activated_provider"]
    return table

def count(part: pd.DataFrame) -> dict:
    return {"n": int(len(part)),
            "n_both_looked_up": int((part["provider_looked_up"] & part["recipient_looked_up"]).sum()),
            "n_recipient_activator_known": int((part["recipient_activator"] >= 0).sum()),
            "n_provider_activator_known": int((part["provider_activator"] >= 0).sum()),
            "n_provider_activated_recipient": int(part["provider_activated_recipient"].sum()),
            "n_recipient_activated_provider": int(part["recipient_activated_provider"].sum()),
            "n_activation_direct": int(part["activation_direct"].sum()),
            "n_same_activator": int(part["same_activator"].sum())}

def summarize(table: pd.DataFrame) -> dict:
    """kind 별로, 그리고 두 걸음 안 / 밖으로 나눠 센다."""
    result = {}
    for kind, part in table.groupby("kind"):
        result[kind] = {"all": count(part), "within_two_hops": count(part[part["within_two_hops"]]), "not_within_two_hops": count(part[~part["within_two_hops"]])}
    return result

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- activation relations of the pairs of e12 ---")
    parser.add_argument("--pairs", type=Path, help="e12 parquet of the window (every row is kept)")
    parser.add_argument("--activation", type=Path, help="activation table made by src/store/collect/activation/build.py")
    parser.add_argument("--window", type=int, help="observed window number")
    parser.add_argument("--window-size", type=int, default=200_000, help="blocks per window")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: the rows of e12 (kind, case, provider, recipient, within_two_hops) with the new columns")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    pairs = pd.read_parquet(args.pairs, columns=["kind", "case", "provider", "recipient", "within_two_hops"], engine="pyarrow")
    activation = pd.read_parquet(args.activation, engine="pyarrow")
    relations = activation_relations(pairs["provider"].to_numpy(np.int64), pairs["recipient"].to_numpy(np.int64), activation,
                                     end_block=(args.window + 1) * args.window_size)
    table = pd.concat([pairs, relations], axis=1)
    summary = {"window": args.window, **summarize(table)}

    create_dir(args.output.parent)
    table.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
