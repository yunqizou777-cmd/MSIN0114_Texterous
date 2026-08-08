"""Feature engineering: turns a raw (ingested, source-anonymised) chunk
into the cleaned fields listed in the dissertation's data dictionary
(Table 1), plus two supporting fields (``company_clean``, ``vacancy_type``)
needed to compute them.

``weeks_observed``, ``duplicate_flag``, and ``persistence_flag`` are
deliberately NOT produced here — they require seeing every weekly
snapshot before any single row can be labelled, so they are computed by
``fingerprint.py``'s two-pass algorithm and merged in by ``pipeline.py``.
"""

from __future__ import annotations

import hashlib

import pandas as pd

from . import cleaning

# Columns produced by this module, in the order they should appear in the
# cleaned output (weeks_observed / duplicate_flag / persistence_flag are
# appended later by pipeline.py once fingerprint.py has computed them).
OUTPUT_COLUMNS = [
    "snapshot_date",
    "snapshot_month",
    "source_anonymised",
    "vacancy_type",
    "state_clean",
    "district_clean",
    "industry_clean",
    "employment_type_clean",
    "job_title_clean",
    "company_clean",
    "title_missing",
    "is_placeholder",
    "fp_key",
    "number",
]


def _compute_number(number_raw: object) -> int:
    """Coerce the raw "positions advertised" field to int; default 1."""
    if number_raw is None or (isinstance(number_raw, float) and pd.isna(number_raw)):
        return 1
    try:
        value = int(number_raw)
    except (TypeError, ValueError):
        return 1
    return value if value > 0 else 1


def _compute_fp_key(source_anonymised: str, job_title_clean: str, company_clean: str, district_clean: str) -> str:
    """SHA-1 hash of the composite (source, title, company, district) key.

    Hashing keeps the column compact and stable for storage/joins while
    still being a deterministic function of the four fields named in the
    dissertation's fingerprint definition.
    """
    raw = "\x1f".join((source_anonymised, job_title_clean, company_clean, district_clean))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def engineer_features(raw_chunk: pd.DataFrame) -> pd.DataFrame:
    """Clean and feature-engineer one raw chunk.

    Expects the columns produced by ``ingest.read_source_file``
    (``source_anonymised``, ``vacancy_type``, ``snapshot_date``) plus the
    raw fields ``title``, ``company``, ``region``, ``district``,
    ``category``, ``arbeitszeit``, ``number``.
    """
    is_placeholder = [
        cleaning.is_placeholder_flag(region, district)
        for region, district in zip(raw_chunk["region"], raw_chunk["district"])
    ]

    out = pd.DataFrame(index=raw_chunk.index)
    out["snapshot_date"] = raw_chunk["snapshot_date"]
    out["snapshot_month"] = raw_chunk["snapshot_date"].dt.strftime("%Y-%m")
    out["source_anonymised"] = raw_chunk["source_anonymised"]
    out["vacancy_type"] = raw_chunk["vacancy_type"]
    out["state_clean"] = [
        cleaning.state_clean(region, placeholder)
        for region, placeholder in zip(raw_chunk["region"], is_placeholder)
    ]
    out["district_clean"] = raw_chunk["district"].map(cleaning.district_clean)
    out["industry_clean"] = raw_chunk["category"].map(cleaning.industry_clean)
    out["employment_type_clean"] = [
        cleaning.employment_type_clean(vacancy_type, arbeitszeit)
        for vacancy_type, arbeitszeit in zip(raw_chunk["vacancy_type"], raw_chunk["arbeitszeit"])
    ]
    out["job_title_clean"] = raw_chunk["title"].map(cleaning.job_title_clean)
    out["company_clean"] = raw_chunk["company"].map(cleaning.company_clean)
    out["title_missing"] = raw_chunk["title"].map(cleaning.title_missing_flag)
    out["is_placeholder"] = is_placeholder
    out["number"] = raw_chunk["number"].map(_compute_number)

    fingerprintable = (out["title_missing"] == 0) & (out["is_placeholder"] == 0)
    fp_keys = pd.Series(pd.NA, index=out.index, dtype="object")
    fp_keys[fingerprintable] = [
        _compute_fp_key(source, title, company, district)
        for source, title, company, district in zip(
            out.loc[fingerprintable, "source_anonymised"],
            out.loc[fingerprintable, "job_title_clean"],
            out.loc[fingerprintable, "company_clean"],
            out.loc[fingerprintable, "district_clean"],
        )
    ]
    out["fp_key"] = fp_keys

    return out[OUTPUT_COLUMNS]
