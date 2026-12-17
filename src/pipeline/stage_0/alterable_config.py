import os
import json
from pathlib import Path
from dotenv import load_dotenv

from src.util.base_path import create_dir, ROOT_PATH

load_dotenv()

#this is a script for easy altering, and should not should be part of the config.
#dataset may change, even simply moved during the project.
#so don't directly include absolute data paths, as config.

DUCKDB_PATH = Path(os.getenv("STAGE_0_DUCKDB_PATH"))

# don't touch it, we're making enough stages for the future too
STAGE = [
    "dataset",
    "rdh_thresholds",
    "rdh_f3", 
    "lp_features",
    "lp_model_devlopement",
    "lp_model_validation",
    "lp_model_test"
]

def generate_alterable_config():
    #generate config and data output dir
    for i, stage_name in enumerate(STAGE):
        create_dir(ROOT_PATH / "configs" / f"stage_{i}_{stage_name}")
        create_dir(ROOT_PATH / "data" / "pipeline" / f"stage_{i}_{stage_name}")

    alterable_config = {
        "base": str(ROOT_PATH.absolute()),
        "pipeline": str((ROOT_PATH / "data" / "pipeline").absolute()),
        "st0_duckdb": str(DUCKDB_PATH.absolute()),
        "st0_duckdb_tmp": str((ROOT_PATH / "data" / "temp").absolute()),
        "st0_mendeley_label": str((ROOT_PATH / "data" / "mendeley_judicial_labels_v3").absolute()),
    }

    with open(ROOT_PATH / "configs" / "stage_0_dataset" / "common_alterable_config.json", "w") as f:
        json.dump(alterable_config, f, indent=4)

if __name__ == '__main__':
    generate_alterable_config()