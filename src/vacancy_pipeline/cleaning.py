"""Field-level cleaning functions.

Each function operates on a single raw value (or a small set of related
raw values) and returns the cleaned value. ``features.py`` wires these
together over a full DataFrame. Behaviour here mirrors the dissertation's
Table 1 (data dictionary) and Section 3.5 exactly — see
docs/cleaning_rules.md for the narrative version of each rule, including
which rules are stated modelling assumptions rather than verified facts.
"""

from __future__ import annotations

import re

import pandas as pd

from . import config

_WHITESPACE_RE = re.compile(r"\s+")

# "Stadt" (city) suffix, in any of the three inconsistent raw formats:
# "X Stadt", "X(Stadt)", "X-Stadt" — plus the prefix form "Stadt X" used
# for a few statutory cities. All are harmonised to a single "X (Stadt)"
# format. Land ("rural surrounding district") variants are left untouched;
# the dissertation only specifies harmonisation for the Stadt suffix.
_DISTRICT_STADT_PREFIX_RE = re.compile(r"^Stadt\s+(.+)$")
_DISTRICT_STADT_SUFFIX_RE = re.compile(r"^(.+?)(?:\s+Stadt|-Stadt|\(Stadt\))$")

# Bare labels (no Stadt/Land qualifier) that are, as a stated modelling
# assumption, treated as referring to the city district rather than the
# surrounding rural district. Only Wien and Wiener Neustadt are covered —
# see docs/cleaning_rules.md.
_BARE_CITY_DISTRICTS = {"Wien", "Wiener Neustadt"}


def state_clean(region_raw: object, is_placeholder: bool) -> str:
    """Trim the region (Bundesland) field.

    Structurally malformed placeholder records (see ``is_placeholder``)
    are left blank here rather than being treated as a valid Austrian
    state, since their raw region value is itself a generic placeholder,
    not a real Bundesland.
    """
    if is_placeholder:
        return ""
    if region_raw is None or (isinstance(region_raw, float) and pd.isna(region_raw)):
        return ""
    return str(region_raw).strip()


def district_clean(district_raw: object) -> str:
    """Harmonise inconsistent city ("Stadt") suffix formats.

    Merges "X Stadt", "X(Stadt)", "X-Stadt", and the prefix form "Stadt X"
    into a single "X (Stadt)" format. A bare "Wien" or "Wiener Neustadt"
    label (no Stadt/Land qualifier) is treated as the city district — a
    stated modelling assumption, not a verified fact (see
    docs/cleaning_rules.md). Bare labels for other statutory cities (e.g.
    "Graz", "Linz", "Innsbruck") are intentionally left unmodified, since
    the dissertation only specifies this treatment for Wien and Wiener
    Neustadt. "Land" (rural) variants are left unmodified.
    """
    if district_raw is None or (isinstance(district_raw, float) and pd.isna(district_raw)):
        return ""
    text = str(district_raw).strip()
    if not text:
        return text

    prefix_match = _DISTRICT_STADT_PREFIX_RE.match(text)
    if prefix_match:
        return f"{prefix_match.group(1).strip()} (Stadt)"

    suffix_match = _DISTRICT_STADT_SUFFIX_RE.match(text)
    if suffix_match:
        return f"{suffix_match.group(1).strip()} (Stadt)"

    if text in _BARE_CITY_DISTRICTS:
        return f"{text} (Stadt)"

    return text


def industry_clean(category_raw: object) -> str:
    """Keep German-language industry labels as-is; bucket numeric codes.

    Where the raw category field is a numeric code instead of a label, it
    is bucketed as "Unclassified (numeric code)" so the records stay
    visible in industry-level analysis rather than being dropped.
    """
    if category_raw is None or (isinstance(category_raw, float) and pd.isna(category_raw)):
        return config.INDUSTRY_UNCLASSIFIED_LABEL
    text = str(category_raw).strip()
    if not text:
        return config.INDUSTRY_UNCLASSIFIED_LABEL
    if text.isdigit():
        return config.INDUSTRY_UNCLASSIFIED_LABEL
    return text


