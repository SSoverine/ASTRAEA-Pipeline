"""Light curve cleaning, single-oid disambiguation, MAD outlier rejection, and parallel Parquet export."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

OUTPUT_COLUMNS = ["source_id", "ra", "dec", "mjd", "mag", "magerr", "filtercode"]
NEEDED_RAW_COLS = {"oid", "mjd", "mag", "magerr", "catflags", "filtercode", "ra", "dec"}
MAD_SCALE = 1.4826


@dataclass
class PreprocessStats:
    """Summary statistics from light curve cleaning and export."""

    stars_evaluated: int = 0
    stars_missing_or_empty: int = 0
    stars_dropped_min_zr: int = 0
    stars_retained: int = 0
    total_obs_raw: int = 0
    total_obs_clean_before_mad: int = 0
    total_outliers_removed: int = 0
    total_obs_final: int = 0
    parquet_path: Path | None = None
    metadata_csv_path: Path | None = None


def select_nearest_oid(
    band_df: pd.DataFrame,
    target_ra: float,
    target_dec: float,
    target_gmag: float,
    same_star_tol_arcsec: float = 0.5,
) -> pd.DataFrame:
    """Keep only the single ZTF oid matching the target star in a given band."""
    if band_df.empty or "oid" not in band_df.columns:
        return band_df

    unique_oids = band_df["oid"].dropna().unique()
    if len(unique_oids) <= 1:
        return band_df

    has_coords = (
        "ztf_ra" in band_df.columns
        and "ztf_dec" in band_df.columns
        and band_df[["ztf_ra", "ztf_dec"]].notna().all(axis=1).any()
    )

    cos_dec = float(np.cos(np.deg2rad(target_dec)))
    candidates: list[tuple[Any, float, int]] = []

    for oid_val, grp in band_df.groupby("oid", sort=False):
        n_obs = len(grp)
        if has_coords:
            valid = grp.dropna(subset=["ztf_ra", "ztf_dec"])
            if not valid.empty:
                med_ra = float(np.median(valid["ztf_ra"].to_numpy(dtype=float)))
                med_dec = float(np.median(valid["ztf_dec"].to_numpy(dtype=float)))
                dra = (med_ra - target_ra) * cos_dec
                ddec = med_dec - target_dec
                sep_arcsec = float(np.hypot(dra, ddec) * 3600.0)
                candidates.append((oid_val, sep_arcsec, n_obs))
            else:
                candidates.append((oid_val, np.inf, n_obs))
        else:
            med_mag = float(np.median(grp["mag"].to_numpy(dtype=float)))
            candidates.append((oid_val, abs(med_mag - target_gmag), n_obs))

    if not candidates:
        return band_df

    min_metric = min(c[1] for c in candidates)
    tol = same_star_tol_arcsec if has_coords else 0.1
    matched = [c for c in candidates if c[1] <= min_metric + tol]
    best_oid = max(matched, key=lambda c: (c[2], -c[1]))[0]
    return band_df[band_df["oid"] == best_oid].copy()


def mad_outlier_filter(
    band_df: pd.DataFrame,
    sigma_threshold: float = 8.0,
) -> tuple[pd.DataFrame, int]:
    """Filter magnitude outliers beyond sigma_threshold * (1.4826 * MAD) from median."""
    if band_df.empty:
        return band_df, 0

    mags = band_df["mag"].to_numpy(dtype=float)
    median_mag = float(np.median(mags))
    mad = float(np.median(np.abs(mags - median_mag)))
    sigma_mad = MAD_SCALE * mad

    if sigma_mad == 0.0:
        return band_df, 0

    keep_mask = np.abs(mags - median_mag) <= (sigma_threshold * sigma_mad)
    n_removed = int(np.sum(~keep_mask))
    return band_df.loc[keep_mask].copy(), n_removed


def _band_stats(band_df: pd.DataFrame) -> tuple[float, float, float]:
    if band_df.empty:
        return np.nan, np.nan, np.nan
    mags = band_df["mag"].to_numpy(dtype=float)
    med = float(np.median(mags))
    sigma_mad = float(MAD_SCALE * np.median(np.abs(mags - med)))
    std = float(np.std(mags, ddof=1)) if len(mags) > 1 else 0.0
    return med, sigma_mad, std


def _process_single_star(task: tuple[Any, ...]) -> tuple[str, Any]:
    """Top-level picklable worker to parse, clean, and MAD-filter one star's ZTF CSV."""
    (
        source_id,
        ra,
        dec,
        gmag,
        raw_dir_str,
        allowed_bands,
        required_catflags,
        min_zr_obs,
        mad_sigma,
    ) = task

    csv_path = Path(raw_dir_str) / f"{source_id}.csv"
    if not csv_path.exists() or csv_path.stat().st_size == 0:
        return "missing", None

    try:
        raw_df = pd.read_csv(
            csv_path,
            usecols=lambda c: str(c).strip().lower() in NEEDED_RAW_COLS,
        )
    except Exception:
        return "missing", None

    if raw_df.empty:
        return "missing", None

    raw_df.columns = [str(c).strip().lower() for c in raw_df.columns]
    if not {"mjd", "mag", "magerr", "catflags", "filtercode"}.issubset(raw_df.columns):
        return "missing", None

    n_obs_raw = len(raw_df)
    keep_cols = ["mjd", "mag", "magerr", "catflags", "filtercode"]
    if "oid" in raw_df.columns:
        keep_cols.append("oid")
    df = raw_df[keep_cols].copy()
    if "ra" in raw_df.columns and "dec" in raw_df.columns:
        df["ztf_ra"] = pd.to_numeric(raw_df["ra"], errors="coerce")
        df["ztf_dec"] = pd.to_numeric(raw_df["dec"], errors="coerce")
    if "oid" in df.columns:
        df["oid"] = df["oid"].astype(str).str.strip()

    for col in ("mjd", "mag", "magerr", "catflags"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["filtercode"] = df["filtercode"].astype(str).str.strip()
    df = df.dropna(subset=["mjd", "mag", "magerr", "catflags", "filtercode"])

    clean_df = df[
        (df["catflags"] == required_catflags)
        & (df["filtercode"].isin(allowed_bands))
    ].copy()

    clean_by_band: dict[str, pd.DataFrame] = {}
    for band in allowed_bands:
        band_df = clean_df[clean_df["filtercode"] == band]
        clean_by_band[band] = select_nearest_oid(
            band_df,
            target_ra=ra,
            target_dec=dec,
            target_gmag=gmag,
        )

    zr_clean = clean_by_band.get("zr", pd.DataFrame())
    zg_clean = clean_by_band.get("zg", pd.DataFrame())

    if len(zr_clean) < min_zr_obs:
        return "dropped_min_zr", n_obs_raw

    n_clean_before_mad = sum(len(bdf) for bdf in clean_by_band.values())

    star_band_frames: list[pd.DataFrame] = []
    n_outliers_star = 0
    final_by_band: dict[str, pd.DataFrame] = {}

    for band in allowed_bands:
        filtered_band, n_removed = mad_outlier_filter(
            clean_by_band[band], sigma_threshold=mad_sigma
        )
        n_outliers_star += n_removed
        final_by_band[band] = filtered_band
        if not filtered_band.empty:
            star_band_frames.append(filtered_band)

    if not star_band_frames:
        return "dropped_min_zr", n_obs_raw

    star_clean = pd.concat(star_band_frames, ignore_index=True)
    star_clean["source_id"] = source_id
    star_clean["ra"] = ra
    star_clean["dec"] = dec
    star_clean = star_clean[OUTPUT_COLUMNS].sort_values(
        ["filtercode", "mjd"], ignore_index=True
    )

    zr_final = final_by_band.get("zr", pd.DataFrame())
    zg_final = final_by_band.get("zg", pd.DataFrame())
    med_zr, mad_zr, std_zr = _band_stats(zr_final)
    med_zg, mad_zg, std_zg = _band_stats(zg_final)
    mjd_min = float(star_clean["mjd"].min())
    mjd_max = float(star_clean["mjd"].max())

    meta_row = {
        "source_id": source_id,
        "ra": ra,
        "dec": dec,
        "gmag": gmag,
        "n_obs_raw": n_obs_raw,
        "n_obs_clean_zr": len(zr_clean),
        "n_obs_clean_zg": len(zg_clean),
        "n_outliers_removed": n_outliers_star,
        "n_obs_final_zr": len(zr_final),
        "n_obs_final_zg": len(zg_final),
        "median_mag_zr": med_zr,
        "mad_sigma_zr": mad_zr,
        "std_mag_zr": std_zr,
        "median_mag_zg": med_zg,
        "mad_sigma_zg": mad_zg,
        "std_mag_zg": std_zg,
        "mjd_min": mjd_min,
        "mjd_max": mjd_max,
        "baseline_days": mjd_max - mjd_min,
    }
    return "ok", (star_clean, meta_row, n_obs_raw, n_clean_before_mad, n_outliers_star)


def preprocess_light_curves(
    candidates_df: pd.DataFrame,
    config: dict[str, Any],
) -> PreprocessStats:
    """Clean cached ZTF light curves in parallel and export Parquet + metadata summary CSV."""
    prep_cfg = config["preprocessing"]
    perf_cfg = config.get("performance", {})
    allowed_bands = [str(b).strip() for b in prep_cfg.get("allowed_bands", ["zr", "zg"])]
    required_catflags = int(prep_cfg.get("required_catflags", 0))
    min_zr_obs = int(prep_cfg.get("min_zr_obs", 80))
    mad_sigma = float(prep_cfg.get("mad_sigma_threshold", 8.0))
    n_workers = min(
        int(perf_cfg.get("preprocess_workers", 12)),
        max(1, (os.cpu_count() or 4) - 1),
    )

    raw_dir = Path(config["paths"]["raw_ztf_dir"])
    parquet_path = Path(config["paths"]["processed_parquet"])
    metadata_csv_path = Path(config["paths"]["metadata_csv"])
    parquet_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_csv_path.parent.mkdir(parents=True, exist_ok=True)

    stats = PreprocessStats(
        stars_evaluated=len(candidates_df),
        parquet_path=parquet_path,
        metadata_csv_path=metadata_csv_path,
    )

    tasks = [
        (
            str(row.source_id),
            float(row.ra),
            float(row.dec),
            float(row.gmag),
            str(raw_dir),
            allowed_bands,
            required_catflags,
            min_zr_obs,
            mad_sigma,
        )
        for row in candidates_df.itertuples(index=False)
    ]

    cleaned_frames: list[pd.DataFrame] = []
    metadata_rows: list[dict[str, Any]] = []

    if len(tasks) >= 32 and n_workers > 1:
        logger.info("Preprocessing %d stars in parallel across %d CPU workers...", len(tasks), n_workers)
        with ProcessPoolExecutor(max_workers=n_workers) as ex:
            results = ex.map(_process_single_star, tasks, chunksize=24)
            for status, payload in results:
                if status == "missing":
                    stats.stars_missing_or_empty += 1
                elif status == "dropped_min_zr":
                    stats.stars_dropped_min_zr += 1
                    stats.total_obs_raw += int(payload)
                else:
                    star_clean, meta_row, n_raw, n_clean_pre, n_out = payload
                    stats.stars_retained += 1
                    stats.total_obs_raw += n_raw
                    stats.total_obs_clean_before_mad += n_clean_pre
                    stats.total_outliers_removed += n_out
                    stats.total_obs_final += len(star_clean)
                    cleaned_frames.append(star_clean)
                    metadata_rows.append(meta_row)
    else:
        for task in tasks:
            status, payload = _process_single_star(task)
            if status == "missing":
                stats.stars_missing_or_empty += 1
            elif status == "dropped_min_zr":
                stats.stars_dropped_min_zr += 1
                stats.total_obs_raw += int(payload)
            else:
                star_clean, meta_row, n_raw, n_clean_pre, n_out = payload
                stats.stars_retained += 1
                stats.total_obs_raw += n_raw
                stats.total_obs_clean_before_mad += n_clean_pre
                stats.total_outliers_removed += n_out
                stats.total_obs_final += len(star_clean)
                cleaned_frames.append(star_clean)
                metadata_rows.append(meta_row)

    if cleaned_frames:
        final_df = pd.concat(cleaned_frames, ignore_index=True)
    else:
        final_df = pd.DataFrame(
            {
                "source_id": pd.Series(dtype="string"),
                "ra": pd.Series(dtype="float64"),
                "dec": pd.Series(dtype="float64"),
                "mjd": pd.Series(dtype="float64"),
                "mag": pd.Series(dtype="float64"),
                "magerr": pd.Series(dtype="float64"),
                "filtercode": pd.Series(dtype="string"),
            }
        )

    final_df.to_parquet(parquet_path, index=False, engine="pyarrow")
    pd.DataFrame(metadata_rows).to_csv(metadata_csv_path, index=False)

    logger.info(
        "Preprocessing complete: retained=%d/%d stars, final_obs=%d (outliers_removed=%d)",
        stats.stars_retained,
        stats.stars_evaluated,
        stats.total_obs_final,
        stats.total_outliers_removed,
    )
    return stats
