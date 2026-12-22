# CLAUDE.md

## 작업 규칙

- **용어: delegate–undelegate 매칭은 "FIFO pairing"이라고만 쓴다.** "짝짓기", "짝지어진", "짝 없음" 같은 "짝" 계열 표현과 "R1"은 원고·보고서·대화 어디에도 쓰지 않는다(pairing, pairing된, unpaired 등으로 쓴다). 통계의 짝지은 비교(paired comparison)는 다른 개념이므로 그대로 둔다.

- **몽키패치 금지.** 다른 모듈의 함수·상수·전역(`M.func = lambda ...`, `X.OUT = ...`, `builtins.open` 감싸기 등)을 실행 중에 바꿔치기해서 동작을 바꾸지 않는다. 동작을 바꿔야 하면 그 함수에 인자·설정을 추가하거나, 필요한 로직을 깨끗한 모듈로 옮겨 직접 호출한다. 기존 코드에 있는 몽키패치는 손댈 때 인자 방식으로 고친다.

- **repo 밖에 파일을 남기기 전에 보고하고 멈춘다.** 사용자가 준 .md 지시(예: `paper/peer/prompt_*.md`)를 실행하다가 이 repository(`/Users/mainframe/Workspace/tron_RDH`) 밖에 무언가를 새로 만들거나 남기게 되면(예: `/Users/mainframe/Workspace/Duckdb/rdh_windows/` 아래 캐시·중간 폴더, 샌드박스, 작업·로그 폴더, DB 심볼릭 링크), 실행하기 전에 그 경로를 사용자에게 보고하고 중단한다. 사용자가 위치를 정한 뒤에만 진행한다. 기존 입력을 읽는 것(tron.db read_only, rdh_windows의 기존 입력)은 괜찮다.

- **주소는 정수 address_id로만 다룬다.** base58·hex 주소는 tron.db의 `address_identity`(true_address) 한 곳에만 둔다. 그 밖의 DB 표·parquet·pickle·json·csv·보고서 등 모든 산출물은 address_id를 쓴다(tx_id 해시는 예외).
  - address_id는 이미 익명 정수이므로 다시 가명화하지 않는다(가명 address_identity 표를 따로 만들지 않는다).
  - `address_identity`에 없는 주소가 생기면 tron.db `address_identity` 뒤에 새 id(현재 최댓값 + 1부터)로 추가한다. 이 표에 한해 쓰기가 허락되어 있다. 별도 대응 표(`*_ext` 등)나 대응 파일을 따로 두지 않는다.
  - 블록 스캔 저장소(`/Users/mainframe/Workspace/Duckdb/rdh_windows/block_scan/block_scan.duckdb`)도 정수 id다(`src/pipeline/v14/paths.py`의 `BLOCKSCAN`).
  - 정리·변환은 제자리에서 한다. 원본 보관용 사본·별도 위치의 복제본을 만들어 파편화하지 않는다.

- **복제 DB 2a(`results/replica_v14/block_replica_v14_2a.duckdb`, Zenodo 레코드)는 고정이다.** 새 표를 넣거나 기존 표에 행을 추가하는 등 내용을 바꾸지 않고, 확장판(2c 등)도 만들지 않는다. 읽기 전용으로만 쓴다. 2a에 없는 기간의 데이터가 필요해 재현이 불완전한 창(예: as-of μ_P의 지연 구간이 2a 범위 밖인 창 396·397)은 굳이 재현하려 하지 않고, 그 범위를 밝히는 것으로 끝낸다.
