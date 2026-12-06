#!/usr/bin/env python3
"""CLI entry point for candidate vetting (secondary catalog cross-match + diagnostic plots)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from src.vetting import VettingStats, run_vetting


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Vet periodic variable star candidates via secondary catalogs and phase-folded diagnostic plots."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.yaml"),
        help="Path to YAML configuration file (default: config.yaml).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=None,
        help="Limit vetting to the top K candidates from periodogram_results.csv.",
    )
    parser.add_argument(
        "--skip-catalogs",
        action="store_true",
        help="Skip online VizieR secondary catalog cross-matching and only generate diagnostic plots.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO).",
    )
    return parser.parse_args(argv)


def load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def configure_logging(level_name: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level_name.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def print_summary(stats: VettingStats, vetted_df: pd.DataFrame) -> None:
    sep = "=" * 68
    print(f"\n{sep}")
    print("ZTF CANDIDATE VETTING SUMMARY")
    print(sep)
    print(f"Candidates vetted:                               {stats.candidates_vetted}")
    print(f"Novel candidates (unmatched in secondary cats):  {stats.novel_candidates}")
    if stats.catalog_matches:
        print("Secondary catalog matches:")
        for cat, cnt in stats.catalog_matches.items():
            status = "failed" if cnt < 0 else str(cnt)
            print(f"  - {cat:<22}:                      {status}")
    print(f"Diagnostic plots generated:                      {stats.plots_generated}")

    if not vetted_df.empty:
        print("\nVetted Candidates:")
        cols = [
            "source_id",
            "gmag",
            "best_period_days",
            "ls_fap",
            "bls_snr",
            "is_novel_candidate",
            "plot_path",
        ]
        avail = [c for c in cols if c in vetted_df.columns]
        print(vetted_df[avail].head(15).to_string(index=False))

    print("\nOutput Artifacts:")
    print(f"  Vetted candidates CSV:                         {stats.vetted_csv_path}")
    print(f"  Diagnostic plots directory:                    {stats.plots_dir}")
    print(f"{sep}\n")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(args.log_level)
    config = load_config(args.config)

    vetted_df, stats = run_vetting(
        config,
        top_k=args.top_k,
        skip_catalogs=args.skip_catalogs,
    )
    print_summary(stats, vetted_df)
    return 0


if __name__ == "__main__":
    sys.exit(main())
