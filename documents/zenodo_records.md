# Zenodo 기록에 넣을 내용 (2a, 2b)

코드 기록(1)은 GitHub 연동이 `.zenodo.json` 을 읽는다. 2a 와 2b 는 Zenodo 화면에서 직접 입력한다.
공통: Creators 는 Kim, Huisu / Cho, Kyuhyeong / Song, Ha Yoon (Hongik University). Funding: 2026 Hongik University Research Fund.

## 2a (복제 데이터, 공개)

- Resource type: Dataset
- Title: Replication data for 'Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History'
- License: Creative Commons Attribution 4.0 International
- Access: Open
- Keywords: TRON; resource delegation; fee sponsorship; blockchain forensics; stablecoin; replication
- Related identifiers: Is supplement to → 10.5281/zenodo.25472818 (code); 2b 를 만든 뒤 Is supplemented by → 10.5281/zenodo.25474253
- Files: `src/replica/package.py` 가 만든 폴더의 파일 전부 (tar 14개, README.md, SHA256SUMS)

Description:

> Replication data for the paper "Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History". The files hold the on-chain records that the pipeline of the code record 10.5281/zenodo.25472818 reads, parsed from a TRON Fullnode snapshot: successful ENERGY and BANDWIDTH delegations and reclamations (DelegateResourceContract, UnDelegateResourceContract) with their signers, from the start of Stake 2.0 to block 84,999,999 (2,353,938,480 rows), and successful direct transfer calls of the USDT (TRC-20) contract in blocks 60,600,000–84,999,999 (1,838,681,889 rows). For the further on-chain records of the paper, the record also holds, for blocks 60,000,000–84,999,999, the TRX transfers (TransferContract; 3,162,454,691 rows) and the signatures of the USDT calls that carry the signature of a key other than the sender's (27,760,075 rows); and, from genesis to block 84,999,999, the account creations (AccountCreateContract; 45,624,283 rows) and the permission updates (AccountPermissionUpdateContract; 1,240,354 rows, one per key).
>
> The records are zstd parquet files, one per 200,000 blocks, packed in uncompressed tar archives. Extract all archives into one directory, build a DuckDB database with `src/replica/load.py` of the code record, and run `main.py`; this reproduces every number, table and figure of the paper for windows 303–424.
>
> Accounts are integer identifiers, and transaction identifiers are replaced by their rank within the block; the files contain no real addresses or transaction hashes. README.md describes the tables, the columns and how the rank is defined. The mapping from account identifiers to addresses is a separate record with restricted access and is not needed to reproduce the paper.

## 2b (주소 대응표, 제한 공개)

- Resource type: Dataset
- Title: Account identifier mapping for the replication data of 'Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History' (restricted access)
- License: Creative Commons Attribution 4.0 International
- Access: Restricted files, access requests allowed (logged-in users only)
- Keywords: 2a 와 같다
- Related identifiers: Is supplement to → 10.5281/zenodo.25473253
- Files: `data/replica/zenodo_2b_new/` 의 `address_identity.parquet`, `README.md` (`documents/replica_2b_README.md` 의 사본), `SHA256SUMS`
- 주의: 제목·설명·파일 이름은 누구에게나 보이므로 실제 주소를 적지 않는다.

Description:

> Mapping from the integer account identifiers of the replication data 10.5281/zenodo.25473253 to TRON addresses (the 20-byte address body), for every identifier that appears in that record. File: `address_identity.parquet`, with the columns `address_id` and `true_address`. The mapping is not needed to reproduce the paper, and the code record 10.5281/zenodo.25472818 does not read it; it is provided only for comparing the replication data with the public chain.

Access conditions (요청 화면에 넣는 문안):

> Access is granted only to researchers who are reproducing or verifying the results of the associated paper. Please state your name, institutional affiliation, institutional e-mail and what you intend to verify. By requesting access you agree not to (1) redistribute this file or any address-level output derived from it, (2) publish or otherwise disclose links between address-level outputs (for example, pairs of addresses) and real-world identities, and (3) use the data to target or profile individuals. The replication data without addresses are openly available in 10.5281/zenodo.25473253.