def employment_type_clean(vacancy_type: str, arbeitszeit_raw: object) -> str:
    """Map vacancy type / raw working-time field to a cleaned employment type.

    Every apprenticeship-file (lehrstellen) record is "Apprenticeship".
    For standard vacancies, the reported working-time value is mapped via
    ``config.EMPLOYMENT_TYPE_MAP``; anything else — including a genuinely
    missing value — is "Not reported". Nothing is imputed. Source A does
    not populate the working-time field at all for standard vacancies, so
    every Source A standard-vacancy record is "Not reported" as a
    structural consequence of that source's coverage, not a random gap
    (see docs/cleaning_rules.md).
    """
    if vacancy_type == config.APPRENTICESHIP_VACANCY_TAG:
        return config.EMPLOYMENT_TYPE_APPRENTICESHIP
    if arbeitszeit_raw is None or (isinstance(arbeitszeit_raw, float) and pd.isna(arbeitszeit_raw)):
        return config.EMPLOYMENT_TYPE_NOT_REPORTED
    text = str(arbeitszeit_raw).strip()
    return config.EMPLOYMENT_TYPE_MAP.get(text, config.EMPLOYMENT_TYPE_NOT_REPORTED)


def _normalise_case(text: str) -> str:
    """Title-case a fully upper-case string; leave mixed-case text as-is.

    German job titles routinely use meaningful internal capitalisation
    (e.g. "LagerarbeiterIn") that a blanket ``.title()`` call would
    destroy. Only strings that are entirely upper-case (a minority scrape
    artefact on one source) are re-cased.
    """
    letters = [ch for ch in text if ch.isalpha()]
    if letters and all(ch.isupper() for ch in letters):
        return text.title()
    return text


def job_title_clean(title_raw: object) -> str:
    """Strip gender-marker suffixes and normalise whitespace/case.

    Removes patterns like "(m/w/d)", "(w/m)", "(m/w)" (case-insensitive),
    collapses repeated whitespace, and re-cases strings that were entirely
    upper-case in the raw data.
    """
    if title_raw is None or (isinstance(title_raw, float) and pd.isna(title_raw)):
        return ""
    text = config.GENDER_MARKER_PATTERN.sub("", str(title_raw))
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return _normalise_case(text)


def company_clean(company_raw: object) -> str:
    """Trim whitespace; missing company becomes an empty string.

    Not part of the dissertation's Table 1 in its own right, but required
    to build ``fp_key`` (see features.py), so it is cleaned the same way.
    """
    if company_raw is None or (isinstance(company_raw, float) and pd.isna(company_raw)):
        return ""
    return str(company_raw).strip()


def title_missing_flag(title_raw: object) -> int:
    """Flag (1/0) records whose raw title is the scraper's generic placeholder.

    The placeholder string (``config.TITLE_MISSING_PLACEHOLDER``) is
    written by one source's scraper when it fails to capture the real
    title and company. Flagged records keep every other field and remain
    in volume/regional/industry analysis, but are excluded from
    job-title-level analysis and from fingerprinting.
    """
    if title_raw is None or (isinstance(title_raw, float) and pd.isna(title_raw)):
        return 0
    return int(str(title_raw).strip() == config.TITLE_MISSING_PLACEHOLDER)


def is_placeholder_flag(region_raw: object, district_raw: object) -> int:
    """Flag (1/0) structurally malformed scrape artefacts.

    A handful of records have both region and district collapsed to the
    generic placeholder value "Österreich" (i.e. the country name, not a
    real Bundesland/Bezirk), with no company recorded. These are excluded
    from every statistic and from fingerprinting.
    """
    region_text = "" if region_raw is None or (isinstance(region_raw, float) and pd.isna(region_raw)) else str(region_raw).strip()
    district_text = "" if district_raw is None or (isinstance(district_raw, float) and pd.isna(district_raw)) else str(district_raw).strip()
    return int(
        region_text == config.STRUCTURAL_PLACEHOLDER_VALUE
        and district_text == config.STRUCTURAL_PLACEHOLDER_VALUE
    )
