# Texterous Vacancy Pipeline

A reproducible cleaning, feature-engineering, duplicate/persistence-detection,
and exploratory-data-analysis pipeline for Austrian online vacancy data from
two confidential data sources. Built for the "Reusable Code Repository" and
"Dashboard Dataset" deliverables of an MSc Business Analytics dissertation
with company partner Texterous.

This README, together with `docs/data_dictionary.md` and
`docs/cleaning_rules.md`, is written so a non-technical stakeholder or a
dissertation marker can follow what the pipeline does without reading the
code.

## Confidentiality

The raw data comes from two commercially confidential sources. **Their real
names never appear anywhere in this repository** — not in code, comments,
filenames, commit messages, logs, or output files. Everywhere in this
codebase and its outputs, they are referred to only as **Source A** and
**Source B**.

The mapping from the real, confidential folder locations to `"Source A"` /
`"Source B"` lives in exactly one place: `src/vacancy_pipeline/config.py`,
which reads the two folder paths from environment variables
(`VACANCY_SOURCE_A_DIR`, `VACANCY_SOURCE_B_DIR`) — normally supplied via a
local `.env` file that is `.gitignore`d and never committed. No other module
in this package ever sees a raw folder path; every module downstream of
`ingest.py` only ever sees the anonymised label. The raw parquet data itself
(`data/raw/`), the cleaned output (`data/processed/`, `outputs/*.csv`,
`outputs/eda_summary.json`, `outputs/figures/*.png`) are all `.gitignore`d
too, since the cleaned dataset itself is business data that should not be
committed to a public or shared repository.

## What the pipeline does

1. **Ingest** (`ingest.py`) — discovers the raw parquet files under the two
   source folders, parses `snapshot_date` and `vacancy_type` from each
   filename, tags every record with its anonymised source, and drops the
   raw column that mirrors the confidential source identity.
2. **Clean** (`cleaning.py`) — applies the field-level cleaning rules
   described in `docs/cleaning_rules.md` (region trimming, district "Stadt"
   suffix harmonisation, industry bucketing, employment-type mapping,
   job-title normalisation, and the two data-quality flags
   `title_missing` / `is_placeholder`).
3. **Feature engineer** (`features.py`) — derives `snapshot_month`, coerces
   `number`, and computes `fp_key` (a hashed composite fingerprint) for
   every record that is eligible to be fingerprinted.
4. **Fingerprint** (`fingerprint.py`) — a two-pass, resumable algorithm that
   determines, for every fingerprint, how many distinct weeks it was
   observed in (`weeks_observed`), whether it was duplicated within a single
   week (`duplicate_flag`), and whether it counts as persistent
   (`persistence_flag`, `weeks_observed > 4`).
5. **Orchestrate** (`pipeline.py`) — runs Pass 1 then Pass 2 across the whole
   raw corpus in memory-bounded chunks, writing `outputs/vacancies_cleaned.csv`.
6. **Analyse** (`eda.py`) — streams the cleaned CSV in bounded chunks to
   build `outputs/eda_summary.json` and the 12 figures in
   `outputs/figures/`.

### Why parquet is read one file at a time, not with `chunksize`

Unlike CSV, pandas has no native "read N rows at a time" API for parquet.
Instead, `ingest.py` chunks at two levels: (1) it streams the 128 raw files
one at a time — each file already holds only one week's records for one
source and one vacancy type (tens of thousands of rows), so it is naturally
far smaller than the ~4.6M-row corpus; (2) if a single file's row count still
exceeds the configured chunk size, it is sliced further with
`DataFrame.iloc`. The full raw dataset is never materialised as one
in-memory DataFrame — see `ingest.py`'s module docstring for details.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Create a local `.env` file at the project root (copy `.env.example`) pointing
at the two raw data folders on your machine:

```
VACANCY_SOURCE_A_DIR=/path/to/raw/source-a
VACANCY_SOURCE_B_DIR=/path/to/raw/source-b
```

`.env` is `.gitignore`d — this is the only place the real folder locations
should ever be written down.

## Running the pipeline

```bash
# Clean, feature-engineer, and fingerprint the raw data.
python -m vacancy_pipeline run

# Then summarise the cleaned dataset and generate the 12 figures.
python -m vacancy_pipeline eda
```

Useful flags for `run`:

- `--source-a-dir DIR` / `--source-b-dir DIR` — override the env vars for a
  single run (e.g. in CI, or to point at a small test fixture).
- `--chunk-size N` — rows per processing chunk (default 200,000).
- `--checkpoint-every-files N` — how often Pass 1 checkpoints its state to
  disk (default: every 8 files).
- `--no-resume` — discard any existing checkpoints/partial output and start
  from scratch, instead of resuming a previous run.

