# Replication data (record 2a)

Parquet files for reproducing "Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History". The code record reads them through a DuckDB database made by `src/replica/load.py`.

All rows are on-chain records of the public TRON blockchain. The files hold only the rows and columns that the pipeline reads.

## Files

| Folder | Files | Rows | Blocks |
|---|---:|---:|---|
| `resource_tx/` | 180 | 2,353,938,480 | 49,000,000–84,999,999 (the first rows are at about block 50,078,224, where Stake 2.0 delegation starts; the five files before that are empty) |
| `usdt_tx/` | 122 | 1,838,681,889 | 60,600,000–84,999,999 (windows 303–424) |
| `resource_tx_multisig/` | 1 | 31,150 | same range as `resource_tx` |
| `trx_tx/` | 125 | 3,162,454,691 | 60,000,000–84,999,999 (windows 300–424) |
| `usdt_signer/` | 1 | 27,760,075 | 60,000,000–84,999,999 |
| `account_create/` | 1 | 45,624,283 | 0–84,999,999 |
| `account_permission/` | 1 | 1,240,354 | 0–84,999,999 |

In `resource_tx/`, `usdt_tx/` and `trx_tx/` one parquet file covers 200,000 blocks; the number in a file name is its first block. The other folders hold one file each. Total size: about 60 GB (zstd parquet).

The last four folders hold the further on-chain records that the paper compares the pairs with (TRX transfers, signing keys, account creation, account permissions). Account creations and permission updates cover every block from genesis.

The parquet files are packed in uncompressed tar archives (`resource_tx_part1of4.tar` … , `usdt_tx_part1of3.tar` … , `trx_tx_part1of3.tar` … , `resource_tx_multisig.tar`, `usdt_signer.tar`, `account_create.tar`, `account_permission.tar`). Extract every archive into the same directory to get the folders above, then run `src/replica/load.py` of the code record on that directory. `SHA256SUMS` lists the checksums of the archives.

## Tables

`resource_tx`: successful `DelegateResourceContract` and `UnDelegateResourceContract` transactions, ENERGY and BANDWIDTH.

| Column | Type | Meaning |
|---|---|---|
| `block_number` | int32 | block height |
| `tx_id` | int32 | position of the transaction among the rows of this table in the same block, in the order of the real transaction hash, starting at 0 (see below) |
| `time` | timestamp | block time |
| `from_addr` | int32 | provider (account identifier) |
| `to_addr` | int32 | recipient (account identifier) |
| `amount` | int64 | delegated or reclaimed stake, in SUN |
| `type` | string | `delegate` or `undelegate` |
| `res_type` | string | `ENERGY` or `BANDWIDTH` |
| `success` | bool | always true (failed transactions are not included) |
| `signer_id` | int32 | account identifier of the signing key when the transaction has one signature |
| `n_signers` | int8 | number of signatures |

`resource_tx_multisig`: the signers of the multi-signature transactions of `resource_tx`: `block_number`, `tx_id` (the same value as in `resource_tx`), `signer_idx`, `signer_id`.

`usdt_tx`: successful direct `transfer` calls of the USDT (TRC-20) contract, excluding transfers from an address to itself: `block_number`, `from_addr`, `to_addr`, `type` (always `transfer`), `success` (always true).

`trx_tx`: successful `TransferContract` transactions (TRX transfers), excluding transfers from an address to itself: `block_number`, `from_addr`, `to_addr`.

`usdt_signer`: the signatures of the transactions that call the USDT contract directly (any function) and carry the signature of a key other than the sending account's. One row per signature of such a transaction, the sending account's own signature included: `block_number`, `owner` (the account sending the transaction), `signer_id` (account identifier of the signing key, recovered from the signature), `n_signers` (number of signatures of the transaction).

`account_create`: successful `AccountCreateContract` transactions: `block_number`, `owner_address` (the creating account), `account_address` (the created account), `contract_ret` (always `SUCCESS`). An account appears once. Two groups of transactions are left out: 436 transactions of blocks 9,441–10,451,693 whose result field is empty, and the 1,344 transactions of blocks 51,608,670–52,197,067 that create 322 accounts more than once.

`account_permission`: successful `AccountPermissionUpdateContract` transactions. An update rewrites the whole permission set of an account; there is one row for every key of every permission that the update sets: `account`, `block`, `kind` (`owner`, `witness` or `active`), `permission_id`, `key` (account identifier of the key), `weight`, `threshold`, `operations` (the operations bitmap of an active permission, as hex). The permission set of an account at a block is given by the rows of its last update before that block; an account without a row holds only its own key.

## What differs from the chain

- **Accounts are integer identifiers.** The mapping to real addresses is the restricted record 2b and is not needed to reproduce the paper.
- **`tx_id` is not the transaction hash.** It is the rank of the hash among the rows of `resource_tx` in the same block. The pipeline uses `tx_id` for two things only: to order transactions inside a block before FIFO pairing, and to join `resource_tx` with `resource_tx_multisig` on (`tx_id`, `block_number`). Both give the same result with the rank. The real hash can be recovered from the public chain: take the successful delegate and undelegate transactions of the block, sort them by hash, and number them from 0.
- **Rows and columns that the pipeline does not read are left out**: failed transactions, freeze and unfreeze transactions, `lock`, `lock_period`, `permission_id`, and for USDT the amount, time and hash, and calls other than `transfer`; for TRX transfers the amount, time and hash; for the USDT signatures the transaction hash and the permission identifier.

## Check

`src/replica/check.py` in the code record recomputes the stage 0 caches from these files and compares them with caches made from the authors' full database. The pipeline reads every table from the one DuckDB file named by `STAGE_0_DUCKDB_PATH` in `.env`.

## License

CC BY 4.0.
