# Tron 블록/영수증 파일 포맷

`/mnt/hdd/blocks/`와 `/mnt/hdd/tHS/` 아래 `.zst` 파일들의 바이너리 구조 정리.
출처: `tron_ths_porting/CLAUDE.md`, `tronbuster_ext/{parse_blocks,load_blocks,ths_receipts}.py`
(매직 상수와 필드 구조가 코드와 일치함을 확인).

모든 정수는 **big-endian**. 파일 하나는 **zstd 스트림 하나**이고 인덱스가 없는
flat append 로그이므로 처음부터 순차로 읽는다.

## 공통 규칙

- 파일명: `block_<S12>_<E12>.<종류>.zst` (S, E는 12자리 0패딩, 100,000블록 단위 범위)
- 사이드카
  - `.sha256`: `<hash>  <filename>`
  - `.done`: 해당 범위가 끝까지 기록됐다는 JSON 마커. 재개용 체크포인트로 사용됨

## 1. `blocks/` : `.bin.zst` (magic `tbblkv01`)

블록별 원본 트랜잭션.

```
[8B  magic = "tbblkv01"]
반복:
  [8B  block_number  uint64]
  [4B  tx_len        uint32]
  [tx_len B]  protocol.Transaction (raw protobuf)
```

- 트랜잭션이 0개인 블록은 기록되지 않는다. 따라서 block_number는 연속이 아닐 수 있다.

## 2. `blocks/` : `.ths_txids.zst` (magic `tbtxidv1`)

`.bin.zst`에서 top-level 컨트랙트가 USDT를 직접 건드리는 트랜잭션만 추린 "wanted txid" 목록.

```
[8B  magic = "tbtxidv1"]
반복 (40B 고정):
  [8B  block_number  uint64]
  [32B txid = sha256(tx.raw_data)]
```

- 이 파일을 쓰는 코드는 두 저장소 어디에도 없다. 구조는 실제 파일
  (`block_000084900000_000085000000.ths_txids.zst`, 7,829,077 레코드)을 풀어서 검증한 것.

## 3. `tHS/` : `.ths_receipts.zst` (magic `thsrcpt1`)

java-tron LevelDB `transactionRetStore`에서 뽑은 USDT 관련 영수증.
(원본 키는 8B big-endian 블록 번호, 값은 `protocol.TransactionRet` 안의
`protocol.TransactionInfo` 반복 목록)

```
[8B  magic = "thsrcpt1"]
반복:
  [8B  block_number  uint64]
  [32B txid]
  [1B  flags]
  [4B  payload_len   uint32]
  [payload_len B]  protocol.TransactionInfo.SerializeToString() (가공 없는 raw)
```

`flags`:

| 비트 | 값 | 의미 |
|---|---|---|
| bit0 | 0x01 | **direct**: 같은 범위의 `.ths_txids.zst`에 txid가 있음 |
| bit1 | 0x02 | **hidden**: txids 목록에는 없지만, 영수증 로그에 USDT 컨트랙트가 낸 `Transfer(address,address,uint256)` 이벤트가 있음 (내부 호출 깊이 무관) |

한 레코드가 둘 다일 수 있다 (0x03).

## 읽기 예시 (receipts)

```python
import struct, zstandard as zstd
# sys.path에 컴파일된 core/Tron_pb2.py 경로 추가 후:  from core import Tron_pb2 as pb

data = zstd.ZstdDecompressor().decompress(open(path, 'rb').read(), max_output_size=1 << 33)
assert data[:8] == b'thsrcpt1'
off = 8
while off < len(data):
    block_num = struct.unpack('>Q', data[off:off+8])[0]; off += 8
    txid = data[off:off+32]; off += 32
    flags = data[off]; off += 1
    plen = struct.unpack('>I', data[off:off+4])[0]; off += 4
    payload = data[off:off+plen]; off += plen
    info = pb.TransactionInfo()
    info.ParseFromString(payload)
```

`.bin.zst`는 같은 방식에서 레코드 헤더만 `[8B block][4B len]`로 바꾸고
`pb.Transaction()`으로 파싱한다. `.ths_txids.zst`는 40B씩 잘라 읽으면 된다.

## Protobuf 스키마

`protocol.Transaction`(bin)과 `protocol.TransactionInfo`(receipts) 모두 같은 스키마가 필요.
https://github.com/tronprotocol/protocol 에서 `core/Tron.proto`, `core/Discover.proto`,
`core/contract/common.proto`를 받아 컴파일:

```
python -m grpc_tools.protoc -I. --python_out=<outdir> core/Tron.proto core/Discover.proto core/contract/common.proto
```

`tronbuster_ext/tron_pb/`에 컴파일본이 있다.

## USDT 상수 (실제 로그 바이트와 대조해 검증된 값)

- 컨트랙트 주소 (`log.address`, 20B, `0x41` 접두사 없음): `a614f803b6fd780986a42c78ec9c7f77e6ded13c`
- `Transfer(address,address,uint256)` topic0: `ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef`

## 범위와 알려진 공백

- receipts 추출 완료 범위: 블록 11,015,604 ~ 85,900,000 (TVM 이전에는 영수증 없음)
- 블록 85,000,000 ~ 85,900,000 구간 9개 범위는 당시 대응하는 `.ths_txids.zst`가 없어서
  hidden(flags = 0x02)만 들어 있다. txids 파일이 생기면 해당 범위의 `.done`/`.zst`/`.sha256`을
  지우고 추출 스크립트를 다시 돌리면 direct 매칭이 채워진다 (`.done`이 없는 범위만 재처리).
