"""Pipeline orchestration: Pass 1 (fingerprint build) then Pass 2 (label +
write the cleaned dataset).

Both passes are resumable and chunked, so a run interrupted partway
through the raw corpus — or re-run later after Texterous adds new weekly
files — can pick up where it left off instead of reprocessing everything:

- Pass 1 checkpoints ``fingerprint.Pass1State`` (including which files
  have already been folded in) to disk every ``checkpoint_every_files``
  files.
- Pass 2 only commits a file's rows to the cleaned CSV once every chunk of
  that file has been labelled, and records the file as done in a small
  progress file — so a crash mid-file never leaves partial rows behind
  for the next run to duplicate.

Week indices (see ``fingerprint.build_week_index``) are derived from the
full set of snapshot dates discovered on disk at the start of ``run()``.
Because new weekly files are always appended chronologically after the
existing ones, indices assigned to already-processed weeks stay stable
across runs even as the corpus grows.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from . import config, features, fingerprint, ingest

PASS1_STATE_PATH = config.FINGERPRINT_STATE_DIR / "pass1_state.pkl"
PASS2_PROGRESS_PATH = config.FINGERPRINT_STATE_DIR / "pass2_progress.json"


@dataclass
class PipelineResult:
    total_files: int
    rows_written_this_run: int
    cleaned_csv_path: Path


def _load_pass2_progress() -> set[str]:
    if not PASS2_PROGRESS_PATH.exists():
        return set()
    return set(json.loads(PASS2_PROGRESS_PATH.read_text(encoding="utf-8")))


def _save_pass2_progress(processed: set[str]) -> None:
    PASS2_PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PASS2_PROGRESS_PATH.write_text(json.dumps(sorted(processed)), encoding="utf-8")


def reset_checkpoints() -> None:
    """Discard Pass 1/2 checkpoints and any partially-written cleaned CSV.

    Use this to force a full, from-scratch re-run instead of resuming.
    """
    if PASS1_STATE_PATH.exists():
        PASS1_STATE_PATH.unlink()
    if PASS2_PROGRESS_PATH.exists():
        PASS2_PROGRESS_PATH.unlink()
    if config.CLEANED_CSV_PATH.exists():
        config.CLEANED_CSV_PATH.unlink()


def run_pass1(
    source_files: list[ingest.SourceFile],
    week_index: dict[date, int],
    chunk_size: int = config.DEFAULT_CHUNK_SIZE,
    checkpoint_every_files: int = 8,
) -> fingerprint.Pass1State:
    """Stream every file once, building the fingerprint week-bitmask and
    within-week counts. Skips files already recorded as processed."""
    state = fingerprint.load_state(PASS1_STATE_PATH)
    files_since_checkpoint = 0

    for source_file in source_files:
        if source_file.file_id in state.processed_file_ids:
            continue
        for raw_chunk in ingest.iter_file_chunks(source_file, chunk_size=chunk_size):
            engineered = features.engineer_features(raw_chunk)
            fingerprint.update_state(state, engineered, week_index)
        state.processed_file_ids.add(source_file.file_id)
        files_since_checkpoint += 1
        if files_since_checkpoint >= checkpoint_every_files:
            fingerprint.save_state(state, PASS1_STATE_PATH)
            files_since_checkpoint = 0

    fingerprint.save_state(state, PASS1_STATE_PATH)
    return state


def run_pass2(
    source_files: list[ingest.SourceFile],
    state: fingerprint.Pass1State,
    week_index: dict[date, int],
    chunk_size: int = config.DEFAULT_CHUNK_SIZE,
) -> int:
    """Stream every file a second time, label it, and append it to the
    cleaned CSV. Skips files already recorded as written. Returns the
    number of rows written during this call (not the running total)."""
    processed = _load_pass2_progress()
    write_header = not (config.CLEANED_CSV_PATH.exists() and config.CLEANED_CSV_PATH.stat().st_size > 0)
    rows_written = 0

    for source_file in source_files:
        if source_file.file_id in processed:
            continue
        file_chunks: list[pd.DataFrame] = []
        for raw_chunk in ingest.iter_file_chunks(source_file, chunk_size=chunk_size):
            engineered = features.engineer_features(raw_chunk)
            labelled = fingerprint.label_chunk(engineered, state, week_index)
            file_chunks.append(labelled)
        file_frame = pd.concat(file_chunks, ignore_index=True)

        config.CLEANED_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
        file_frame.to_csv(config.CLEANED_CSV_PATH, mode="a", header=write_header, index=False)
        write_header = False

        rows_written += len(file_frame)
        processed.add(source_file.file_id)
        _save_pass2_progress(processed)

    return rows_written


def run(
    chunk_size: int = config.DEFAULT_CHUNK_SIZE,
    resume: bool = True,
    checkpoint_every_files: int = 8,
) -> PipelineResult:
    """Run the full pipeline: discover files, Pass 1, Pass 2.

    With ``resume=True`` (the default), a previous partial run's
    checkpoints are reused so already-processed files are not redone.
    With ``resume=False``, all checkpoints and any partial cleaned CSV are
    discarded first, forcing a from-scratch run.
    """
    if not resume:
        reset_checkpoints()

    paths = config.get_raw_source_paths()
    source_files = ingest.discover_source_files(paths)
    if not source_files:
        raise RuntimeError("No raw parquet files discovered under the configured source directories.")

    week_index = fingerprint.build_week_index(f.snapshot_date for f in source_files)

    state = run_pass1(
        source_files,
        week_index,
        chunk_size=chunk_size,
        checkpoint_every_files=checkpoint_every_files,
    )

    incomplete = [f.file_id for f in source_files if f.file_id not in state.processed_file_ids]
    if incomplete:
        raise RuntimeError(
            f"Pass 1 did not complete for {len(incomplete)} file(s) — rerun to resume."
        )

    rows_written_this_run = run_pass2(source_files, state, week_index, chunk_size=chunk_size)

    return PipelineResult(
        total_files=len(source_files),
        rows_written_this_run=rows_written_this_run,
        cleaned_csv_path=config.CLEANED_CSV_PATH,
    )
