"""원고가 읽는 식별자 매크로 파일(paper/identifiers.tex)을 만든다: 저장소 주소와 Zenodo DOI 셋.

DOI 는 .env 의 DOI_1 (코드), DOI_2a (복제 데이터), DOI_2b (주소 대응표)에서, 저장소 주소는 git 의 origin 에서 읽는다.
값이 없는 것은 원고에 [PENDING: ...] 로 찍힌다.
.env 에 DOI 가 하나도 없고 파일이 이미 있으면 그대로 둔다 (.env 없이 저장소만 받은 사람이 조판할 때).
"""
import argparse
import os
import subprocess
from pathlib import Path

DOIS = [("CodeDOI", "DOI_1", "code DOI"), ("DataDOI", "DOI_2a", "data DOI"), ("MappingDOI", "DOI_2b", "mapping DOI")]


def read_env(keys: list) -> dict:
    """환경 변수에서, 없으면 저장소의 .env 에서 keys 의 값만 읽는다."""
    values = {key: os.getenv(key) for key in keys}
    env_file = Path(".env")
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in keys and not values[key.strip()]:
                values[key.strip()] = value.strip().strip('"').strip("'") or None
    return values


def repository_url():
    try:
        url = subprocess.run(["git", "config", "--get", "remote.origin.url"], capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return url.removesuffix(".git") or None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="--- paper: identifiers.tex (repository URL and DOIs) ---")
    parser.add_argument("-o", "--output", type=Path, help="output tex file")
    args = parser.parse_args()

    values = read_env([key for _, key, _ in DOIS])
    if not any(values.values()) and args.output.exists():
        print(f"no DOI in the environment: {args.output} is left as it is")
        raise SystemExit(0)

    url = repository_url()
    lines = ["% src/paper/make_identifiers.py 가 만든다. 손으로 고치지 않는다."]
    lines.append(r"\newcommand{\RepositoryURL}{" + (r"\url{" + url + "}" if url else r"\pending{repository URL}") + "}")
    for macro, key, label in DOIS:
        doi = values[key]
        lines.append(rf"\newcommand{{\{macro}}}{{" + (r"\url{https://doi.org/" + doi + "}" if doi else rf"\pending{{{label}}}") + "}")
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[1:]))
