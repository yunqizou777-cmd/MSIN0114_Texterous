"""Unit tests for feature engineering, using small synthetic DataFrames."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vacancy_pipeline import config, features


def _raw_chunk() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "title": [
                "Koch/Köchin (m/w/d)",
                config.TITLE_MISSING_PLACEHOLDER,
                "Vollanzeige des Stellenangebots",  # same as placeholder, sanity duplicate
                "Bäcker (w/m)",
            ],
            "company": ["Gasthaus Huber", None, None, "Bäckerei Mayer"],
            "region": ["Wien", "Steiermark", "Österreich", "Tirol"],
            "district": ["Wien(Stadt)", "Graz Stadt", "Österreich", "Innsbruck-Stadt"],
            "category": ["Tourismus, Gastgewerbe, Freizeit", "92", None, "Handel, Logistik, Verkehr"],
            "number": [1, 2, 1, None],
            "arbeitszeit": ["Ganztags", None, None, "Teilzeit"],
            "source_anonymised": [config.SOURCE_A, config.SOURCE_A, config.SOURCE_B, config.SOURCE_B],
            "vacancy_type": [
                config.STANDARD_VACANCY_TAG,
                config.STANDARD_VACANCY_TAG,
                config.APPRENTICESHIP_VACANCY_TAG,
                config.STANDARD_VACANCY_TAG,
            ],
            "snapshot_date": pd.to_datetime(
                ["2025-08-07", "2025-08-07", "2025-08-07", "2025-08-14"]
            ),
        }
    )


class TestEngineerFeatures:
    def test_output_columns(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert list(result.columns) == features.OUTPUT_COLUMNS

    def test_snapshot_month(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert result["snapshot_month"].tolist() == ["2025-08", "2025-08", "2025-08", "2025-08"]

    def test_title_missing_flags_only_placeholder_rows(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert result["title_missing"].tolist() == [0, 1, 1, 0]

    def test_is_placeholder_flags_structural_row(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert result["is_placeholder"].tolist() == [0, 0, 1, 0]

    def test_fp_key_null_for_title_missing_or_placeholder(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert pd.isna(result.loc[1, "fp_key"])
        assert pd.isna(result.loc[2, "fp_key"])

    def test_fp_key_present_for_fingerprintable_rows(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert isinstance(result.loc[0, "fp_key"], str) and len(result.loc[0, "fp_key"]) == 40
        assert isinstance(result.loc[3, "fp_key"], str)

    def test_fp_key_deterministic_and_sensitive_to_inputs(self) -> None:
        chunk = _raw_chunk()
        result = features.engineer_features(chunk)
        # Same (source, title, company, district) => same fp_key.
        chunk2 = _raw_chunk()
        result2 = features.engineer_features(chunk2)
        assert result.loc[0, "fp_key"] == result2.loc[0, "fp_key"]
        # Different rows with different titles/companies => different fp_key.
        assert result.loc[0, "fp_key"] != result.loc[3, "fp_key"]

    def test_number_defaults_to_one_when_missing(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert result["number"].tolist() == [1, 2, 1, 1]

    def test_employment_type_respects_vacancy_type_and_missing(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert result["employment_type_clean"].tolist() == [
            "Full-time",
            config.EMPLOYMENT_TYPE_NOT_REPORTED,
            config.EMPLOYMENT_TYPE_APPRENTICESHIP,
            "Part-time",
        ]

    def test_state_clean_blank_for_placeholder_row(self) -> None:
        result = features.engineer_features(_raw_chunk())
        assert result.loc[2, "state_clean"] == ""
        assert result.loc[0, "state_clean"] == "Wien"