The pipeline is safely re-runnable: if a run is interrupted, or if Texterous
adds new weekly files later, running `python -m vacancy_pipeline run` again
picks up where it left off rather than reprocessing everything (see
"Resumability" in `docs/cleaning_rules.md`).

## Outputs

| Path | Description |
|---|---|
| `outputs/vacancies_cleaned.csv` | The cleaned, feature-engineered, fingerprinted dataset — one row per vacancy-snapshot record. This is the "Dashboard Dataset" deliverable. Gitignored (business data). |
| `outputs/eda_summary.json` | Aggregate statistics: totals, breakdowns by source/vacancy-type/month/state/industry/employment-type, top job titles, duplicate/persistence rates, and the full `weeks_observed` histogram. Gitignored. |
| `outputs/figures/fig01..fig12*.png` | The 12 figures from the dissertation's Section 3.9 (see below). Gitignored. |

### The 12 figures

1. Pipeline diagram (the two-pass architecture).
2. Overall vacancy record volume by month.
3. Record volume over time, split by source.
4. Vacancy record volume by industry.
5. Top 15 job titles by volume (English translations of the cleaned titles).
6. Observed vacancy concentration by state.
7. Top 20 districts by observed vacancy concentration.
8. Employment type distribution.
9. Industry x state heatmap (% of each industry's volume, by state).
10. Industry x employment type heatmap (% of each industry's volume).
11. Field missingness / data quality issues (% of usable records).
12. Duplicate and persistence rates, plus the weeks-observed distribution.

All figures use English axis and title labels, even though the underlying
category text (industry names, regions) is German — this mirrors how the
dissertation presents them. Job titles are the one field translated for
display; see `eda.py`'s `JOB_TITLE_TRANSLATIONS` for the (manually curated,
not machine-translated) lookup table.

## The cleaned dataset's columns

See `docs/data_dictionary.md` for the full field-by-field reference — it
mirrors the dissertation's Table 1. In short, each row is one **vacancy
snapshot record** (a posting observed in a given weekly scrape, not a unique
job — the same posting can legitimately appear in many weekly snapshots).
Columns fall into four groups:

- **Identity / timing**: `snapshot_date`, `snapshot_month`,
  `source_anonymised`, `vacancy_type`.
- **Cleaned fields**: `state_clean`, `district_clean`, `industry_clean`,
  `employment_type_clean`, `job_title_clean`, `company_clean`, `number`.
- **Data-quality flags**: `title_missing`, `is_placeholder`.
- **Fingerprint-derived fields**: `fp_key`, `weeks_observed`,
  `duplicate_flag`, `persistence_flag` — **null** (not 0) for any record
  excluded from fingerprinting (`title_missing = 1` or `is_placeholder = 1`).

## Validated statistics

Running the pipeline end-to-end on the full raw corpus (128 files, 32 weekly
snapshots per source, 7 Aug 2025 - 28 Mar 2026) produces:

| Metric | Result |
|---|---|
| Total rows | 4,606,136 |
| Source A / Source B split | 56.4% / 43.6% |
| Standard / apprenticeship split | 89.7% / 10.3% |
| Structurally malformed (`is_placeholder = 1`) | 4 records |
| Title-missing (`title_missing = 1`) | 33.2% of usable records, Source B only |
| Fingerprintable records | 3,076,576 |
| Within-week duplicate rate | 78.3% of fingerprintable records |
| Persistence rate (`weeks_observed > 4`) | 68.0% of fingerprintable records |

These match the expected magnitudes closely enough to confirm the cleaning
and fingerprinting logic was implemented as specified.

## Tests

```bash
pytest tests/
```

Unit tests cover the cleaning functions (district suffix harmonisation,
employment-type mapping, title-missing detection, gender-marker stripping)
and the fingerprint logic (a hand-checked toy example covering within-week
duplication, the persistence threshold, and correct null handling for
excluded records) — all against small synthetic DataFrames, never the real
data.

## Notebooks

- `notebooks/01_data_profiling.ipynb` — exploratory profiling of the raw
  fields, from before the cleaning rules in `docs/cleaning_rules.md` were
  finalised.
- `notebooks/02_eda_walkthrough.ipynb` — reads the cleaned CSV and
  `eda_summary.json` (does not recompute anything) and presents the 12
  figures with short commentary, as a companion to the dissertation's
  Chapter 3 (methodology) and Chapter 4 (results).

## Repository layout

```
texterous-vacancy-pipeline/
  src/vacancy_pipeline/   # the package: config, ingest, cleaning, features,
                           # fingerprint, pipeline, eda, cli
  notebooks/               # profiling + EDA walkthrough
  tests/                   # unit tests (synthetic data only)
  docs/                    # data dictionary + cleaning rules
  outputs/                 # generated CSV, JSON summary, figures (gitignored)
```
