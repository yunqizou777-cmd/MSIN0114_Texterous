"""Exploratory data analysis over the cleaned dataset.

Reads ``outputs/vacancies_cleaned.csv`` in bounded chunks (never loading
the full ~4.6M-row file into memory at once), accumulates the summary
statistics needed for ``outputs/eda_summary.json``, and renders the 12
figures from those pre-aggregated counts — so plotting never needs the
full dataset in memory either.

All figures use English axis/title labels even though the underlying
category text (industry, region, job title) is German, per the
dissertation's Section 3.9. Job titles are the one field translated to
English for display (Figure 5); see ``JOB_TITLE_TRANSLATIONS`` below —
this is a small, manually curated lookup for the titles observed in this
dataset, not a machine translation pipeline, and falls back to the
original German text for any title not in the lookup.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from . import config

CHUNK_DTYPES = {
    "weeks_observed": "Int64",
    "duplicate_flag": "Int64",
    "persistence_flag": "Int64",
    "title_missing": "Int64",
    "is_placeholder": "Int64",
    "source_anonymised": "string",
    "vacancy_type": "string",
    "state_clean": "string",
    "district_clean": "string",
    "industry_clean": "string",
    "employment_type_clean": "string",
    "job_title_clean": "string",
    "company_clean": "string",
    "fp_key": "string",
    "snapshot_month": "string",
}

# Manually curated English labels for the job titles that appear most
# frequently in this dataset (see docstring above). Extend this table if
# the underlying data changes and a new title enters the top ranks.
JOB_TITLE_TRANSLATIONS: dict[str, str] = {
    "Lebensmittel- und Feinkostverkäuferin": "Grocery & Delicatessen Salesperson",
    "Lebensmittel- und Feinkostverkäufer": "Grocery & Delicatessen Salesperson",
    "Lebensmittel- und FeinkostverkäuferIn": "Grocery & Delicatessen Salesperson",
    "Einzelhandelskaufmann/-frau": "Retail Salesperson",
    "Koch/Köchin": "Cook",
    "Restaurantfachmann/-frau": "Restaurant Service Specialist",
    "Lagerarbeiterin": "Warehouse Worker",
    "Lagerarbeiter": "Warehouse Worker",
    "Raumpflegerin": "Cleaner",
    "Raumpfleger": "Cleaner",
    "Dipl. Gesundheits- Und Krankenpflegerin": "Registered Nurse",
    "Dipl. Gesundheits- und Krankenpflegerin": "Registered Nurse",
    "Produktionshilfskraft": "Production Helper",
    "Elektrotechnikerin Für Installations- Und Gebäudetechnik": "Electrical Technician (Building Services)",
    "Elektrotechniker für Installations- und Gebäudetechnik": "Electrical Technician (Building Services)",
    "Berufskraftfahrerin In Der Güterbeförderung": "Professional Truck Driver (Freight)",
    "Berufskraftfahrer in der Güterbeförderung": "Professional Truck Driver (Freight)",
    "Installations- Und Gebäudetechnikerin": "Building Services Technician",
    "Installations- und Gebäudetechniker": "Building Services Technician",
    "Küchenhilfskraft": "Kitchen Helper",
    "Automechanikerin": "Car Mechanic",
    "Automechaniker": "Car Mechanic",
    "Bürokaufmann/-frau": "Office Clerk",
    "Verkäuferin": "Salesperson",
    "Verkäufer": "Salesperson",
    "Reinigungskraft": "Cleaner",
    "Pflegeassistentin": "Nursing Assistant",
    "Pflegeassistent": "Nursing Assistant",
    "Lehre zum:zur Einzelhandelskaufmann:Einzelhandelskauffrau Schwerpunkt Lebensmittel": (
        "Retail Apprenticeship (Food Retail Focus)"
    ),
    "Lehrling im Einzelhandel": "Retail Apprentice",
    "Zusteller": "Delivery Driver",
    "Produktionsmitarbeiter": "Production Worker",
    "Senior Construction Manager:in im Anlagenbau": "Senior Construction Manager (Plant Engineering)",
    "Dipl. Gesundheits- und Krankenpfleger / DGKP - bis zu 4.400 € brutto + Zulagen": (
        "Registered Nurse (DGKP) — salary-advertised listing"
    ),
    "DGKP mit/ohne OP Erfahrung – bis zu 4.400 € brutto + Zulagen": (
        "Registered Nurse (DGKP), with/without OR experience"
    ),
    "Android App Entwickler , HALE electronic GmbH": "Android App Developer",
    "Karrierechance: Kundenberatung Region MITTE (mensch) - Quereinsteigende willkommen!": (
        "Customer Advisor, Central Region (career changers welcome)"
    ),
    "Betriebselektriker": "Industrial Electrician",
    "Chef de Partie": "Chef de Partie",
}


def translate_job_title(title: str) -> str:
    """English label for a cleaned job title, falling back to the original."""
    return JOB_TITLE_TRANSLATIONS.get(title, title)


@dataclass
class _Accumulator:
    total_rows: int = 0
    placeholder_count: int = 0
    title_missing_count: int = 0
    fingerprintable_count: int = 0
    duplicate_count: int = 0
    persistence_count: int = 0
    company_missing_count: int = 0

    by_source: Counter = field(default_factory=Counter)
    by_source_and_type: Counter = field(default_factory=Counter)
    by_vacancy_type: Counter = field(default_factory=Counter)
    by_month: Counter = field(default_factory=Counter)
    by_month_and_source: Counter = field(default_factory=Counter)
    by_state: Counter = field(default_factory=Counter)
    by_industry: Counter = field(default_factory=Counter)
    by_district: Counter = field(default_factory=Counter)
    by_employment_type: Counter = field(default_factory=Counter)
    title_missing_by_source: Counter = field(default_factory=Counter)
    employment_not_reported_by_source: Counter = field(default_factory=Counter)
    job_title_counts: Counter = field(default_factory=Counter)
    weeks_observed_hist: Counter = field(default_factory=Counter)
    industry_state_crosstab: Counter = field(default_factory=Counter)
    industry_employment_crosstab: Counter = field(default_factory=Counter)


def _accumulate_chunk(acc: _Accumulator, chunk: pd.DataFrame) -> None:
    acc.total_rows += len(chunk)
    acc.placeholder_count += int((chunk["is_placeholder"] == 1).sum())
    acc.title_missing_count += int((chunk["title_missing"] == 1).sum())
    acc.company_missing_count += int((chunk["company_clean"].fillna("") == "").sum())

    acc.by_source.update(chunk["source_anonymised"].value_counts().to_dict())
    acc.by_vacancy_type.update(chunk["vacancy_type"].value_counts().to_dict())
    acc.by_source_and_type.update(
        chunk.groupby(["source_anonymised", "vacancy_type"]).size().to_dict()
    )
    acc.by_month.update(chunk["snapshot_month"].value_counts().to_dict())
    acc.by_month_and_source.update(
        chunk.groupby(["snapshot_month", "source_anonymised"]).size().to_dict()
    )

    usable = chunk[chunk["is_placeholder"] == 0]
    acc.by_state.update(usable["state_clean"].value_counts().to_dict())
    acc.by_industry.update(usable["industry_clean"].value_counts().to_dict())
    acc.by_district.update(usable["district_clean"].value_counts().to_dict())
    acc.by_employment_type.update(usable["employment_type_clean"].value_counts().to_dict())
    acc.title_missing_by_source.update(
        usable.loc[usable["title_missing"] == 1, "source_anonymised"].value_counts().to_dict()
    )
    acc.employment_not_reported_by_source.update(
        usable.loc[
            usable["employment_type_clean"] == config.EMPLOYMENT_TYPE_NOT_REPORTED,
            "source_anonymised",
        ]
        .value_counts()
        .to_dict()
    )
    acc.industry_state_crosstab.update(
        usable.groupby(["industry_clean", "state_clean"]).size().to_dict()
    )
    acc.industry_employment_crosstab.update(
        usable.groupby(["industry_clean", "employment_type_clean"]).size().to_dict()
    )

    titleable = usable[usable["title_missing"] == 0]
    acc.job_title_counts.update(titleable["job_title_clean"].value_counts().to_dict())

    fingerprintable = chunk[chunk["fp_key"].notna()]
    acc.fingerprintable_count += len(fingerprintable)
    acc.duplicate_count += int((fingerprintable["duplicate_flag"] == 1).sum())
    acc.persistence_count += int((fingerprintable["persistence_flag"] == 1).sum())
    acc.weeks_observed_hist.update(fingerprintable["weeks_observed"].value_counts().to_dict())


def _finalize_summary(acc: _Accumulator) -> dict:
    def rate(numerator: int, denominator: int) -> float:
        return round(numerator / denominator, 4) if denominator else 0.0

    usable_rows = acc.total_rows - acc.placeholder_count

    return {
        "total_rows": acc.total_rows,
        "placeholder_count": acc.placeholder_count,
        "placeholder_rate": rate(acc.placeholder_count, acc.total_rows),
        "title_missing_count": acc.title_missing_count,
        "title_missing_rate": rate(acc.title_missing_count, usable_rows),
        "title_missing_by_source": dict(acc.title_missing_by_source),
        "company_missing_count": acc.company_missing_count,
        "company_missing_rate": rate(acc.company_missing_count, usable_rows),
        "employment_not_reported_by_source": dict(acc.employment_not_reported_by_source),
        "by_source": dict(acc.by_source),
        "by_vacancy_type": dict(acc.by_vacancy_type),
        "by_source_and_vacancy_type": {f"{k[0]} | {k[1]}": v for k, v in acc.by_source_and_type.items()},
        "by_month": dict(sorted(acc.by_month.items())),
        "by_month_and_source": {f"{k[0]} | {k[1]}": v for k, v in sorted(acc.by_month_and_source.items())},
        "by_state": dict(acc.by_state),
        "by_industry": dict(acc.by_industry),
        "by_district_top_20": dict(Counter(acc.by_district).most_common(20)),
        "by_employment_type": dict(acc.by_employment_type),
        "top_job_titles": [
            {"title_de": title, "title_en": translate_job_title(title), "count": count}
            for title, count in acc.job_title_counts.most_common(15)
        ],
        "fingerprintable_count": acc.fingerprintable_count,
        "duplicate_count": acc.duplicate_count,
        "duplicate_rate": rate(acc.duplicate_count, acc.fingerprintable_count),
        "persistence_count": acc.persistence_count,
        "persistence_rate": rate(acc.persistence_count, acc.fingerprintable_count),
        "weeks_observed_histogram": {str(k): v for k, v in sorted(acc.weeks_observed_hist.items())},
        "industry_state_crosstab": {f"{k[0]} | {k[1]}": v for k, v in acc.industry_state_crosstab.items()},
        "industry_employment_crosstab": {
            f"{k[0]} | {k[1]}": v for k, v in acc.industry_employment_crosstab.items()
        },
        "persistence_threshold_weeks": config.PERSISTENCE_THRESHOLD_WEEKS,
        "total_snapshot_weeks": config.TOTAL_SNAPSHOT_WEEKS,
    }


def summarise(cleaned_csv_path: Path, chunk_size: int = config.DEFAULT_CHUNK_SIZE) -> dict:
    """Stream the cleaned CSV in bounded chunks and build the summary dict."""
    acc = _Accumulator()
    for chunk in pd.read_csv(cleaned_csv_path, dtype=CHUNK_DTYPES, chunksize=chunk_size):
        for text_col in (
            "source_anonymised",
            "vacancy_type",
            "state_clean",
            "district_clean",
            "industry_clean",
            "employment_type_clean",
            "job_title_clean",
            "company_clean",
            "snapshot_month",
        ):
            chunk[text_col] = chunk[text_col].fillna("")
        _accumulate_chunk(acc, chunk)
    return _finalize_summary(acc)


# --------------------------------------------------------------------------
# Figures
# --------------------------------------------------------------------------

_FIGSIZE_WIDE = (10, 5)
_FIGSIZE_SQUARE = (8, 8)


def _save(fig: plt.Figure, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", dpi=150)
    plt.close(fig)


def _fig01_pipeline_diagram(figures_dir: Path) -> None:
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.axis("off")
    ax.set_title("Figure 1. Two-pass cleaning and fingerprinting pipeline", fontsize=12)

    boxes = [
        ("Raw parquet\n(Source A / B)", 0.03),
        ("Ingest +\nanonymise", 0.20),
        ("Clean +\nfeature engineer", 0.37),
        ("Pass 1:\nbuild fingerprint\nweek bitmask", 0.56),
        ("Pass 2:\nlabel weeks_observed /\nduplicate / persistence", 0.77),
    ]
    box_w, box_h, y = 0.16, 0.34, 0.33
    for label, x in boxes:
        ax.add_patch(plt.Rectangle((x, y), box_w, box_h, fill=True, facecolor="#dbe7f6", edgecolor="#2b5f8a"))
        ax.text(x + box_w / 2, y + box_h / 2, label, ha="center", va="center", fontsize=9)
    for _, x in boxes[:-1]:
        ax.annotate(
            "", xy=(x + box_w + 0.008, y + box_h / 2), xytext=(x + box_w, y + box_h / 2),
            arrowprops=dict(arrowstyle="->", color="#2b5f8a"),
        )
    ax.annotate(
        "", xy=(0.37 + box_w / 2, y - 0.03), xytext=(0.77 + box_w / 2, y - 0.03),
        arrowprops=dict(arrowstyle="<-", color="#888888", connectionstyle="arc3,rad=-0.35"),
    )
    ax.text(
        0.57 + box_w / 2, y - 0.10,
        "second streaming pass over the same files",
        ha="center", fontsize=8, color="#888888",
    )
    ax.text(
        0.5, 0.10,
        "Cleaned dataset (outputs/vacancies_cleaned.csv)",
        ha="center", fontsize=10, style="italic",
    )
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    _save(fig, figures_dir / "fig01_pipeline_diagram.png")


def _fig02_volume_by_month(summary: dict, figures_dir: Path) -> None:
    months = list(summary["by_month"].keys())
    counts = list(summary["by_month"].values())
    fig, ax = plt.subplots(figsize=_FIGSIZE_WIDE)
    ax.bar(months, counts, color="#2b5f8a")
    ax.set_title("Figure 2. Vacancy record volume by month\n(full observation window)")
    ax.set_xlabel("Month")
    ax.set_ylabel("Vacancy records")
    ax.tick_params(axis="x", rotation=60)
    _save(fig, figures_dir / "fig02_volume_by_month.png")


def _fig03_volume_by_month_and_source(summary: dict, figures_dir: Path) -> None:
    by_month_source: dict[str, dict[str, int]] = {}
    for key, count in summary["by_month_and_source"].items():
        month, source = key.split(" | ")
        by_month_source.setdefault(month, {})[source] = count
    months = sorted(by_month_source.keys())
    fig, ax = plt.subplots(figsize=_FIGSIZE_WIDE)
    for source in config.SOURCE_LABELS:
        values = [by_month_source.get(m, {}).get(source, 0) for m in months]
        ax.plot(months, values, marker="o", label=source)
    ax.set_title("Figure 3. Vacancy record volume over time,\nby source")
    ax.set_xlabel("Month")
    ax.set_ylabel("Vacancy records")
    ax.tick_params(axis="x", rotation=60)
    ax.legend()
    _save(fig, figures_dir / "fig03_volume_by_source_over_time.png")


def _fig04_volume_by_industry(summary: dict, figures_dir: Path) -> None:
    items = sorted(summary["by_industry"].items(), key=lambda kv: kv[1])
    labels, counts = zip(*items) if items else ([], [])
    fig, ax = plt.subplots(figsize=(9, 7))
    ax.barh(labels, counts, color="#2b5f8a")
    ax.set_title("Figure 4. Vacancy record volume by industry")
    ax.set_xlabel("Vacancy records")
    _save(fig, figures_dir / "fig04_volume_by_industry.png")


def _fig05_top_job_titles(summary: dict, figures_dir: Path) -> None:
    top = summary["top_job_titles"][::-1]  # ascending for a horizontal bar chart
    labels = [row["title_en"] for row in top]
    counts = [row["count"] for row in top]
    fig, ax = plt.subplots(figsize=(9, 7))
    ax.barh(labels, counts, color="#2b5f8a")
    ax.set_title("Figure 5. Top 15 job titles by volume\n(English translations of cleaned titles)")
    ax.set_xlabel("Vacancy records")
    _save(fig, figures_dir / "fig05_top_job_titles.png")


def _fig06_volume_by_state(summary: dict, figures_dir: Path) -> None:
    items = {k: v for k, v in summary["by_state"].items() if k}
    items = dict(sorted(items.items(), key=lambda kv: kv[1], reverse=True))
    fig, ax = plt.subplots(figsize=_FIGSIZE_WIDE)
    ax.bar(list(items.keys()), list(items.values()), color="#2b5f8a")
    ax.set_title("Figure 6. Observed vacancy concentration by state")
    ax.set_ylabel("Vacancy records")
    ax.tick_params(axis="x", rotation=45)
    _save(fig, figures_dir / "fig06_volume_by_state.png")


def _fig07_top_districts(summary: dict, figures_dir: Path) -> None:
    items = {k: v for k, v in summary["by_district_top_20"].items() if k}
    items = dict(sorted(items.items(), key=lambda kv: kv[1]))
    fig, ax = plt.subplots(figsize=(9, 8))
    ax.barh(list(items.keys()), list(items.values()), color="#2b5f8a")
    ax.set_title("Figure 7. Top 20 districts by observed\nvacancy concentration")
    ax.set_xlabel("Vacancy records")
    _save(fig, figures_dir / "fig07_top_districts.png")


def _fig08_employment_type(summary: dict, figures_dir: Path) -> None:
    items = dict(sorted(summary["by_employment_type"].items(), key=lambda kv: kv[1], reverse=True))
    fig, ax = plt.subplots(figsize=(7, 7))
    ax.pie(items.values(), labels=items.keys(), autopct="%1.1f%%", startangle=90)
    ax.set_title("Figure 8. Employment type distribution")
    _save(fig, figures_dir / "fig08_employment_type.png")


def _crosstab_frame(pairs: dict, row_key: str, col_key: str) -> pd.DataFrame:
    rows: dict[str, dict[str, int]] = {}
    for key, count in pairs.items():
        a, b = key.split(" | ")
        rows.setdefault(a, {})[b] = count
    frame = pd.DataFrame(rows).T.fillna(0)
    frame.index.name = row_key
    frame.columns.name = col_key
    return frame


def _fig09_industry_state_heatmap(summary: dict, figures_dir: Path) -> None:
    frame = _crosstab_frame(summary["industry_state_crosstab"], "industry", "state")
    frame = frame.drop(columns=[c for c in frame.columns if c == ""], errors="ignore")
    pct = frame.div(frame.sum(axis=1), axis=0) * 100
    fig, ax = plt.subplots(figsize=(9, 8))
    im = ax.imshow(pct.values, cmap="Blues", aspect="auto")
    ax.set_xticks(range(len(pct.columns)))
    ax.set_xticklabels(pct.columns, rotation=45, ha="right")
    ax.set_yticks(range(len(pct.index)))
    ax.set_yticklabels(pct.index, fontsize=8)
    ax.set_title("Figure 9. Industry x state\n(% of each industry's volume, by state)")
    fig.colorbar(im, ax=ax, label="% of industry volume")
    _save(fig, figures_dir / "fig09_industry_state_heatmap.png")


def _fig10_industry_employment_heatmap(summary: dict, figures_dir: Path) -> None:
    frame = _crosstab_frame(summary["industry_employment_crosstab"], "industry", "employment_type")
    pct = frame.div(frame.sum(axis=1), axis=0) * 100
    fig, ax = plt.subplots(figsize=(8, 8))
    im = ax.imshow(pct.values, cmap="Blues", aspect="auto")
    ax.set_xticks(range(len(pct.columns)))
    ax.set_xticklabels(pct.columns, rotation=45, ha="right")
    ax.set_yticks(range(len(pct.index)))
    ax.set_yticklabels(pct.index, fontsize=8)
    ax.set_title("Figure 10. Industry x employment type\n(% of each industry's volume)")
    fig.colorbar(im, ax=ax, label="% of industry volume")
    _save(fig, figures_dir / "fig10_industry_employment_heatmap.png")


def _fig11_data_quality(summary: dict, figures_dir: Path) -> None:
    usable = summary["total_rows"] - summary["placeholder_count"]
    metrics = {
        "Title missing\n(Source B scraper gap)": summary["title_missing_rate"] * 100,
        "Company missing": summary["company_missing_rate"] * 100,
        "Employment type\nnot reported": (
            sum(summary["employment_not_reported_by_source"].values()) / usable * 100 if usable else 0
        ),
        "Structurally malformed\n(excluded upstream)": summary["placeholder_rate"] * 100,
    }
    fig, ax = plt.subplots(figsize=_FIGSIZE_WIDE)
    ax.bar(metrics.keys(), metrics.values(), color="#c0563d")
    ax.set_title("Figure 11. Field missingness / data quality issues\n(% of usable records)")
    ax.set_ylabel("% of records")
    _save(fig, figures_dir / "fig11_data_quality.png")


def _fig12_duplicate_persistence(summary: dict, figures_dir: Path) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

    ax1.bar(
        ["Within-week\nduplicate rate", "Persistence rate\n(>4 weeks)"],
        [summary["duplicate_rate"] * 100, summary["persistence_rate"] * 100],
        color=["#2b5f8a", "#c0563d"],
    )
    ax1.set_title("Duplicate / persistence rates")
    ax1.set_ylabel("% of fingerprintable records")

    hist = {int(k): v for k, v in summary["weeks_observed_histogram"].items()}
    weeks = sorted(hist.keys())
    ax2.bar(weeks, [hist[w] for w in weeks], color="#2b5f8a")
    ax2.axvline(config.PERSISTENCE_THRESHOLD_WEEKS + 0.5, color="#c0563d", linestyle="--", label="Persistence threshold")
    ax2.set_title("Weeks-observed distribution")
    ax2.set_xlabel("Distinct weeks observed")
    ax2.set_ylabel("Fingerprintable records")
    ax2.legend()

    fig.suptitle(
        "Figure 12. Duplicate and persistence rates, and the weeks-observed\n"
        "distribution (both among fingerprintable records)",
        y=1.04,
    )
    _save(fig, figures_dir / "fig12_duplicate_persistence.png")


def generate_figures(summary: dict, figures_dir: Path) -> None:
    _fig01_pipeline_diagram(figures_dir)
    _fig02_volume_by_month(summary, figures_dir)
    _fig03_volume_by_month_and_source(summary, figures_dir)
    _fig04_volume_by_industry(summary, figures_dir)
    _fig05_top_job_titles(summary, figures_dir)
    _fig06_volume_by_state(summary, figures_dir)
    _fig07_top_districts(summary, figures_dir)
    _fig08_employment_type(summary, figures_dir)
    _fig09_industry_state_heatmap(summary, figures_dir)
    _fig10_industry_employment_heatmap(summary, figures_dir)
    _fig11_data_quality(summary, figures_dir)
    _fig12_duplicate_persistence(summary, figures_dir)


def run_eda(
    cleaned_csv_path: Path = config.CLEANED_CSV_PATH,
    summary_json_path: Path = config.EDA_SUMMARY_JSON_PATH,
    figures_dir: Path = config.FIGURES_DIR,
) -> dict:
    summary = summarise(cleaned_csv_path)
    summary_json_path.parent.mkdir(parents=True, exist_ok=True)
    summary_json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    generate_figures(summary, figures_dir)
    return summary
