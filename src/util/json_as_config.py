import json
import os

from src.util.base_path import MAIN_DATA_PATH

def read_json(file):
    with open(MAIN_DATA_PATH / file, "r", encoding="utf-8") as f:
        conf = json.load(f)

    return conf