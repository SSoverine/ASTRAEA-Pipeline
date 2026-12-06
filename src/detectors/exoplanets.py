"""Exoplanet transit & shallow eclipsing-body detector using tuned Box Least Squares (BLS)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy.timeseries import BoxLeastSquares

logger = logging.getLogger(__name__)


def _odd_even_depth_sigma(
    mjd: np.ndarray,
    mag: np.ndarray,
    period: float,
    t0: float,
    duration: float,
) -> float:
    """Estimate odd-vs-even transit depth consistency in sigma (low = planetary, high = EB)."""
    if not (np.isfinite(period) and np.isfinite(t0) and np.isfinite(duration) and period > 0):
        return np.nan
    cycles = np.round((mjd - t0) / period).astype(int)
    phase_dt = np.abs(((mjd - t0 + 0.5 * period) % period) - 0.5 * period)
    in_transit = phase_dt <= 0.5 * duration

    odd_mags = mag[in_transit & (cycles % 2 != 0)]
    even_mags = mag[in_transit & (cycles % 2 == 0)]
    if len(odd_mags) < 2 or len(even_mags) < 2:
        return np.nan

    diff = abs(float(np.median(odd_mags)) - float(np.median(even_mags)))
    err = float(np.hypot(np.std(odd_mags) / np.sqrt(len(odd_mags)), np.std(even_mags) / np.sqrt(len(even_mags))))
    return diff / err if err > 0 else 0.0


def run_exoplanet_detector(config: dict[str, Any], max_targets: int = 80) -> pd.DataFrame:
    """Screen cleaned ZTF light curves for shallow, narrow periodic transit candidates."""
    paths = config["paths"]
    parquet_path = Path(paths["processed_parquet"])
    var_path = Path(paths["variability_csv"])
    out_path = Path(paths.get("exoplanets_csv", "data/processed/detections_exoplanets.csv"))
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not parquet_path.exists() or not var_path.exists():
        empty = pd.DataFrame()
        empty.to_csv(out_path, index=False)
        return empty

    var_df = pd.read_csv(var_path)
    var_df["source_id"] = var_df["source_id"].astype(str)

    # Prioritize stars with low baseline scatter and positive skewness (faintward dips)
    # or elevated reduced_chi2 without huge chaotic amplitude
    cand_pool = var_df[
        (var_df["n_obs_zr"] >= 80)
        & (var_df["amp_95_05_zr"].fillna(99) <= 0.5)
    ].copy()
    cand_pool["pre_score"] = (
        np.clip(cand_pool["skewness_zr"].fillna(0.0), 0.0, 5.0) * 2.0
        + np.log1p(np.clip(cand_pool["reduced_chi2_zr"].fillna(1.0) - 1.0, 0.0, 50.0))
        + np.clip(cand_pool["stetson_j"].fillna(0.0), 0.0, 5.0)
    )
    cand_pool = cand_pool.sort_values("pre_score", ascending=False).head(max_targets)

    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)
    lc_df = lc_df[(lc_df["source_id"].isin(cand_pool["source_id"])) & (lc_df["filtercode"] == "zr")]
    grouped = {sid: grp for sid, grp in lc_df.groupby("source_id", sort=False)}

    freqs = np.linspace(1.0 / 20.0, 1.0 / 0.4, 8000)
    periods_grid = 1.0 / freqs
    durations = np.array([0.03, 0.06, 0.10, 0.15], dtype=float)
    alias_periods = [1.0, 0.99727, 0.5, 0.49863, 2.0]

    rows: list[dict[str, Any]] = []
    for row in cand_pool.itertuples(index=False):
        sid = str(row.source_id)
        grp = grouped.get(sid)
        if grp is None or len(grp) < 80:
            continue

        mjd = grp["mjd"].to_numpy(dtype=float)
        mag = grp["mag"].to_numpy(dtype=float)
        err = grp["magerr"].to_numpy(dtype=float)

        try:
            bls = BoxLeastSquares(mjd, -mag, dy=err)
            res = bls.power(periods_grid, durations, objective="snr")
        except Exception:
            continue

        p_arr = np.asarray(res.period, dtype=float)
        snr_arr = np.asarray(res.power, dtype=float)
        is_alias = np.zeros(len(p_arr), dtype=bool)
        for ap in alias_periods:
            is_alias |= np.abs(p_arr - ap) <= (ap * 0.015)

        valid = np.where((~is_alias) & np.isfinite(snr_arr))[0]
        if len(valid) == 0:
            continue

        best_i = int(valid[np.argmax(snr_arr[valid])])
        best_p = float(p_arr[best_i])
        best_dur = float(res.duration[best_i])
        best_depth = float(res.depth[best_i])
        best_t0 = float(res.transit_time[best_i])
        best_snr = float(snr_arr[best_i])
        duty_cycle = best_dur / best_p
        odd_even = _odd_even_depth_sigma(mjd, mag, best_p, best_t0, best_dur)

        # Exoplanet-like scoring: high BLS SNR, shallow depth (<0.15 mag), narrow duty cycle (<0.12)
        depth_bonus = 1.0 if (0.008 <= best_depth <= 0.15) else 0.4
        duty_bonus = 1.0 if duty_cycle <= 0.12 else 0.5
        exo_score = best_snr * depth_bonus * duty_bonus

        if best_snr >= 6.0 and best_depth > 0.005:
            rows.append(
                {
                    "source_id": sid,
                    "ra": float(row.ra),
                    "dec": float(row.dec),
                    "gmag": float(row.gmag) if pd.notna(row.gmag) else np.nan,
                    "module": "exoplanets",
                    "best_period_days": best_p,
                    "transit_duration_hr": best_dur * 24.0,
                    "transit_depth_mag": best_depth,
                    "transit_t0_mjd": best_t0,
                    "bls_snr": best_snr,
                    "duty_cycle": duty_cycle,
                    "odd_even_sigma": odd_even,
                    "stetson_j": float(row.stetson_j) if pd.notna(row.stetson_j) else np.nan,
                    "skewness_zr": float(row.skewness_zr) if pd.notna(row.skewness_zr) else np.nan,
                    "module_score": exo_score,
                    "subtype": "Transit Candidate" if (best_depth <= 0.12 and duty_cycle <= 0.10) else "Shallow EB / Transit",
                }
            )

    out_df = pd.DataFrame(rows)
    if not out_df.empty:
        out_df = out_df.sort_values("module_score", ascending=False, ignore_index=True)
    out_df.to_csv(out_path, index=False)
    logger.info("Exoplanet transit detector complete: %d candidates saved to %s", len(out_df), out_path)
    return out_df
