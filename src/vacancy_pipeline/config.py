"""Central configuration for the vacancy pipeline.

This module is the ONLY place in the codebase that is allowed to know
where the two confidential raw data sources live on disk. Every other
module in this package must only ever see the anonymised label
``source_anonymised`` (``"Source A"`` / ``"Source B"``) and must never
import, print, log, or write the raw folder paths returned from here.

The raw folder locations are read from environment variables (optionally
populated from a local, gitignored ``.env`` file — see README.md) rather
than being hardcoded, so the real, commercially confidential source names
never need to appear in version control.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# --------------------------------------------------------------------------
# Anonymised source labels. These are the only source identifiers that may
# appear anywhere outside this module (logs, output files, docs, notebooks).
# --------------------------------------------------------------------------
SOURCE_A = "Source A"
SOURCE_B = "Source B"
SOURCE_LABELS = (SOURCE_A, SOURCE_B)

# Raw filename tags for the two vacancy types, and their public-facing names.
STANDARD_VACANCY_TAG = "stellen"
APPRENTICESHIP_VACANCY_TAG = "lehrstellen"
VACANCY_TYPE_LABELS = {
    STANDARD_VACANCY_TAG: "Standard vacancy",
    APPRENTICESHIP_VACANCY_TAG: "Apprenticeship",
}

# Raw filenames look like "YYYY-MM-DD_stellen.parquet" / "YYYY-MM-DD_lehrstellen.parquet".
FILENAME_PATTERN = re.compile(
    r"^(?P<snapshot_date>\d{4}-\d{2}-\d{2})_(?P<vacancy_type>stellen|lehrstellen)\.parquet$"
)

# Raw columns that mirror the confidential source identity (e.g. an
# internal scraper/source tag). These must be dropped immediately on
# ingest and must never be logged, printed, or persisted downstream.
CONFIDENTIAL_RAW_COLUMNS: tuple[str, ...] = ("source",)

# The full observation window is 32 weekly snapshots per source.
TOTAL_SNAPSHOT_WEEKS = 32

# A fingerprint is flagged as "persistent" once it has been observed in
# more than this many distinct weeks. The threshold is 4, not 1, because
# the weeks_observed distribution in this dataset is concentrated at
# multiples of four (postings appear to be refreshed/renewed in ~4-week
# batches on both sources). A >1 threshold would flag almost every
# fingerprintable record and would carry no discriminating information.
# This is a practical, data-driven cut, not a confirmed reposting policy
# from either source — see docs/cleaning_rules.md.
PERSISTENCE_THRESHOLD_WEEKS = 4

# Raw placeholder values used by the source scrapers themselves.
# TITLE_MISSING_PLACEHOLDER: the literal title string one source writes
# when its scraper fails to capture the real job title/company (German for
# "full display of the job posting"). Records with this title keep every
# other field and stay in volume/regional/industry analysis, but are
# excluded from job-title-level analysis and from fingerprinting.
TITLE_MISSING_PLACEHOLDER = "Vollanzeige des Stellenangebots"

# STRUCTURAL_PLACEHOLDER_VALUE: the generic value ("Austria", not a real
# Bundesland/Bezirk) that a small number of structurally malformed scrape
# artefacts carry in both the region and district fields, with no company
# recorded. These are excluded from every statistic and from fingerprinting.
STRUCTURAL_PLACEHOLDER_VALUE = "Österreich"

# Employment-type mapping for standard vacancies (the raw "working time"
# field). Apprenticeship-file records always map to "Apprenticeship"
# regardless of this table. Anything not covered here (including a
# genuinely missing value) maps to "Not reported" — never imputed.
# Note: Source A does not populate the working-time field at all for
# standard vacancies, so every Source A standard-vacancy record maps to
# "Not reported". This is a structural gap in that source, not a random
# missing-data pattern — see docs/cleaning_rules.md.
EMPLOYMENT_TYPE_MAP = {
    "Ganztags": "Full-time",
    "Teilzeit": "Part-time",
    "Ganztags oder Teilzeit": "Full-time or part-time",
}
EMPLOYMENT_TYPE_NOT_REPORTED = "Not reported"
EMPLOYMENT_TYPE_APPRENTICESHIP = "Apprenticeship"

# German-language industry category labels that should be passed through
# unchanged. Where the raw category is a numeric code instead of one of
# these labels, it is bucketed as "Unclassified (numeric code)" so the
# records stay visible rather than being dropped.
INDUSTRY_UNCLASSIFIED_LABEL = "Unclassified (numeric code)"

# Gender-marker suffix patterns stripped from job titles, e.g.
# "(m/w/d)", "(w/m)", "(m/w)", "(m/w/x)".
GENDER_MARKER_PATTERN = re.compile(r"\(\s*[mwdx](?:\s*/\s*[mwdx]){1,3}\s*\)", re.IGNORECASE)


@dataclass(frozen=True)
class RawSourcePaths:
    """Filesystem locations of the two raw data sources.

    Never log, print, serialise, or otherwise persist an instance of this
    class or its fields outside of ingest.py's file-discovery step.
    """

    source_a_dir: Path
    source_b_dir: Path


def _load_local_env_file(project_root: Path) -> None:
    """Populate os.environ from a local ``.env`` file, if present.

    Minimal parser (KEY=VALUE per line, '#' comments) so the project does
    not need an extra dependency just for local path configuration. Values
    already set in the environment take precedence and are not overwritten.
    """
    env_path = project_root / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def get_raw_source_paths() -> RawSourcePaths:
    """Resolve the raw folder locations for Source A / Source B.

    Reads ``VACANCY_SOURCE_A_DIR`` and ``VACANCY_SOURCE_B_DIR`` from the
    environment (falling back to a local, gitignored ``.env`` file at the
    project root). Raises if either is unset — there is deliberately no
    hardcoded default, so the real folder locations never need to appear
    in this repository.
    """
    project_root = Path(__file__).resolve().parents[2]
    _load_local_env_file(project_root)

    source_a = os.environ.get("VACANCY_SOURCE_A_DIR")
    source_b = os.environ.get("VACANCY_SOURCE_B_DIR")
    if not source_a or not source_b:
        raise RuntimeError(
            "VACANCY_SOURCE_A_DIR and VACANCY_SOURCE_B_DIR must both be set "
            "(e.g. in a local .env file at the project root, see "
            "README.md) to point at the two raw data folders."
        )
    return RawSourcePaths(source_a_dir=Path(source_a), source_b_dir=Path(source_b))


def iter_labelled_source_dirs(paths: RawSourcePaths) -> tuple[tuple[str, Path], ...]:
    """Return ((anonymised_label, directory), ...) pairs for iteration.

    This is the single point where a raw directory is bound to its
    anonymised label; every downstream module receives only the label.
    """
    return (
        (SOURCE_A, paths.source_a_dir),
        (SOURCE_B, paths.source_b_dir),
    )


# --------------------------------------------------------------------------
# Project paths (not confidential — safe to hardcode/commit).
# --------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
FIGURES_DIR = OUTPUTS_DIR / "figures"
CLEANED_CSV_PATH = OUTPUTS_DIR / "vacancies_cleaned.csv"
EDA_SUMMARY_JSON_PATH = OUTPUTS_DIR / "eda_summary.json"
FINGERPRINT_STATE_DIR = OUTPUTS_DIR / "_fingerprint_state"

# Chunk size (rows) used for streaming reads/writes throughout the pipeline.
DEFAULT_CHUNK_SIZE = 200_000
