# Replication data (record 2a)

Parquet files for reproducing "Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History". The code record reads them through a DuckDB database made by `src/replica/load.py`.

All rows are on-chain records of the public TRON blockchain, parsed from a Fullnode snapshot. The files hold only the rows and columns that the pipeline reads.

## Files

| Folder | Files | Rows | Blocks |
|---|---:|---:|---|
| `resource_tx/` | 180 | 2,353,938,480 | 49,000,000–84,999,999 (the first rows are at about block 50,078,224, where Stake 2.0 delegation starts; the five files before that are empty) |
| `usdt_tx/` | 122 | 1,838,681,889 | 60,600,000–84,999,999 (windows 303–424) |
| `resource_tx_multisig/` | 1 | 31,150 | same range as `resource_tx` |

One parquet file covers 200,000 blocks; the number in a file name is its first block. Total size: about 40 GB (zstd parquet).

The parquet files are packed in uncompressed tar archives (`resource_tx_part1of4.tar` … , `usdt_tx_part1of3.tar` … , `resource_tx_multisig.tar`). Extract every archive into the same directory to get the three folders above, then run `src/replica/load.py` of the code record on that directory. `SHA256SUMS` lists the checksums of the archives.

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

## What differs from the chain

- **Accounts are integer identifiers.** The mapping to real addresses is the restricted record 2b and is not needed to reproduce the paper.
- **`tx_id` is not the transaction hash.** It is the rank of the hash among the rows of `resource_tx` in the same block. The pipeline uses `tx_id` for two things only: to order transactions inside a block before FIFO pairing, and to join `resource_tx` with `resource_tx_multisig` on (`tx_id`, `block_number`). Both give the same result with the rank. The real hash can be recovered from the public chain: take the successful delegate and undelegate transactions of the block, sort them by hash, and number them from 0.
- **Rows and columns that the pipeline does not read are left out**: failed transactions, freeze and unfreeze transactions, `lock`, `lock_period`, `permission_id`, and for USDT the amount, time and hash, and calls other than `transfer`.

## Check

`src/replica/check.py` in the code record recomputes the stage 0 caches from these files and compares them with caches made from the authors' full database.

## License

CC BY 4.0.
