import argparse
import json
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir

def at_least(values: pd.Series, threshold) -> pd.Series:
    """values >= threshold. 값이 없거나(NaN) 문턱값이 없으면(None) False: 판정할 수 없는 제공자는 걸러내지 않는다."""
    if threshold is None:
        return pd.Series(False, index=values.index)
    return (values >= threshold).fillna(False)

def assemble_rdh_pairs(
        pairs: pd.DataFrame,
        menuness: pd.DataFrame,
        flashness: pd.DataFrame,
        controller: pd.DataFrame,
        mu_0, phi_0, c
    ) -> pd.DataFrame:
    """병합 쌍에 제공자 필터 세 개를 적용한다.

    pairs      : e4 (src = 제공자, dst = 수령자, chi, merged). merged 인 쌍만 쓴다.
    menuness   : e2 (src, mu)        -> mu  >= mu_0  인 제공자는 메뉴 판매자
    flashness  : e3 (src, phi)       -> phi >= phi_0 인 제공자는 flash 판매자
    controller : e5 (provider, size) -> size >= c    인 제공자는 함대 소속
    반환 : 병합 쌍 전부 (src, dst, n_delegations, chi, mu, phi, size, is_menu, is_flash, is_fleet, kept)
           kept = 세 필터 어디에도 걸리지 않은 쌍
    """
    merged = pairs.loc[pairs["merged"], ["src", "dst", "n_delegations", "chi"]].reset_index(drop=True)

    mu = menuness.set_index("src")["mu"]
    phi = flashness.set_index("src")["phi"]
    size = controller.set_index("provider")["size"]

    merged["mu"] = merged["src"].map(mu)
    merged["phi"] = merged["src"].map(phi)
    merged["size"] = merged["src"].map(size)

    merged["is_menu"] = at_least(merged["mu"], mu_0)
    merged["is_flash"] = at_least(merged["phi"], phi_0)
    merged["is_fleet"] = at_least(merged["size"], c)
    merged["kept"] = ~(merged["is_menu"] | merged["is_flash"] | merged["is_fleet"])
    return merged


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- stage 2: RDH pairs (merge rule + provider filters) ---")
    parser.add_argument("--pairs", type=Path, help="e4 parquet: chi by pair (main bucket width)")
    parser.add_argument("--menu", type=Path, help="e2 parquet: menuness by provider")
    parser.add_argument("--menu-summary", type=Path, help="e2 json: mu_0")
    parser.add_argument("--flash", type=Path, help="e3 parquet: flashness by provider")
    parser.add_argument("--flash-summary", type=Path, help="e3 json: phi_0")
    parser.add_argument("--controller", type=Path, help="e5 parquet: size by provider")
    parser.add_argument("--controller-summary", type=Path, help="e5 json: c")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: merged pairs with filter flags")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts by filter")
    args = parser.parse_args()

    def read_json(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    mu_0 = read_json(args.menu_summary)["mu_0"]
    phi_0 = read_json(args.flash_summary)["phi_0"]
    c = read_json(args.controller_summary)["c"]

    result = assemble_rdh_pairs(
        pairs=pd.read_parquet(args.pairs, engine="pyarrow"),
        menuness=pd.read_parquet(args.menu, engine="pyarrow"),
        flashness=pd.read_parquet(args.flash, engine="pyarrow"),
        controller=pd.read_parquet(args.controller, engine="pyarrow"),
        mu_0=mu_0, phi_0=phi_0, c=c,
    )

    kept = result[result["kept"]]
    summary = {
        "mu_0": mu_0, "phi_0": phi_0, "c": c,
        "n_merged_pairs": len(result),
        "n_menu": int(result["is_menu"].sum()),
        "n_flash": int(result["is_flash"].sum()),
        "n_fleet": int(result["is_fleet"].sum()),
        "n_only_menu": int((result["is_menu"] & ~result["is_flash"] & ~result["is_fleet"]).sum()),
        "n_only_flash": int((~result["is_menu"] & result["is_flash"] & ~result["is_fleet"]).sum()),
        "n_only_fleet": int((~result["is_menu"] & ~result["is_flash"] & result["is_fleet"]).sum()),
        "n_kept_pairs": len(kept),
        "n_kept_providers": int(kept["src"].nunique()),
        "n_kept_recipients": int(kept["dst"].nunique()),
        "n_without_mu": int(result["mu"].isna().sum()),
        "n_without_size": int(result["size"].isna().sum()),
    }

    create_dir(args.output.parent)
    result.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
