"""블록 파일(.bin.zst)에서 거래를 읽고, 서명에서 서명자 주소를 복원한다.

파일 형식은 documents/raw_format.md 의 tbblkv01 (protocol.Transaction 원본)이다.
서명자 주소 = 0x41 + keccak256(복원한 공개 키 64B) 의 뒤 20B.
공개 키는 sha256(raw_data) 와 65B 서명(r, s, v)에서 복원한다. sha256(raw_data) 는 그 거래의 해시(txid)이기도 하다.
protobuf 는 필요한 필드만 직접 읽는다: 서명이 raw_data 의 원본 바이트에 대한 것이라 그 바이트를 그대로 써야 한다.
"""
import struct
from pathlib import Path

import zstandard
from coincurve import PublicKey
from Crypto.Hash import keccak

MAGIC = b"tbblkv01"
USDT = bytes.fromhex("41a614f803b6fd780986a42c78ec9c7f77e6ded13c")
TRIGGER_SMART_CONTRACT = 31

def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    value, shift = 0, 0
    while True:
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7

def fields(buf: bytes):
    """protobuf 메시지의 필드를 (번호, 값) 으로 차례로 낸다. 값은 varint 이면 int, 나머지는 bytes."""
    pos = 0
    while pos < len(buf):
        key, pos = read_varint(buf, pos)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, pos = read_varint(buf, pos)
        elif wire == 2:
            size, pos = read_varint(buf, pos)
            value = buf[pos:pos + size]
            assert len(value) == size, "length-delimited 필드가 메시지 끝을 넘는다"
            pos += size
        elif wire == 1:
            value, pos = buf[pos:pos + 8], pos + 8
        elif wire == 5:
            value, pos = buf[pos:pos + 4], pos + 4
        else:
            raise AssertionError(f"모르는 wire type {wire}")
        yield number, value

def parse_transaction(tx: bytes) -> dict:
    """Transaction 에서 필요한 것만 꺼낸다.

    Transaction : 1 raw_data, 2 signature (반복)
    raw_data    : 11 contract (반복; 실제로는 하나)
    Contract    : 1 type, 2 parameter (Any), 5 Permission_id
    Any         : 2 value
    TriggerSmartContract : 1 owner_address (거래를 낸 계정), 2 contract_address (부른 컨트랙트)
    """
    raw_data, signatures = None, []
    for number, value in fields(tx):
        if number == 1:
            raw_data = value
        elif number == 2:
            signatures.append(value)

    contract_type, owner, called, permission_id = None, None, None, 0
    if raw_data is not None:
        contracts = [value for number, value in fields(raw_data) if number == 11]
        if contracts:
            contract = dict(fields(contracts[0]))
            contract_type = contract.get(1, 0)
            permission_id = contract.get(5, 0)
            if contract_type == TRIGGER_SMART_CONTRACT:
                inner = dict(fields(dict(fields(contract[2]))[2]))
                owner, called = inner.get(1), inner.get(2)
    return {"raw_data": raw_data, "signatures": signatures, "type": contract_type,
            "owner": owner, "called": called, "permission_id": permission_id}

def calls_usdt(parsed: dict) -> bool:
    """USDT 컨트랙트를 직접 부른 거래인가 (transfer, transferFrom, approve 등 무엇을 불렀든)."""
    return parsed["type"] == TRIGGER_SMART_CONTRACT and parsed["called"] == USDT

def signer_address(digest: bytes, signature: bytes) -> bytes | None:
    """서명 하나에서 서명자 주소(21B)를 복원한다. digest = sha256(raw_data). 복원할 수 없으면 None.

    65번째 바이트 v 는 java-tron 과 같은 방식으로 읽는다: 27 보다 작으면 27 을 더하고, 31 이상이면 4 를 뺀 뒤, 27 을 뺀 값이 복원 번호(0~3)다.
    4 를 더한 값(31~34)은 "압축한 공개 키" 표시일 뿐이고, 서명과 서명자 주소는 같다.
    """
    if len(signature) < 65:
        return None
    v = signature[64]
    if v < 27:
        v += 27
    if v >= 31:
        v -= 4
    recovery_id = v - 27
    if recovery_id not in (0, 1, 2, 3):
        return None
    try:
        key = PublicKey.from_signature_and_message(signature[:64] + bytes([recovery_id]), digest, hasher=None)
    except Exception:
        return None
    return b"\x41" + keccak.new(digest_bits=256, data=key.format(compressed=False)[1:]).digest()[-20:]

def records(path: Path):
    """.bin.zst 를 처음부터 읽어 (block_number, transaction bytes) 를 차례로 낸다."""
    with open(path, "rb") as file, zstandard.ZstdDecompressor().stream_reader(file) as stream:
        assert stream.read(8) == MAGIC, f"magic 이 {MAGIC!r} 가 아니다"
        while True:
            header = stream.read(12)
            if not header:
                return
            assert len(header) == 12, "레코드 머리가 잘렸다"
            block_number, size = struct.unpack(">QI", header)
            tx = stream.read(size)
            assert len(tx) == size, "트랜잭션이 잘렸다"
            yield block_number, tx
