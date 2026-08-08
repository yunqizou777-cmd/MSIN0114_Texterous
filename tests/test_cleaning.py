"""Unit tests for field-level cleaning functions, using small synthetic
values only — never the real (confidential) vacancy data."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vacancy_pipeline import cleaning, config


class TestDistrictClean:
    def test_harmonises_paren_suffix(self) -> None:
        assert cleaning.district_clean("Wien(Stadt)") == "Wien (Stadt)"

    def test_harmonises_space_suffix(self) -> None:
        assert cleaning.district_clean("Graz Stadt") == "Graz (Stadt)"

    def test_harmonises_hyphen_suffix(self) -> None:
        assert cleaning.district_clean("Innsbruck-Stadt") == "Innsbruck (Stadt)"

    def test_harmonises_prefix_form(self) -> None:
        assert cleaning.district_clean("Stadt Linz") == "Linz (Stadt)"

    def test_prefix_and_suffix_forms_agree(self) -> None:
        assert cleaning.district_clean("Stadt Linz") == cleaning.district_clean("Linz Stadt")

    def test_bare_wien_treated_as_city(self) -> None:
        assert cleaning.district_clean("Wien") == "Wien (Stadt)"

    def test_bare_wiener_neustadt_treated_as_city(self) -> None:
        assert cleaning.district_clean("Wiener Neustadt") == "Wiener Neustadt (Stadt)"

    def test_land_variant_untouched(self) -> None:
        assert cleaning.district_clean("Innsbruck-Land") == "Innsbruck-Land"
        assert cleaning.district_clean("Krems(Land)") == "Krems(Land)"

    def test_other_bare_city_left_unmodified(self) -> None:
        # Only Wien / Wiener Neustadt get the bare-label assumption.
        assert cleaning.district_clean("Graz") == "Graz"

    def test_missing_value(self) -> None:
        assert cleaning.district_clean(None) == ""


class TestEmploymentTypeClean:
    def test_apprenticeship_file_always_apprenticeship(self) -> None:
        assert (
            cleaning.employment_type_clean(config.APPRENTICESHIP_VACANCY_TAG, "Ganztags")
            == config.EMPLOYMENT_TYPE_APPRENTICESHIP
        )
        assert (
            cleaning.employment_type_clean(config.APPRENTICESHIP_VACANCY_TAG, None)
            == config.EMPLOYMENT_TYPE_APPRENTICESHIP
        )

    def test_standard_full_time(self) -> None:
        assert cleaning.employment_type_clean(config.STANDARD_VACANCY_TAG, "Ganztags") == "Full-time"

    def test_standard_part_time(self) -> None:
        assert cleaning.employment_type_clean(config.STANDARD_VACANCY_TAG, "Teilzeit") == "Part-time"

    def test_standard_full_or_part_time(self) -> None:
        assert (
            cleaning.employment_type_clean(config.STANDARD_VACANCY_TAG, "Ganztags oder Teilzeit")
            == "Full-time or part-time"
        )

    def test_standard_missing_not_reported(self) -> None:
        assert (
            cleaning.employment_type_clean(config.STANDARD_VACANCY_TAG, None)
            == config.EMPLOYMENT_TYPE_NOT_REPORTED
        )

    def test_standard_unrecognised_value_not_reported(self) -> None:
        assert (
            cleaning.employment_type_clean(config.STANDARD_VACANCY_TAG, "Unbekannt")
            == config.EMPLOYMENT_TYPE_NOT_REPORTED
        )

    def test_no_imputation(self) -> None:
        # A missing value must never be silently mapped to Full-time/Part-time.
        result = cleaning.employment_type_clean(config.STANDARD_VACANCY_TAG, None)
        assert result not in ("Full-time", "Part-time", "Full-time or part-time")


class TestJobTitleClean:
    def test_strips_mwd_marker(self) -> None:
        assert cleaning.job_title_clean("Bäcker (m/w/d)") == "Bäcker"

    def test_strips_wm_marker(self) -> None:
        assert cleaning.job_title_clean("Verkäufer (w/m)") == "Verkäufer"

    def test_collapses_whitespace(self) -> None:
        assert cleaning.job_title_clean("Koch   /  Köchin  ") == "Koch / Köchin"

    def test_uppercase_title_is_recased(self) -> None:
        assert cleaning.job_title_clean("IT-SUPPORT TECHNIKER") == "It-Support Techniker"

    def test_mixed_case_title_preserved(self) -> None:
        assert cleaning.job_title_clean("LagerarbeiterIn") == "LagerarbeiterIn"

    def test_missing_title(self) -> None:
        assert cleaning.job_title_clean(None) == ""


class TestTitleMissingFlag:
    def test_flags_placeholder(self) -> None:
        assert cleaning.title_missing_flag(config.TITLE_MISSING_PLACEHOLDER) == 1

    def test_does_not_flag_real_title(self) -> None:
        assert cleaning.title_missing_flag("Koch/Köchin") == 0

    def test_does_not_flag_missing_value(self) -> None:
        assert cleaning.title_missing_flag(None) == 0


class TestIsPlaceholderFlag:
    def test_flags_structural_placeholder(self) -> None:
        assert cleaning.is_placeholder_flag("Österreich", "Österreich") == 1

    def test_does_not_flag_real_region(self) -> None:
        assert cleaning.is_placeholder_flag("Wien", "Wien(Stadt)") == 0

    def test_partial_match_not_flagged(self) -> None:
        # Only region == district == placeholder counts as structurally malformed.
        assert cleaning.is_placeholder_flag("Österreich", "Wien(Stadt)") == 0


class TestIndustryClean:
    def test_keeps_text_label(self) -> None:
        label = "Handel, Logistik, Verkehr"
        assert cleaning.industry_clean(label) == label

    def test_numeric_code_bucketed(self) -> None:
        assert cleaning.industry_clean("92") == config.INDUSTRY_UNCLASSIFIED_LABEL

    def test_missing_value_bucketed(self) -> None:
        assert cleaning.industry_clean(None) == config.INDUSTRY_UNCLASSIFIED_LABEL


class TestStateClean:
    def test_trims_whitespace(self) -> None:
        assert cleaning.state_clean("  Wien  ", is_placeholder=False) == "Wien"

    def test_placeholder_row_left_blank(self) -> None:
        assert cleaning.state_clean("Österreich", is_placeholder=True) == ""
