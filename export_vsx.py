#!/usr/bin/env python3
"""CLI entry point for generating AAVSO VSX submission packages."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import yaml

from src.vsx_export import VSXSubmission, export_vsx_package


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate AAVSO VSX submission plots and copy-paste form sheets."
    )
    parser.add_argument(
        "--source-ids",
        nargs="+",
        required=True,
        help="One or more Gaia DR3 source_ids to export.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config.yaml"),
        help="Path to YAML configuration file (default: config.yaml).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("reports/vsx_submissions"),
        help="Directory for VSX plots and form sheets (default: reports/vsx_submissions).",
    )
    parser.add_argument(
        "--type-override",
        nargs="*",
        default=[],
        help="Optional per-star VSX type overrides as SOURCE_ID=TYPE (e.g., 2049602618940304256=ROT).",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
    )
    return parser.parse_args(argv)


def print_submission(sub: VSXSubmission) -> None:
    sep = "=" * 76
    print(f"\n{sep}")
    print(f"AAVSO VSX SUBMISSION PACKAGE: Gaia DR3 {sub.source_id}")
    print(sep)
    print(f"Other Names:             {sub.other_names}")
    print(f"Coordinates (J2000):     {sub.coord_sexagesimal}")
    print(f"Coordinates (Decimal):   {sub.coord_decimal}")
    print(f"Variability Type:        {sub.var_type}")
    print(f"Magnitude Range:         {sub.mag_range_vsx}  (Passband: {sub.passband})")
    print(f"ZTF g Range:             {sub.zg_max_mag:.2f} - {sub.zg_min_mag:.2f} g")
    if sub.is_periodic and sub.period_days is not None:
        print(f"Period (days):           {sub.period_days:.6f} ± {sub.period_err_days:.6f}")
        print(f"Epoch of Max (HJD):      {sub.epoch_max_hjd:.4f}")
        print(f"Epoch of Min (HJD):      {sub.epoch_min_hjd:.4f}")
    else:
        print("Period (days):           N/A (leave blank)")
        print("Epoch (HJD):             N/A (leave blank)")
    print(f"Baseline:                HJD {sub.hjd_start:.2f} - {sub.hjd_end:.2f} ({sub.baseline_years:.2f} yr)")
    print(f"Remarks:\n  {sub.remarks}")
    print(f"\nPlot Attachment:         {sub.plot_path.resolve()}")
    print(f"Copy-Paste Form Sheet:   {sub.form_path.resolve()}")
    print(sep)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    with args.config.open("r", encoding="utf-8") as fh:
        config = yaml.safe_load(fh)

    overrides: dict[str, str] = {}
    for item in args.type_override:
        if "=" in item:
            sid, vtype = item.split("=", 1)
            overrides[sid.strip()] = vtype.strip()

    submissions = export_vsx_package(
        source_ids=args.source_ids,
        config=config,
        output_dir=args.output_dir,
        type_overrides=overrides,
    )
    for sub in submissions:
        print_submission(sub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
