"""Two-pass duplicate and persistence detection.

Persistence detection needs to know, for every fingerprint, which weeks it
appears in *before* any single row can be labelled — a single streaming
pass cannot answer "how many weeks has this posting been seen in?" while
it is still partway through the observation window. So this module splits
the work in two:

Pass 1 (``update_state``) streams every fingerprintable record once and
builds, per fingerprint: a bitmask of which week indices it was seen in,
and a count of how many times it appeared within each individual week
(for within-week duplicate detection).

Pass 2 (``label_chunk``) streams the records again and looks each
fingerprint up in the Pass 1 structures to emit ``weeks_observed``,
``duplicate_flag``, and ``persistence_flag``.

Both passes are resumable: ``Pass1State`` tracks which source files have
already been folded into it, and can be pickled to / loaded from disk so a
run that is interrupted partway through the (large) raw corpus can pick up
where it left off rather than reprocessing everything.
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable

import pandas as pd

from . import config


def build_week_index(snapshot_dates: Iterable[date]) -> dict[date, int]:
    """Map each distinct snapshot date to a stable week index (0-based).

    Must be built once from the full set of snapshot dates discovered
    across both sources and reused identically by both passes.
    """
    ordered = sorted(set(snapshot_dates))
    return {snapshot_date: index for index, snapshot_date in enumerate(ordered)}


@dataclass
class Pass1State:
    """Accumulated Pass 1 state: fingerprint -> week bitmask, and
    (fingerprint, week index) -> within-week row count.
    """

    weeks_bitmask: dict[str, int] = field(default_factory=dict)
    week_counts: dict[tuple[str, int], int] = field(default_factory=dict)
    processed_file_ids: set[str] = field(default_factory=set)

    def weeks_observed(self, fp_key: str) -> int:
        return bin(self.weeks_bitmask.get(fp_key, 0)).count("1")

    def within_week_count(self, fp_key: str, week_index: int) -> int:
        return self.week_counts.get((fp_key, week_index), 0)


def new_state() -> Pass1State:
    return Pass1State()


def save_state(state: Pass1State, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("wb") as fh:
        pickle.dump(state, fh, protocol=pickle.HIGHEST_PROTOCOL)
    tmp_path.replace(path)  # atomic on POSIX: a crash mid-write can't corrupt the checkpoint.


def load_state(path: Path) -> Pass1State:
    if not path.exists():
        return new_state()
    with path.open("rb") as fh:
        return pickle.load(fh)


def update_state(state: Pass1State, chunk: pd.DataFrame, week_index: dict[date, int]) -> None:
    """Fold one engineered chunk (from features.engineer_features) into Pass 1 state.

    Rows with a null ``fp_key`` (title-missing or structurally malformed
    records) are skipped — they are excluded from fingerprinting entirely.
    """
    fingerprintable = chunk[chunk["fp_key"].notna()]
    for fp_key, snapshot_date in zip(fingerprintable["fp_key"], fingerprintable["snapshot_date"]):
        week = week_index[snapshot_date.date() if hasattr(snapshot_date, "date") else snapshot_date]
        state.weeks_bitmask[fp_key] = state.weeks_bitmask.get(fp_key, 0) | (1 << week)
        key = (fp_key, week)
        state.week_counts[key] = state.week_counts.get(key, 0) + 1


def label_chunk(chunk: pd.DataFrame, state: Pass1State, week_index: dict[date, int]) -> pd.DataFrame:
    """Pass 2: attach weeks_observed / duplicate_flag / persistence_flag.

    Records excluded from fingerprinting (null ``fp_key``) get null — not
    zero — for all three columns, so "no fingerprint" is never confused
    with "fingerprint seen exactly once".
    """
    labelled = chunk.copy()
    fingerprintable_mask = labelled["fp_key"].notna()

    weeks_observed = pd.Series(pd.NA, index=labelled.index, dtype="Int64")
    duplicate_flag = pd.Series(pd.NA, index=labelled.index, dtype="Int64")
    persistence_flag = pd.Series(pd.NA, index=labelled.index, dtype="Int64")

    sub = labelled.loc[fingerprintable_mask]
    n_weeks_values = []
    duplicate_values = []
    persistence_values = []
    for fp_key, snapshot_date in zip(sub["fp_key"], sub["snapshot_date"]):
        week = week_index[snapshot_date.date() if hasattr(snapshot_date, "date") else snapshot_date]
        n_weeks = state.weeks_observed(fp_key)
        n_weeks_values.append(n_weeks)
        duplicate_values.append(int(state.within_week_count(fp_key, week) > 1))
        persistence_values.append(int(n_weeks > config.PERSISTENCE_THRESHOLD_WEEKS))

    weeks_observed.loc[fingerprintable_mask] = n_weeks_values
    duplicate_flag.loc[fingerprintable_mask] = duplicate_values
    persistence_flag.loc[fingerprintable_mask] = persistence_values

    labelled["weeks_observed"] = weeks_observed
    labelled["duplicate_flag"] = duplicate_flag
    labelled["persistence_flag"] = persistence_flag
    return labelled
