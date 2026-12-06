#!/usr/bin/env python3
"""CLI entry point for the ZTF unknown variable star ingestion & preprocessing pipeline."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

from src.catalog import CatalogStats, build_candidate_catalog
from src.preprocess import PreprocessStats, preprocess_light_curves
from src.ztf_fetcher import FetchStats, ZTFFetcher


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Discover previously uncataloged variable stars using Gaia DR3, AAVSO VSX, and ZTF light curves."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.yaml"),
        help="Path to YAML configuration file (default: config.yaml).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit the number of unknown candidate stars fetched and processed (for quick testing).",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Re-download ZTF light curves even if cached locally.",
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
    cat_stats: CatalogStats,
    fetch_stats: FetchStats,
    prep_stats: PreprocessStats,
    limit: int | None,
) -> None:
    sep = "=" * 64
    print(f"\n{sep}")
    print("ZTF UNKNOWN VARIABLE STAR PIPELINE SUMMARY")
    print(sep)
    print("1. Target Selection & Known Variable Filtering")
    print(f"   Total Gaia DR3 stars found (in cone + Gmag cut): {cat_stats.total_gaia_stars}")
    print(f"   AAVSO VSX known variables in padded region:      {cat_stats.vsx_sources_in_region}")
    print(f"   Gaia stars removed as known VSX variables:       {cat_stats.known_variables_removed}")
    print(f"   Unknown candidate stars remaining:               {cat_stats.unknown_candidates}")
    if limit is not None:
        print(f"   Subset selected via --limit:                     {fetch_stats.total_requested}")

    print("\n2. ZTF Light Curve Ingestion")
    print(f"   Stars requested:                                 {fetch_stats.total_requested}")
    print(f"   Downloaded (new):                                {fetch_stats.downloaded}")
    print(f"   Loaded from local cache:                         {fetch_stats.cached}")
    print(f"   Empty ZTF responses:                             {fetch_stats.empty}")
    print(f"   Failed downloads:                                {fetch_stats.failed}")

    print("\n3. Cleaning & Outlier Rejection")
    print(f"   Stars evaluated:                                 {prep_stats.stars_evaluated}")
    print(f"   Missing / empty light curves:                    {prep_stats.stars_missing_or_empty}")
    print(f"   Dropped (< min clean zr observations):           {prep_stats.stars_dropped_min_zr}")
    print(f"   Stars retained in final dataset:                 {prep_stats.stars_retained}")
    print(f"   Total raw observations parsed:                   {prep_stats.total_obs_raw}")
    print(f"   Clean observations (before MAD filter):          {prep_stats.total_obs_clean_before_mad}")
    print(f"   MAD outliers removed:                            {prep_stats.total_outliers_removed}")
    print(f"   Final clean observations exported:               {prep_stats.total_obs_final}")

    print("\n4. Output Artifacts")
    print(f"   Candidate catalog CSV:                           {cat_stats.catalog_csv_path}")
    print(f"   Cleaned light curves Parquet:                    {prep_stats.parquet_path}")
    print(f"   Metadata summary CSV:                            {prep_stats.metadata_csv_path}")
    print(f"{sep}\n")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(args.log_level)
    logger = logging.getLogger("pipeline")

    if args.limit is not None and args.limit <= 0:
        logger.error("--limit must be a positive integer.")
        return 2

    config = load_config(args.config)

    # Stage 1 & 2: Gaia DR3 target selection + AAVSO VSX cross-matching
    candidates_df, cat_stats = build_candidate_catalog(config)

    if args.limit is not None:
        logger.info("Applying --limit %d to %d unknown candidates.", args.limit, len(candidates_df))
        work_df = candidates_df.head(args.limit).copy()
    else:
        work_df = candidates_df

    # Stage 3: ZTF light curve ingestion with caching and retries
    fetcher = ZTFFetcher(config, force_refresh=args.force_refresh)
    fetch_stats = fetcher.fetch_all(work_df)

    # Stage 4: Cleaning, MAD outlier filtering, Parquet + metadata CSV export
    prep_stats = preprocess_light_curves(work_df, config)

    print_summary(cat_stats, fetch_stats, prep_stats, args.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
