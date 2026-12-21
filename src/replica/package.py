"""복제본(2a)의 parquet 묶음을 Zenodo 에 올릴 수 있는 형태로 싼다.

Zenodo 는 한 기록에 파일 100개까지만 받고 폴더 구조를 보존하지 않으므로, 표별로 몇 개의 tar 로 묶는다.
tar 안의 경로는 '<표 이름>/bn_xxxxxxxxx.parquet' 이라서, 받은 사람이 모든 tar 를 한 폴더에 풀면
extract.py 가 만든 것과 같은 구조가 된다. parquet 가 이미 압축돼 있으므로 tar 는 압축하지 않는다.
"""
import argparse
import hashlib
import shutil
import tarfile
from pathlib import Path

def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(16 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- replica 2a: parquet folders -> a few tar files for Zenodo ---")
    parser.add_argument("-i", "--input", type=Path, help="directory written by extract.py")
    parser.add_argument("--readme", type=Path, default=Path("documents/replica_2a_README.md"))
    parser.add_argument("--files-per-archive", type=int, default=45)
    parser.add_argument("-o", "--output", type=Path, help="directory for the files to upload")
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    written = []
    for table in ["resource_tx", "resource_tx_multisig", "usdt_tx"]:
        files = sorted((args.input / table).glob("*.parquet"))
        assert files, f"{table}: parquet 파일이 없다"
        parts = [files[i:i + args.files_per_archive] for i in range(0, len(files), args.files_per_archive)]
        for number, part in enumerate(parts, start=1):
            name = f"{table}.tar" if len(parts) == 1 else f"{table}_part{number}of{len(parts)}.tar"
            with tarfile.open(args.output / name, "w") as tar:
                for file in part:
                    tar.add(file, arcname=f"{table}/{file.name}")
            written.append(name)
            print(f"{name}: {len(part)} files ({part[0].name} ~ {part[-1].name})", flush=True)

    shutil.copyfile(args.readme, args.output / "README.md")
    with open(args.output / "SHA256SUMS", "w") as f:
        for name in written + ["README.md"]:
            f.write(f"{sha256_of(args.output / name)}  {name}\n")
    total = sum((args.output / name).stat().st_size for name in written)
    print(f"{len(written) + 2} files to upload, {total / 1e9:.1f} GB")
