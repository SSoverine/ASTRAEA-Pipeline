#!/usr/bin/env python3
"""CLI entry point for variability screening and periodogram search."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from src.periodogram import PeriodogramStats, run_periodogram_search
from src.variability import VariabilityStats, run_variability_screening


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run variability screening and Lomb-Scargle / BLS periodogram search on cleaned ZTF light curves."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.yaml"),
        help="Path to YAML configuration file (default: config.yaml).",
    )
    parser.add_argument(
        "--all-stars",
        action="store_true",
        help="Run periodograms on all stars in the dataset instead of only flagged variable candidates.",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=None,
        help="Optional cap on the number of top-ranked stars sent to periodogram search.",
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


def print_summary(
    var_stats: VariabilityStats,
    per_stats: PeriodogramStats,
    periodogram_df: pd.DataFrame,
) -> None:
    sep = "=" * 68
    print(f"\n{sep}")
    print("ZTF VARIABILITY & PERIODOGRAM ANALYSIS SUMMARY")
    print(sep)
    print("1. Variability Screening")
    print(f"   Total stars evaluated:                           {var_stats.total_stars}")
    print(f"   Variable candidates flagged:                     {var_stats.candidates_flagged}")
    for trig, cnt in var_stats.trigger_counts.items():
        print(f"     - Trigger {trig:<20}:                 {cnt}")

    print("\n2. Periodogram Search (Lomb-Scargle + BLS)")
    print(f"   Stars analyzed:                                  {per_stats.stars_analyzed}")
    print(f"   Significant Lomb-Scargle detections:             {per_stats.significant_ls}")
    print(f"   Significant BLS detections:                      {per_stats.significant_bls}")
    print(f"   Total stars with significant period:             {per_stats.significant_any}")

    if not periodogram_df.empty:
        print("\n3. Top Periodogram Results (up to 10)")
        cols = [
            "source_id",
            "gmag",
            "variability_score",
            "ls_period_days",
            "ls_fap",
            "bls_period_days",
            "bls_snr",
            "suggested_method",
        ]
        avail = [c for c in cols if c in periodogram_df.columns]
        print(periodogram_df[avail].head(10).to_string(index=False))

    print("\n4. Output Artifacts")
    print(f"   All variability features CSV:                    {var_stats.variability_csv_path}")
    print(f"   Flagged variable candidates CSV:                 {var_stats.candidates_csv_path}")
    print(f"   Periodogram results CSV:                         {per_stats.periodogram_csv_path}")
    print(f"{sep}\n")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(args.log_level)
    logger = logging.getLogger("analyze")

    config = load_config(args.config)

    features_df, candidates_df, var_stats = run_variability_screening(config)

    targets_df = features_df if args.all_stars else candidates_df
    if args.top_k is not None and args.top_k > 0:
        targets_df = targets_df.head(args.top_k).copy()

    if targets_df.empty:
        logger.info(
            "No variable candidates flagged (use --all-stars to force periodogram search on all stars)."
        )

    periodogram_df, per_stats = run_periodogram_search(targets_df, config)
    print_summary(var_stats, per_stats, periodogram_df)
    return 0


if __name__ == "__main__":
    sys.exit(main())
