# Resource Delegation as a Forensic Signal in TRON

Code and manuscript source for

> H. Kim and H. Y. Song, "Resource Delegation as a Forensic Signal in TRON: Market Characterization and Overlap With Transfer History."

One command runs the whole pipeline, from the delegation and transfer records to the numbers, tables and figures that the manuscript reads.

## What the pipeline does

| Stage | Folder | Output |
|---|---|---|
| 0 | `src/pipeline/stage_0`, `src/experiment/stage_0` | Per-window caches: FIFO-paired delegation durations, USDT transfers, signer relations, standing delegation balances; selected rental menus |
| 1 | `src/experiment/stage_1` | Thresholds and separability per window: menuness, flashness, exclusivity, controller size |
| 2 | `src/pipeline/stage_2` | RDH pairs (Repeated Delegation Heuristic) and SDH pairs (Standing Delegation Heuristic) |
| 3 | `src/experiment/stage_3` | Payee in-degree cap, overlap of the pairs with the USDT transfer layer against controls, overlap by group of pairs |
| paper | `src/paper` | `paper/numbers.tex`, `paper/numbers_confirm.tex`, `paper/tables.tex`, `paper/figures/*.pdf` |

A window is 200,000 blocks. Development windows are 303–330 and confirmation windows 331–424 (`config.json`). Every threshold is computed from its own window, so the windows are independent of each other except where a step reads earlier windows as history.

## Requirements

- Python 3.13 and [uv](https://docs.astral.sh/uv/) (`uv sync` installs the locked environment from `uv.lock`).
- About 60 GB for the replication data and about 80 GB for the pipeline outputs under `data/pipeline`.
- `main.py` runs Snakemake with 4 cores and a 24 GB memory budget. Lower `--cores` in `main.py` on a smaller machine.
- A LaTeX installation (pdflatex, bibtex) only if you want to rebuild the PDF.

## Data

The pipeline reads one DuckDB database with seven tables: `resource_tx`, `resource_tx_multisig` and `usdt_tx`, and, for the further on-chain records of the paper, `trx_tx`, `usdt_signer`, `account_create` and `account_permission`. The replication data are published as parquet files:

- Replication data (record 2a): https://doi.org/10.5281/zenodo.25473253
- Account identifier mapping (record 2b, restricted access): https://doi.org/10.5281/zenodo.25474253
- This code (archived): https://doi.org/10.5281/zenodo.25472818

`documents/replica_2a_README.md` describes the tables, columns, ranges and the one transformation applied to the data (transaction identifiers). Accounts are integer identifiers; the mapping to real addresses is a separate, restricted record (2b).

## Run

```sh
uv sync

# 1. Extract every downloaded tar archive into data/replica/parquet/ (this gives one folder per table)
#    and make the database.
#    --as-views reads the parquet files in place (a few KB); without it the rows are copied into the database file.
uv run python -m src.replica.load -i data/replica/parquet -o data/replica/replica.duckdb --as-views

# 2. Tell the pipeline where the database is.
echo "STAGE_0_DUCKDB_PATH=$(pwd)/data/replica/replica.duckdb" > .env

# 3. Run everything.
uv run python main.py

# 4. Optional: build the PDFs (needs LaTeX).
uv run snakemake --cores 1 paper/main.pdf
```

Step 3 writes the per-window outputs to `data/pipeline/` and the manuscript inputs to `paper/`. On the authors' machine the 94 confirmation windows took about ten hours.

To run fewer windows first, lower `confirm_end_window_no` in `config.json` and `dev_end_window_no` in `configs/stage_0_dataset/p1_confirm_config.json` to the same value. The Snakefile explains why the confirmation windows have their own copy of the window configuration.

## Reproducibility

- The random steps are seeded: the provider bootstrap of the menu selection (`e1`), the control pairs (`e7`) and the group sampling (`e9`).
- `src/replica/check.py` recomputes the stage 0 caches from the replication database and compares them with caches made from the authors' full database. The two agree for the windows we compared (303, 330, 344, 380, 424), for the three main tables and for the further tables (`trx_tx` and `usdt_signer` for those windows; `account_create` and `account_permission`, which are not divided by window, as a whole).
- Not reproducible from this repository: obtaining the records from the chain. `documents/raw_format.md` describes the intermediate block files that the authors' parser writes.

## Where the numbers in the paper come from

| In the paper | Made by | From |
|---|---|---|
| Every number in the text and in Tables 2–5 and the confirmation table | `src/paper/make_numbers.py` | summaries under `data/pipeline/` |
| Appendix table and Supplementary Tables S1, S2 | `src/paper/make_tables.py` | the same summaries |
| Figs. 1–4 | `src/paper/figures/f1_durations.py` … `f4_overlap.py` | the same outputs |

The manuscript contains no hand-typed result: `paper/main.tex` reads `numbers.tex`, `numbers_confirm.tex` and `tables.tex`.

## License

Code: BSD 3-Clause (see `LICENSE`). The files of the IEEE Access LaTeX template under `paper/` belong to IEEE and are included only so that the manuscript builds.
