# Data dictionary

This mirrors the dissertation's Table 1. It describes every column in
`outputs/vacancies_cleaned.csv`, the "dashboard dataset" this pipeline
produces. All 16 raw input fields are described in `cleaning_rules.md`
alongside the cleaning rule that consumes them; this page documents only
the **output** columns.

A record is one vacancy-snapshot: a posting observed in a given weekly
scrape, not a unique job. The same posting can legitimately appear in
many weekly snapshots.

| Column | Type | Definition | Notes |
|---|---|---|---|
| `snapshot_date` | date | The weekly scrape date this record belongs to, parsed from the raw filename (`YYYY-MM-DD_stellen.parquet` / `YYYY-MM-DD_lehrstellen.parquet`). | Never taken from row content — only from the filename. |
| `snapshot_month` | string (`YYYY-MM`) | `snapshot_date` truncated to month. | Used for the monthly volume figures. |
| `source_anonymised` | string | `"Source A"` or `"Source B"`. | The **only** source identifier that appears anywhere in this dataset, code, or docs. See "Confidentiality" in the README. |
| `vacancy_type` | string | `"stellen"` (standard vacancy) or `"lehrstellen"` (apprenticeship), parsed from the raw filename. | Drives `employment_type_clean` (every `lehrstellen` record is `"Apprenticeship"`). |
| `state_clean` | string | Trimmed region (Bundesland). Blank for `is_placeholder = 1` records. | See "Region / state" in cleaning_rules.md. |
| `district_clean` | string | Harmonised district (Bezirk): "Stadt" (city) suffix formats merged into one; bare `"Wien"` / `"Wiener Neustadt"` treated as the city district. | See "District" in cleaning_rules.md for the exact harmonisation rules and their limits. |
| `industry_clean` | string | German-language industry category label, passed through as-is; numeric raw codes bucketed as `"Unclassified (numeric code)"`. | See "Industry" in cleaning_rules.md. |
| `employment_type_clean` | string | `"Apprenticeship"`, `"Full-time"`, `"Part-time"`, `"Full-time or part-time"`, or `"Not reported"`. | Never imputed. Source A does not populate the underlying working-time field for standard vacancies at all — see cleaning_rules.md. |
| `job_title_clean` | string | Raw title with gender-marker suffixes (`(m/w/d)` etc.) stripped, whitespace collapsed, and case normalised. | Blank / placeholder-derived text where `title_missing = 1`; excluded from title-level analysis in that case. |
| `company_clean` | string | Trimmed company name; empty string if missing. | Supporting field (not in the dissertation's Table 1 on its own) required to build `fp_key`. Source B does not populate this field for the vast majority of records — a structural, source-level gap, not a random one. |
| `title_missing` | int (0/1) | 1 if the raw title equals the scraper's generic placeholder string (German for "full display of the job posting"), used by one source when it fails to capture the real title and company. | Flagged records keep every other field and remain in volume/regional/industry analysis, but are excluded from job-title-level analysis and from fingerprinting (`fp_key` is null). |
| `is_placeholder` | int (0/1) | 1 for the small number of structurally malformed scrape artefacts where region, district, and title all collapse to generic placeholders with no company recorded. | Excluded from every statistic and from fingerprinting. Four such records exist in the full dataset. |
| `fp_key` | string (SHA-1 hex) | Hash of the composite key `(source_anonymised, job_title_clean, company_clean, district_clean)`. | Null wherever `title_missing = 1` or `is_placeholder = 1` — i.e. wherever the record cannot be reliably fingerprinted. |
| `number` | int | Positions advertised per posting, coerced to integer; defaults to 1 if missing or invalid. | |
| `weeks_observed` | nullable int | Number of distinct weekly snapshots (1-32) in which this record's `fp_key` appears anywhere in the dataset. | **Null**, not 0, wherever `fp_key` is null. Computed by the Pass 1 / Pass 2 fingerprinting algorithm (`fingerprint.py`), not by `features.py`. |
| `duplicate_flag` | nullable int (0/1) | 1 if this record's `fp_key` appears more than once within the *same* weekly snapshot. | **Null**, not 0, wherever `fp_key` is null. |
| `persistence_flag` | nullable int (0/1) | 1 if `weeks_observed > 4` (see the persistence-threshold rationale in cleaning_rules.md). | **Null**, not 0, wherever `fp_key` is null. Strictly greater-than: a fingerprint observed in exactly 4 weeks is *not* flagged persistent. |

## Why some columns can be null instead of 0

`weeks_observed`, `duplicate_flag`, and `persistence_flag` are only
meaningful for records that were fingerprinted in the first place. A
record with `title_missing = 1` or `is_placeholder = 1` was never given a
fingerprint (`fp_key` is null), so it is impossible to say how many weeks
it was "observed" in, or whether it was ever duplicated or persistent —
the honest answer is "unknown / not applicable", represented as null. If
these were 0 instead, a downstream analysis would silently and
incorrectly count "no fingerprint" together with "fingerprint seen
exactly once, not a duplicate, not persistent" — two very different
situations.
