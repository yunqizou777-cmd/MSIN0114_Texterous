"""Command-line entry point for the vacancy pipeline.

Usage:
    python -m vacancy_pipeline run [--source-a-dir DIR] [--source-b-dir DIR]
    python -m vacancy_pipeline eda

See README.md for the full walkthrough, including how the two source
directories are normally configured via environment variables / a local
``.env`` file rather than these command-line flags.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from . import config, pipeline


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vacancy_pipeline", description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="Ingest, clean, feature-engineer, and fingerprint the raw data."
    )
    run_parser.add_argument(
        "--source-a-dir",
        default=None,
        help="Override VACANCY_SOURCE_A_DIR for this run (Source A raw folder path).",
    )
    run_parser.add_argument(
        "--source-b-dir",
        default=None,
        help="Override VACANCY_SOURCE_B_DIR for this run (Source B raw folder path).",
    )
    run_parser.add_argument("--chunk-size", type=int, default=config.DEFAULT_CHUNK_SIZE)
    run_parser.add_argument("--checkpoint-every-files", type=int, default=8)
    run_parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Discard existing checkpoints and the partial cleaned CSV, then start from scratch.",
    )

    eda_parser = subparsers.add_parser(
        "eda", help="Summarise the cleaned dataset (outputs/vacancies_cleaned.csv) and generate figures."
    )
    eda_parser.add_argument("--cleaned-csv", default=None)
    eda_parser.add_argument("--summary-json", default=None)
    eda_parser.add_argument("--figures-dir", default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "run":
        if args.source_a_dir:
            os.environ["VACANCY_SOURCE_A_DIR"] = args.source_a_dir
        if args.source_b_dir:
            os.environ["VACANCY_SOURCE_B_DIR"] = args.source_b_dir

        result = pipeline.run(
            chunk_size=args.chunk_size,
            resume=not args.no_resume,
            checkpoint_every_files=args.checkpoint_every_files,
        )
        print(f"Processed {result.total_files} raw files this run.")
        print(f"Wrote {result.rows_written_this_run} new rows to {result.cleaned_csv_path}")
        return 0

    if args.command == "eda":
        from . import eda  # local import: matplotlib is only needed for this command

        cleaned_csv = Path(args.cleaned_csv) if args.cleaned_csv else config.CLEANED_CSV_PATH
        summary_json = Path(args.summary_json) if args.summary_json else config.EDA_SUMMARY_JSON_PATH
        figures_dir = Path(args.figures_dir) if args.figures_dir else config.FIGURES_DIR

        eda.run_eda(cleaned_csv, summary_json, figures_dir)
        print(f"Wrote summary to {summary_json}")
        print(f"Wrote figures to {figures_dir}")
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
