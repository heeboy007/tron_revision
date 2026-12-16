import os
import json
from pathlib import Path
from dotenv import load_dotenv

from src.util.base_path import create_dir, MAIN_DATA_PATH

load_dotenv()

#this is a script for easy altering, and should not should be part of the config.
#dataset may change, even simply moved during the project.
#so don't directly include absolute data paths, as config.

DUCKDB_PATH = Path(os.getenv("STAGE_A_DUCKDB_PATH"))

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
    for i, stage_name in enumerate(STAGE):
        create_dir(MAIN_DATA_PATH / "pipeline" / f"stage_{i}_{stage_name}")

    alterable_config = {
        "base": str(MAIN_DATA_PATH.absolute()),
        "pipeline": str((MAIN_DATA_PATH / "pipeline").absolute()),
        "st0_duckdb": str(DUCKDB_PATH.absolute()),
        "st0_duckdb_tmp": str((MAIN_DATA_PATH / "temp").absolute()),
        "st0_mendeley_label": str((MAIN_DATA_PATH / "mendeley_judicial_labels_v3").absolute()),
    }

    with open(MAIN_DATA_PATH / "pipeline" / "stage_0_dataset" / "common_alterable_config.json", "w") as f:
        json.dump(alterable_config, f, indent=4)

if __name__ == '__main__':
    generate_alterable_config()