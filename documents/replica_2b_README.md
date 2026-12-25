# Account identifier mapping (record 2b, restricted)

Mapping from the integer account identifiers of the replication data (record 2a) to TRON addresses, for "Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History".

This record is not needed to reproduce the paper. The code record does not read it. It is provided only for comparing the replication data with the public chain.

## File

`address_identity.parquet` (zstd parquet), one row for every account identifier that appears in record 2a: as a provider, recipient or signer in `resource_tx` and `resource_tx_multisig`, as a sender or payee in `usdt_tx` and `trx_tx`, as an account or signer in `usdt_signer`, as a creating or created account in `account_create`, or as an account or key in `account_permission`. Rows are sorted by `address_id`.

| Column | Type | Meaning |
|---|---|---|
| `address_id` | int32 | account identifier, the value used in record 2a |
| `true_address` | binary, 20 bytes | address body |

The 20 bytes are the address without its network prefix. The usual forms follow from them:

- hex: `41` followed by the 20 bytes;
- base58: Base58Check of the byte `0x41` followed by the 20 bytes (the checksum is the first four bytes of the double SHA-256 of those 21 bytes).

Transaction hashes are not in this record. Record 2a explains how the `tx_id` of its rows is recovered from the public chain.

## Access

Access is granted only to researchers who are reproducing or verifying the results of the paper. Please state your name, institutional affiliation, institutional e-mail and what you intend to verify. By requesting access you agree not to (1) redistribute this file or any address-level output derived from it, (2) publish or otherwise disclose links between address-level outputs (for example, pairs of addresses) and real-world identities, and (3) use the data to target or profile individuals.

## License

CC BY 4.0.
