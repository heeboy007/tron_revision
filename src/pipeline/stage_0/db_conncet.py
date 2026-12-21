import os
import atexit
import shutil
import duckdb
from pathlib import Path

def get_duckdb_connection(db_path, memory_limit: str = "8GB", threads: int = 4, temp_directory=None):
    """
    Read-only DuckDB connection. 
    Spill files go to a per-process subfolder (pid_<pid>) of temp_directory, or of the environment variable RDH_DUCKDB_TEMP_DIR when the
    argument is not given (DuckDB default otherwise: <db>.tmp next to the database file, shared by every process).
    """
    con = duckdb.connect(str(Path(db_path).expanduser()), read_only=True)
    con.execute(f"SET memory_limit='{memory_limit}'")
    con.execute(f"SET threads={int(threads)}")
    tmp = temp_directory or os.environ.get("RDH_DUCKDB_TEMP_DIR")
    if tmp:
        # 프로세스마다 자기 하위 폴더를 쓴다. 여러 프로세스가 한 폴더에 spill 하면 임시 파일 이름이 겹쳐
        # 서로의 데이터를 덮어쓰고, 질의가 틀린 값을 돌려주거나 IO 오류로 죽는다.
        own = Path(tmp) / f"pid_{os.getpid()}"
        own.mkdir(parents=True, exist_ok=True)
        atexit.register(shutil.rmtree, own, ignore_errors=True)
        con.execute(f"SET temp_directory = '{own}'")
    return con

