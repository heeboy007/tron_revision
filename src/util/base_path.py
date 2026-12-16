import os
from pathlib import Path

this_script_path = os.path.realpath(__file__)
MAIN_DATA_PATH = (Path(this_script_path) / '..' / '..' / '..' / 'data').resolve()

def create_dir(directory):
    try:
        if not os.path.exists(directory):
            os.makedirs(directory)
    except OSError:
        print ('Error: Creating directory. ' +  directory)