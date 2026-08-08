"""File discovery and memory-bounded reading of the raw parquet snapshots.

Design note on chunking: unlike CSV, parquet has no native "read N rows at
a time" API in pandas, so this module chunks at two levels instead:

1. File-level streaming — the 128 raw files (one per source, vacancy type,
   and weekly snapshot) are processed one at a time. Each file holds a
   single week's records for a single source and vacancy type (tens of
   thousands of rows), so reading one file fully into memory is itself
   memory-bounded relative to the ~4.6M-row corpus.
2. In-file slicing — if a single file's row count still exceeds
   ``chunk_size``, it is sliced into sub-chunks with ``DataFrame.iloc``
   before being handed to the caller.

Either way, the full dataset is never materialised as one in-memory
DataFrame; callers (see pipeline.py) consume one bounded chunk at a time.

This module is the only place, besides config.py, that touches the raw
source directories. It converts every record to the anonymised
``source_anonymised`` label immediately on read and drops any raw column
that mirrors the confidential source identity, so no downstream module
ever sees which raw folder a record came from.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterator

import pandas as pd

from . import config


@dataclass(frozen=True)
class SourceFile:
    """One discovered raw file, already tagged with its anonymised source."""

    source_anonymised: str
    vacancy_type: str
    snapshot_date: date
    path: Path

    @property
    def file_id(self) -> str:
        """Stable identifier used for resumability checkpoints."""
        return f"{self.source_anonymised}|{self.vacancy_type}|{self.snapshot_date.isoformat()}"


def parse_filename(filename: str) -> tuple[date, str]:
    """Parse ``snapshot_date`` and ``vacancy_type`` out of a raw filename.

    Raises ValueError if the filename does not match the expected
    ``YYYY-MM-DD_stellen.parquet`` / ``YYYY-MM-DD_lehrstellen.parquet`` pattern.
    """
    match = config.FILENAME_PATTERN.match(filename)
    if not match:
        raise ValueError(f"Filename does not match expected pattern: {filename!r}")
    snapshot_date = date.fromisoformat(match.group("snapshot_date"))
    vacancy_type = match.group("vacancy_type")
    return snapshot_date, vacancy_type


def discover_source_files(paths: config.RawSourcePaths) -> list[SourceFile]:
    """Discover and label every raw parquet file across both sources.

    Returns files sorted by snapshot date, then source, then vacancy type,
    so processing order is deterministic and reproducible across runs.
    """
    discovered: list[SourceFile] = []
    for label, directory in config.iter_labelled_source_dirs(paths):
        for candidate in sorted(directory.glob("*.parquet")):
            snapshot_date, vacancy_type = parse_filename(candidate.name)
            discovered.append(
                SourceFile(
                    source_anonymised=label,
                    vacancy_type=vacancy_type,
                    snapshot_date=snapshot_date,
                    path=candidate,
                )
            )
    discovered.sort(key=lambda f: (f.snapshot_date, f.source_anonymised, f.vacancy_type))
    return discovered


def read_source_file(source_file: SourceFile) -> pd.DataFrame:
    """Read one raw parquet file and tag it with anonymised metadata.

    Drops any raw column that mirrors the confidential source identity
    (see ``config.CONFIDENTIAL_RAW_COLUMNS``) and stamps every row with
    ``source_anonymised``, ``vacancy_type``, and ``snapshot_date`` derived
    from the filename — never from row content.
    """
    frame = pd.read_parquet(source_file.path)
    frame = frame.drop(columns=list(config.CONFIDENTIAL_RAW_COLUMNS), errors="ignore")
    frame["source_anonymised"] = source_file.source_anonymised
    frame["vacancy_type"] = source_file.vacancy_type
    frame["snapshot_date"] = pd.Timestamp(source_file.snapshot_date)
    return frame


def iter_file_chunks(
    source_file: SourceFile,
    chunk_size: int = config.DEFAULT_CHUNK_SIZE,
) -> Iterator[pd.DataFrame]:
    """Yield one file's rows as chunks bounded to ``chunk_size`` rows each.

    Callers that need per-file resumability (see pipeline.py) should drain
    this generator fully before marking the file as processed.
    """
    frame = read_source_file(source_file)
    if len(frame) <= chunk_size:
        yield frame
        return
    for start in range(0, len(frame), chunk_size):
        yield frame.iloc[start : start + chunk_size].reset_index(drop=True)


def iter_raw_chunks(
    source_files: list[SourceFile],
    chunk_size: int = config.DEFAULT_CHUNK_SIZE,
) -> Iterator[tuple[SourceFile, pd.DataFrame]]:
    """Yield ``(source_file, chunk)`` pairs, each bounded to ``chunk_size`` rows.

    Convenience wrapper over ``iter_file_chunks`` for callers (e.g. ad hoc
    profiling in notebooks) that want to stream the whole corpus without
    needing per-file resumability bookkeeping.
    """
    for source_file in source_files:
        for chunk in iter_file_chunks(source_file, chunk_size=chunk_size):
            yield source_file, chunk
