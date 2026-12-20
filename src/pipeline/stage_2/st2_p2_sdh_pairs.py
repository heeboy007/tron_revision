import argparse
import json
import pandas as pd
from pathlib import Path

from src.util.base_path import create_dir
from src.pipeline.stage_2.st2_p1_rdh_pairs import at_least

def assemble_sdh_pairs(
        standing: pd.DataFrame,
        menuness: pd.DataFrame,
        flashness: pd.DataFrame,
        controller: pd.DataFrame,
        mu_0, phi_0, c
    ) -> pd.DataFrame:
    """유지된 위임 쌍에 배타성 조건과 제공자 필터 세 개를 적용한다.

    standing   : p8 (src = 제공자, dst = 수령자). 창 전체에 걸쳐 잔액이 유지된 쌍.
    배타성     : 제공자가 유지하는 수령자가 이 수령자 하나이고(n_recipients == 1),
                 수령자를 유지하는 제공자가 이 제공자 하나(n_providers == 1).
    필터       : RDH 와 같다 (mu >= mu_0, phi >= phi_0, size >= c 인 제공자 제외).
    반환 : 유지된 쌍 전부 (src, dst, n_recipients, n_providers, exclusive, mu, phi, size, is_menu, is_flash, is_fleet, kept)
           kept = 배타적이고 세 필터 어디에도 걸리지 않은 쌍
    """
    pairs = standing[["src", "dst"]].reset_index(drop=True)
    pairs["n_recipients"] = pairs.groupby("src")["dst"].transform("size")
    pairs["n_providers"] = pairs.groupby("dst")["src"].transform("size")
    pairs["exclusive"] = (pairs["n_recipients"] == 1) & (pairs["n_providers"] == 1)

    pairs["mu"] = pairs["src"].map(menuness.set_index("src")["mu"])
    pairs["phi"] = pairs["src"].map(flashness.set_index("src")["phi"])
    pairs["size"] = pairs["src"].map(controller.set_index("provider")["size"])

    pairs["is_menu"] = at_least(pairs["mu"], mu_0)
    pairs["is_flash"] = at_least(pairs["phi"], phi_0)
    pairs["is_fleet"] = at_least(pairs["size"], c)
    pairs["kept"] = pairs["exclusive"] & ~(pairs["is_menu"] | pairs["is_flash"] | pairs["is_fleet"])
    return pairs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- stage 2: SDH pairs (standing delegation + exclusivity + provider filters) ---")
    parser.add_argument("--standing", type=Path, help="p8 parquet: standing delegation pairs")
    parser.add_argument("--menu", type=Path, help="e2 parquet: menuness by provider")
    parser.add_argument("--menu-summary", type=Path, help="e2 json: mu_0")
    parser.add_argument("--flash", type=Path, help="e3 parquet: flashness by provider")
    parser.add_argument("--flash-summary", type=Path, help="e3 json: phi_0")
    parser.add_argument("--controller", type=Path, help="e5 parquet: size by provider")
    parser.add_argument("--controller-summary", type=Path, help="e5 json: c")
    parser.add_argument("-o", "--output", type=Path, help="output parquet: standing pairs with flags")
    parser.add_argument("-s", "--summary", type=Path, help="output json: counts")
    args = parser.parse_args()

    def read_json(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    mu_0 = read_json(args.menu_summary)["mu_0"]
    phi_0 = read_json(args.flash_summary)["phi_0"]
    c = read_json(args.controller_summary)["c"]

    result = assemble_sdh_pairs(
        standing=pd.read_parquet(args.standing, engine="pyarrow"),
        menuness=pd.read_parquet(args.menu, engine="pyarrow"),
        flashness=pd.read_parquet(args.flash, engine="pyarrow"),
        controller=pd.read_parquet(args.controller, engine="pyarrow"),
        mu_0=mu_0, phi_0=phi_0, c=c,
    )

    exclusive = result[result["exclusive"]]
    kept = result[result["kept"]]
    summary = {
        "mu_0": mu_0, "phi_0": phi_0, "c": c,
        "n_standing_pairs": len(result),
        "n_exclusive_pairs": len(exclusive),
        "n_menu": int(exclusive["is_menu"].sum()),
        "n_flash": int(exclusive["is_flash"].sum()),
        "n_fleet": int(exclusive["is_fleet"].sum()),
        "n_kept_pairs": len(kept),
        "n_without_mu": int(exclusive["mu"].isna().sum()),
        "n_without_size": int(exclusive["size"].isna().sum()),
    }

    create_dir(args.output.parent)
    result.to_parquet(path=args.output, compression="zstd", engine="pyarrow")
    with open(args.summary, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=4)
    print(json.dumps(summary, indent=4))
