"""Variability feature extraction, noise-floor modeling, and candidate ranking."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import kurtosis, skew

logger = logging.getLogger(__name__)

MAD_SCALE = 1.4826


@dataclass
class VariabilityStats:
    """Summary statistics from variability screening."""

    total_stars: int
    candidates_flagged: int
    trigger_counts: dict[str, int]
    variability_csv_path: Path
    candidates_csv_path: Path


def _weighted_mean_and_std(mags: np.ndarray, errs: np.ndarray) -> tuple[float, float]:
    valid = np.isfinite(mags) & np.isfinite(errs) & (errs > 0)
    if not np.any(valid):
        return np.nan, np.nan
    m = mags[valid]
    w = 1.0 / (errs[valid] ** 2)
    w_sum = float(np.sum(w))
    if w_sum <= 0:
        return float(np.mean(m)), float(np.std(m, ddof=1)) if len(m) > 1 else 0.0
    w_mean = float(np.sum(w * m) / w_sum)
    if len(m) <= 1:
        return w_mean, 0.0
    w_var = float(np.sum(w * (m - w_mean) ** 2) / w_sum)
    return w_mean, float(np.sqrt(max(w_var, 0.0)))


def _reduced_chi2(mags: np.ndarray, errs: np.ndarray, w_mean: float) -> float:
    valid = np.isfinite(mags) & np.isfinite(errs) & (errs > 0)
    n = int(np.sum(valid))
    if n <= 1 or not np.isfinite(w_mean):
        return np.nan
    chi2 = float(np.sum(((mags[valid] - w_mean) / errs[valid]) ** 2))
    return chi2 / (n - 1)


def _von_neumann_eta(mjds: np.ndarray, mags: np.ndarray) -> float:
    if len(mags) < 3:
        return np.nan
    order = np.argsort(mjds)
    m = mags[order]
    var = float(np.var(m, ddof=1))
    if var <= 0:
        return np.nan
    diff_sq = float(np.mean(np.diff(m) ** 2))
    return diff_sq / var


def _stetson_k(mags: np.ndarray, errs: np.ndarray, w_mean: float) -> float:
    valid = np.isfinite(mags) & np.isfinite(errs) & (errs > 0)
    n = int(np.sum(valid))
    if n < 3 or not np.isfinite(w_mean):
        return np.nan
    delta = np.sqrt(n / (n - 1.0)) * (mags[valid] - w_mean) / errs[valid]
    denom = float(np.sqrt(np.mean(delta**2)))
    if denom <= 0:
        return np.nan
    return float(np.mean(np.abs(delta)) / denom)


def _stetson_j_multiband(
    mjd_a: np.ndarray,
    mag_a: np.ndarray,
    err_a: np.ndarray,
    mean_a: float,
    mjd_b: np.ndarray,
    mag_b: np.ndarray,
    err_b: np.ndarray,
    mean_b: float,
    max_dt_days: float = 0.5,
) -> tuple[float, int]:
    """Compute Stetson J index by pairing nearest-in-time observations across two bands."""
    if len(mjd_a) < 2 or len(mjd_b) < 2 or not (np.isfinite(mean_a) and np.isfinite(mean_b)):
        return np.nan, 0

    ord_a = np.argsort(mjd_a)
    ord_b = np.argsort(mjd_b)
    ta, ma, ea = mjd_a[ord_a], mag_a[ord_a], err_a[ord_a]
    tb, mb, eb = mjd_b[ord_b], mag_b[ord_b], err_b[ord_b]

    pairs_a: list[int] = []
    pairs_b: list[int] = []
    i = 0
    j = 0
    na, nb = len(ta), len(tb)

    # Greedy two-pointer matching of closest pairs within max_dt_days
    while i < na and j < nb:
        dt = tb[j] - ta[i]
        if abs(dt) <= max_dt_days:
            # Check if next index in b is an even closer match to ta[i]
            while j + 1 < nb and abs(tb[j + 1] - ta[i]) < abs(tb[j] - ta[i]):
                j += 1
            # Check if next index in a is an even closer match to tb[j]
            while i + 1 < na and abs(tb[j] - ta[i + 1]) < abs(tb[j] - ta[i]):
                i += 1
            if ea[i] > 0 and eb[j] > 0:
                pairs_a.append(i)
                pairs_b.append(j)
            i += 1
            j += 1
        elif dt < -max_dt_days:
            j += 1
        else:
            i += 1

    n_pairs = len(pairs_a)
    if n_pairs < 2:
        return np.nan, n_pairs

    scale = np.sqrt(n_pairs / (n_pairs - 1.0))
    da = scale * (ma[pairs_a] - mean_a) / ea[pairs_a]
    db = scale * (mb[pairs_b] - mean_b) / eb[pairs_b]
    pk = da * db
    stetson_j = float(np.mean(np.sign(pk) * np.sqrt(np.abs(pk))))
    return stetson_j, n_pairs


def _compute_band_features(band_df: pd.DataFrame, suffix: str) -> dict[str, Any]:
    if band_df.empty:
        return {
            f"n_obs_{suffix}": 0,
            f"median_mag_{suffix}": np.nan,
            f"weighted_mean_{suffix}": np.nan,
            f"weighted_std_{suffix}": np.nan,
            f"mad_sigma_{suffix}": np.nan,
            f"amp_95_05_{suffix}": np.nan,
            f"reduced_chi2_{suffix}": np.nan,
            f"von_neumann_eta_{suffix}": np.nan,
            f"stetson_k_{suffix}": np.nan,
            f"skewness_{suffix}": np.nan,
            f"kurtosis_{suffix}": np.nan,
        }

    mjds = band_df["mjd"].to_numpy(dtype=float)
    mags = band_df["mag"].to_numpy(dtype=float)
    errs = band_df["magerr"].to_numpy(dtype=float)

    med = float(np.median(mags))
    mad_sig = float(MAD_SCALE * np.median(np.abs(mags - med)))
    amp = float(np.percentile(mags, 95) - np.percentile(mags, 5)) if len(mags) >= 5 else np.nan
    w_mean, w_std = _weighted_mean_and_std(mags, errs)
    rchi2 = _reduced_chi2(mags, errs, w_mean)
    eta = _von_neumann_eta(mjds, mags)
    sk = _stetson_k(mags, errs, w_mean)
    m_skew = float(skew(mags, bias=False)) if len(mags) >= 3 else np.nan
    m_kurt = float(kurtosis(mags, bias=False)) if len(mags) >= 4 else np.nan

    return {
        f"n_obs_{suffix}": int(len(mags)),
        f"median_mag_{suffix}": med,
        f"weighted_mean_{suffix}": w_mean,
        f"weighted_std_{suffix}": w_std,
        f"mad_sigma_{suffix}": mad_sig,
        f"amp_95_05_{suffix}": amp,
        f"reduced_chi2_{suffix}": rchi2,
        f"von_neumann_eta_{suffix}": eta,
        f"stetson_k_{suffix}": sk,
        f"skewness_{suffix}": m_skew,
        f"kurtosis_{suffix}": m_kurt,
    }


def _compute_noise_floor_zscore(df: pd.DataFrame, primary_band: str) -> np.ndarray:
    """Estimate excess scatter above the magnitude-dependent photometric noise floor."""
    mag_col = "gmag" if "gmag" in df.columns and df["gmag"].notna().any() else f"median_mag_{primary_band}"
    sig_col = f"mad_sigma_{primary_band}"

    zscores = np.full(len(df), np.nan, dtype=float)
    valid = df[mag_col].notna() & df[sig_col].notna() & (df[sig_col] > 0)
    n_valid = int(valid.sum())
    if n_valid < 5:
        return zscores

    x = df.loc[valid, mag_col].to_numpy(dtype=float)
    y = np.log10(df.loc[valid, sig_col].to_numpy(dtype=float))

    # Iterative sigma-clipped polynomial fit to model the constant-star noise floor
    deg = 2 if n_valid >= 15 else 1
    inliers = np.ones(n_valid, dtype=bool)
    coeffs = np.polyfit(x, y, deg=deg)
    for _ in range(3):
        if int(np.sum(inliers)) <= deg + 1:
            break
        coeffs = np.polyfit(x[inliers], y[inliers], deg=deg)
        resid = y - np.polyval(coeffs, x)
        med_r = float(np.median(resid[inliers]))
        mad_r = float(MAD_SCALE * np.median(np.abs(resid[inliers] - med_r)))
        if mad_r <= 0:
            break
        inliers = np.abs(resid - med_r) <= 3.0 * mad_r

    resid_all = y - np.polyval(coeffs, x)
    med_in = float(np.median(resid_all[inliers])) if np.any(inliers) else float(np.median(resid_all))
    mad_in = float(MAD_SCALE * np.median(np.abs(resid_all[inliers] - med_in))) if np.any(inliers) else 0.0
    if mad_in > 0:
        zscores[valid.to_numpy()] = (resid_all - med_in) / mad_in
    else:
        zscores[valid.to_numpy()] = 0.0
    return zscores


def run_variability_screening(config: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame, VariabilityStats]:
    """Compute variability features for all cleaned light curves and flag candidates."""
    paths = config["paths"]
    var_cfg = config.get("variability", {})

    parquet_path = Path(paths["processed_parquet"])
    metadata_path = Path(paths["metadata_csv"])
    variability_csv_path = Path(paths["variability_csv"])
    candidates_csv_path = Path(paths["candidates_csv"])
    variability_csv_path.parent.mkdir(parents=True, exist_ok=True)
    candidates_csv_path.parent.mkdir(parents=True, exist_ok=True)

    primary = str(var_cfg.get("primary_band", "zr"))
    secondary = str(var_cfg.get("secondary_band", "zg"))
    max_dt = float(var_cfg.get("stetson_pair_max_dt_days", 0.5))
    chi2_thresh = float(var_cfg.get("chi2_threshold", 2.5))
    eta_thresh = float(var_cfg.get("eta_threshold", 1.5))
    stetson_j_thresh = float(var_cfg.get("stetson_j_threshold", 0.5))
    nf_thresh = float(var_cfg.get("noise_floor_sigma_threshold", 3.0))
    min_triggers = int(var_cfg.get("min_triggers_for_candidate", 1))

    if not parquet_path.exists():
        raise FileNotFoundError(f"Processed light curves not found: {parquet_path}")

    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)

    gmag_map: dict[str, float] = {}
    if metadata_path.exists():
        meta_df = pd.read_csv(metadata_path)
        if "source_id" in meta_df.columns and "gmag" in meta_df.columns:
            meta_df["source_id"] = meta_df["source_id"].astype(str)
            gmag_map = dict(zip(meta_df["source_id"], pd.to_numeric(meta_df["gmag"], errors="coerce")))

    logger.info(
        "Computing variability features for %d stars from %s",
        lc_df["source_id"].nunique(),
        parquet_path,
    )

    rows: list[dict[str, Any]] = []
    for source_id, star_df in lc_df.groupby("source_id", sort=False):
        ra = float(star_df["ra"].iloc[0])
        dec = float(star_df["dec"].iloc[0])
        gmag = float(gmag_map.get(source_id, np.nan))

        df_p = star_df[star_df["filtercode"] == primary]
        df_s = star_df[star_df["filtercode"] == secondary]

        feat_p = _compute_band_features(df_p, primary)
        feat_s = _compute_band_features(df_s, secondary)

        stetson_j, n_pairs = _stetson_j_multiband(
            df_p["mjd"].to_numpy(dtype=float),
            df_p["mag"].to_numpy(dtype=float),
            df_p["magerr"].to_numpy(dtype=float),
            feat_p[f"weighted_mean_{primary}"],
            df_s["mjd"].to_numpy(dtype=float),
            df_s["mag"].to_numpy(dtype=float),
            df_s["magerr"].to_numpy(dtype=float),
            feat_s[f"weighted_mean_{secondary}"],
            max_dt_days=max_dt,
        )

        row: dict[str, Any] = {
            "source_id": source_id,
            "ra": ra,
            "dec": dec,
            "gmag": gmag,
            **feat_p,
            **feat_s,
            "stetson_j": stetson_j,
            "n_stetson_pairs": n_pairs,
        }
        rows.append(row)

    features_df = pd.DataFrame(rows)
    if features_df.empty:
        features_df.to_csv(variability_csv_path, index=False)
        features_df.to_csv(candidates_csv_path, index=False)
        stats = VariabilityStats(
            total_stars=0,
            candidates_flagged=0,
            trigger_counts={},
            variability_csv_path=variability_csv_path,
            candidates_csv_path=candidates_csv_path,
        )
        return features_df, features_df, stats

    features_df[f"noise_floor_zscore_{primary}"] = _compute_noise_floor_zscore(features_df, primary)

    trig_chi2 = features_df[f"reduced_chi2_{primary}"].fillna(-np.inf) >= chi2_thresh
    trig_eta = (features_df[f"von_neumann_eta_{primary}"].fillna(np.inf) <= eta_thresh) & (
        features_df[f"n_obs_{primary}"] >= 20
    )
    trig_stetson = (features_df["stetson_j"].fillna(-np.inf) >= stetson_j_thresh) & (
        features_df["n_stetson_pairs"] >= 10
    )
    trig_nf = features_df[f"noise_floor_zscore_{primary}"].fillna(-np.inf) >= nf_thresh

    features_df["trigger_chi2"] = trig_chi2
    features_df["trigger_eta"] = trig_eta
    features_df["trigger_stetson_j"] = trig_stetson
    features_df["trigger_noise_floor"] = trig_nf
    features_df["n_triggers"] = (
        trig_chi2.astype(int)
        + trig_eta.astype(int)
        + trig_stetson.astype(int)
        + trig_nf.astype(int)
    )
    features_df["is_variable_candidate"] = features_df["n_triggers"] >= min_triggers

    # Composite score for ranking (higher = stronger variability evidence)
    chi2_score = np.log1p(np.clip(features_df[f"reduced_chi2_{primary}"].fillna(1.0) - 1.0, 0.0, None))
    eta_score = np.clip(2.0 - features_df[f"von_neumann_eta_{primary}"].fillna(2.0), 0.0, 2.0) * 2.0
    stetson_score = np.clip(features_df["stetson_j"].fillna(0.0), 0.0, None)
    nf_score = np.clip(features_df[f"noise_floor_zscore_{primary}"].fillna(0.0), 0.0, None) * 0.5
    features_df["variability_score"] = chi2_score + eta_score + stetson_score + nf_score

    features_df = features_df.sort_values(
        ["is_variable_candidate", "n_triggers", "variability_score"],
        ascending=[False, False, False],
        ignore_index=True,
    )
    candidates_df = features_df[features_df["is_variable_candidate"]].copy().reset_index(drop=True)

    features_df.to_csv(variability_csv_path, index=False)
    candidates_df.to_csv(candidates_csv_path, index=False)

    trigger_counts = {
        "reduced_chi2": int(trig_chi2.sum()),
        "von_neumann_eta": int(trig_eta.sum()),
        "stetson_j": int(trig_stetson.sum()),
        "noise_floor": int(trig_nf.sum()),
    }
    stats = VariabilityStats(
        total_stars=len(features_df),
        candidates_flagged=len(candidates_df),
        trigger_counts=trigger_counts,
        variability_csv_path=variability_csv_path,
        candidates_csv_path=candidates_csv_path,
    )
    logger.info(
        "Variability screening complete: %d/%d stars flagged as candidates (triggers=%s)",
        stats.candidates_flagged,
        stats.total_stars,
        trigger_counts,
    )
    return features_df, candidates_df, stats
