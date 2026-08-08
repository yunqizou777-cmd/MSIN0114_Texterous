"""Unit tests for the two-pass fingerprint logic, using a small,
hand-checked toy example rather than the real data.

Toy example (4 weeks, threshold lowered to 2 for a readable test):
  - fp "A" (a persistent posting): appears in week 0 (x2, a duplicate),
    week 1 (x1), and week 2 (x1) => weeks_observed=3, duplicate only in
    week 0.
  - fp "B" (a one-off posting): appears only in week 0 (x1) => weeks_observed=1,
    never a duplicate, never persistent.
  - one title-missing row and one structurally-malformed row (both with a
    null fp_key) that must never receive 0 for weeks_observed/duplicate_flag/
    persistence_flag — they must stay null.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vacancy_pipeline import config, fingerprint


WEEK0 = date(2025, 8, 7)
WEEK1 = date(2025, 8, 14)
WEEK2 = date(2025, 8, 21)
WEEK3 = date(2025, 8, 28)


def _toy_chunk() -> pd.DataFrame:
    rows = [
        # fp A, week 0, first copy
        {"fp_key": "A", "snapshot_date": pd.Timestamp(WEEK0)},
        # fp A, week 0, duplicate copy (same fingerprint, same week)
        {"fp_key": "A", "snapshot_date": pd.Timestamp(WEEK0)},
        # fp A, week 1
        {"fp_key": "A", "snapshot_date": pd.Timestamp(WEEK1)},
        # fp A, week 2
        {"fp_key": "A", "snapshot_date": pd.Timestamp(WEEK2)},
        # fp B, week 0, single occurrence
        {"fp_key": "B", "snapshot_date": pd.Timestamp(WEEK0)},
        # title-missing / placeholder rows: no fingerprint at all
        {"fp_key": pd.NA, "snapshot_date": pd.Timestamp(WEEK0)},
        {"fp_key": pd.NA, "snapshot_date": pd.Timestamp(WEEK1)},
    ]
    return pd.DataFrame(rows)


@pytest.fixture
def week_index() -> dict[date, int]:
    return fingerprint.build_week_index([WEEK0, WEEK1, WEEK2, WEEK3])


class TestBuildWeekIndex:
    def test_assigns_sequential_indices_in_date_order(self, week_index: dict[date, int]) -> None:
        assert week_index == {WEEK0: 0, WEEK1: 1, WEEK2: 2, WEEK3: 3}


class TestTwoPassLogic:
    def test_hand_checked_toy_example(self, week_index: dict[date, int], monkeypatch: pytest.MonkeyPatch) -> None:
        # Lower the persistence threshold to 2 for a compact, readable toy example.
        monkeypatch.setattr(config, "PERSISTENCE_THRESHOLD_WEEKS", 2)

        chunk = _toy_chunk()
        state = fingerprint.new_state()
        fingerprint.update_state(state, chunk, week_index)
        labelled = fingerprint.label_chunk(chunk, state, week_index)

        # fp A: seen in weeks 0, 1, 2 => weeks_observed == 3.
        fp_a_rows = labelled[labelled["fp_key"] == "A"]
        assert (fp_a_rows["weeks_observed"] == 3).all()
        # fp A appears twice in week 0 => both week-0 rows are duplicates.
        week0_a = fp_a_rows[fp_a_rows["snapshot_date"] == pd.Timestamp(WEEK0)]
        assert (week0_a["duplicate_flag"] == 1).all()
        # fp A's week-1 and week-2 rows are not within-week duplicates.
        later_a = fp_a_rows[fp_a_rows["snapshot_date"] != pd.Timestamp(WEEK0)]
        assert (later_a["duplicate_flag"] == 0).all()
        # weeks_observed (3) > threshold (2) => persistent.
        assert (fp_a_rows["persistence_flag"] == 1).all()

        # fp B: seen in exactly 1 week, alone => not a duplicate, not persistent.
        fp_b_row = labelled[labelled["fp_key"] == "B"].iloc[0]
        assert fp_b_row["weeks_observed"] == 1
        assert fp_b_row["duplicate_flag"] == 0
        assert fp_b_row["persistence_flag"] == 0

        # Null-fp_key rows must stay null, never 0.
        null_fp_rows = labelled[labelled["fp_key"].isna()]
        assert null_fp_rows["weeks_observed"].isna().all()
        assert null_fp_rows["duplicate_flag"].isna().all()
        assert null_fp_rows["persistence_flag"].isna().all()

    def test_default_persistence_threshold_is_four(self) -> None:
        assert config.PERSISTENCE_THRESHOLD_WEEKS == 4

    def test_weeks_observed_at_default_threshold_not_persistent(self, week_index: dict[date, int]) -> None:
        # A fingerprint observed in exactly 4 weeks (== threshold) must NOT
        # be flagged persistent — the rule is strictly greater-than.
        chunk = pd.DataFrame(
            {
                "fp_key": ["A", "A", "A", "A"],
                "snapshot_date": [pd.Timestamp(d) for d in (WEEK0, WEEK1, WEEK2, WEEK3)],
            }
        )
        state = fingerprint.new_state()
        fingerprint.update_state(state, chunk, week_index)
        labelled = fingerprint.label_chunk(chunk, state, week_index)
        assert (labelled["weeks_observed"] == 4).all()
        assert (labelled["persistence_flag"] == 0).all()


class TestResumability:
    def test_state_round_trips_through_disk(self, tmp_path: Path, week_index: dict[date, int]) -> None:
        chunk = _toy_chunk()
        state = fingerprint.new_state()
        fingerprint.update_state(state, chunk, week_index)
        state.processed_file_ids.add("Source A|stellen|2025-08-07")

        state_path = tmp_path / "pass1_state.pkl"
        fingerprint.save_state(state, state_path)
        reloaded = fingerprint.load_state(state_path)

        assert reloaded.weeks_bitmask == state.weeks_bitmask
        assert reloaded.week_counts == state.week_counts
        assert reloaded.processed_file_ids == state.processed_file_ids

    def test_load_state_missing_file_returns_fresh_state(self, tmp_path: Path) -> None:
        state = fingerprint.load_state(tmp_path / "does_not_exist.pkl")
        assert state.weeks_bitmask == {}
        assert state.processed_file_ids == set()

    def test_resuming_pass1_from_partial_state_matches_running_in_one_go(
        self, week_index: dict[date, int]
    ) -> None:
        chunk = _toy_chunk()
        first_half, second_half = chunk.iloc[:4], chunk.iloc[4:]

        # Simulate two separate runs, folding in one half of the data each time.
        resumed_state = fingerprint.new_state()
        fingerprint.update_state(resumed_state, first_half, week_index)
        fingerprint.update_state(resumed_state, second_half, week_index)

        one_shot_state = fingerprint.new_state()
        fingerprint.update_state(one_shot_state, chunk, week_index)

        assert resumed_state.weeks_bitmask == one_shot_state.weeks_bitmask
        assert resumed_state.week_counts == one_shot_state.week_counts
