"""Parallel period search using Lomb-Scargle and Box Least Squares (BLS) with alias masking."""

from __future__ import annotations

import logging
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from astropy.timeseries import BoxLeastSquares, LombScargle
from tqdm import tqdm

logger = logging.getLogger(__name__)


@dataclass
class PeriodogramStats:
    """Summary statistics from periodogram analysis."""

    stars_analyzed: int
    significant_ls: int
    significant_bls: int
    significant_any: int
    periodogram_csv_path: Path


def _alias_mask(
    periods: np.ndarray,
    alias_periods: list[float],
    tolerance_frac: float,
) -> np.ndarray:
    is_alias = np.zeros(len(periods), dtype=bool)
    for ap in alias_periods:
        if ap <= 0:
            continue
        is_alias |= np.abs(periods - ap) <= (ap * tolerance_frac)
    return is_alias


def _run_lomb_scargle(
    mjd: np.ndarray,
    mag: np.ndarray,
    magerr: np.ndarray,
    min_period: float,
    max_period: float,
    samples_per_peak: int,
    alias_periods: list[float],
    alias_tol: float,
) -> dict[str, Any]:
    baseline = float(np.max(mjd) - np.min(mjd))
    eff_max_period = min(max_period, max(min_period * 2.0, baseline / 2.0))
    if len(mjd) < 10 or eff_max_period <= min_period:
        return {
            "ls_period_days": np.nan,
            "ls_power": np.nan,
            "ls_fap": np.nan,
            "ls_raw_period_days": np.nan,
            "ls_raw_was_alias": False,
        }

    ls = LombScargle(mjd, mag, magerr)
    freqs, power = ls.autopower(
        minimum_frequency=1.0 / eff_max_period,
        maximum_frequency=1.0 / min_period,
        samples_per_peak=samples_per_peak,
    )
    periods = 1.0 / freqs

    raw_idx = int(np.argmax(power))
    raw_period = float(periods[raw_idx])

    alias = _alias_mask(periods, alias_periods, alias_tol)
    raw_was_alias = bool(alias[raw_idx])

    valid_idx = np.where(~alias)[0]
    best_idx = raw_idx if len(valid_idx) == 0 else int(valid_idx[np.argmax(power[valid_idx])])

    best_period = float(periods[best_idx])
    best_power = float(power[best_idx])
    try:
        fap = float(ls.false_alarm_probability(best_power, method="baluev"))
    except Exception:
        fap = np.nan

    return {
        "ls_period_days": best_period,
        "ls_power": best_power,
        "ls_fap": fap,
        "ls_raw_period_days": raw_period,
        "ls_raw_was_alias": raw_was_alias,
    }


def _evaluate_secondary_ls(
    mjd: np.ndarray,
    mag: np.ndarray,
    magerr: np.ndarray,
    period_days: float,
) -> tuple[float, float]:
    if len(mjd) < 10 or not np.isfinite(period_days) or period_days <= 0:
        return np.nan, np.nan
    ls = LombScargle(mjd, mag, magerr)
    power = float(ls.power(1.0 / period_days))
    try:
        fap = float(ls.false_alarm_probability(power, method="baluev"))
    except Exception:
        fap = np.nan
    return power, fap


def _run_bls(
    mjd: np.ndarray,
    mag: np.ndarray,
    magerr: np.ndarray,
    min_period: float,
    max_period: float,
    durations: list[float],
    n_frequencies: int,
    alias_periods: list[float],
    alias_tol: float,
) -> dict[str, Any]:
    baseline = float(np.max(mjd) - np.min(mjd))
    eff_max_period = min(max_period, max(min_period * 2.0, baseline / 2.0))
    valid_durations = sorted(d for d in durations if 0 < d < min_period * 0.9)

    empty_res = {
        "bls_period_days": np.nan,
        "bls_duration_days": np.nan,
        "bls_depth_mag": np.nan,
        "bls_t0_mjd": np.nan,
        "bls_snr": np.nan,
    }
    if len(mjd) < 20 or not valid_durations or eff_max_period <= min_period:
        return empty_res

    neg_mag = -mag
    bls = BoxLeastSquares(mjd, neg_mag, dy=magerr)

    freqs = np.linspace(1.0 / eff_max_period, 1.0 / min_period, max(1000, int(n_frequencies)))
    periods_grid = 1.0 / freqs

    try:
        results = bls.power(
            periods_grid,
            np.array(valid_durations, dtype=float),
            objective="snr",
        )
    except Exception:
        return empty_res

    periods = np.asarray(results.period, dtype=float)
    power = np.asarray(results.power, dtype=float)
    alias = _alias_mask(periods, alias_periods, alias_tol)
    valid_idx = np.where((~alias) & np.isfinite(power))[0]
    if len(valid_idx) == 0:
        return empty_res

    idx = int(valid_idx[np.argmax(power[valid_idx])])
    coarse_period = float(periods[idx])

    p_lo = max(min_period, coarse_period * 0.995)
    p_hi = min(eff_max_period, coarse_period * 1.005)
    fine_periods = np.linspace(p_lo, p_hi, 500)
    try:
        fine_res = bls.power(
            fine_periods,
            np.array(valid_durations, dtype=float),
            objective="snr",
        )
        f_periods = np.asarray(fine_res.period, dtype=float)
        f_power = np.asarray(fine_res.power, dtype=float)
        f_alias = _alias_mask(f_periods, alias_periods, alias_tol)
        f_valid = np.where((~f_alias) & np.isfinite(f_power))[0]
        if len(f_valid) > 0:
            f_idx = int(f_valid[np.argmax(f_power[f_valid])])
            if float(f_power[f_idx]) >= float(power[idx]):
                return {
                    "bls_period_days": float(f_periods[f_idx]),
                    "bls_duration_days": float(fine_res.duration[f_idx]),
                    "bls_depth_mag": float(fine_res.depth[f_idx]),
                    "bls_t0_mjd": float(fine_res.transit_time[f_idx]),
                    "bls_snr": float(f_power[f_idx]),
                }
    except Exception:
        pass

    return {
        "bls_period_days": coarse_period,
        "bls_duration_days": float(results.duration[idx]),
        "bls_depth_mag": float(results.depth[idx]),
        "bls_t0_mjd": float(results.transit_time[idx]),
        "bls_snr": float(power[idx]),
    }


def _periodogram_worker(task: tuple[Any, ...]) -> dict[str, Any]:
    """Top-level picklable worker executing Lomb-Scargle + BLS for one target star."""
    (
        meta_dict,
        mjd_p,
        mag_p,
        err_p,
        mjd_s,
        mag_s,
        err_s,
        params,
    ) = task

    ls_res = _run_lomb_scargle(
        mjd_p,
        mag_p,
        err_p,
        min_period=params["min_p"],
        max_period=params["max_p"],
        samples_per_peak=params["ls_spp"],
        alias_periods=params["alias_periods"],
        alias_tol=params["alias_tol"],
    )

    zg_power, zg_fap = _evaluate_secondary_ls(mjd_s, mag_s, err_s, ls_res["ls_period_days"])

    bls_res = _run_bls(
        mjd_p,
        mag_p,
        err_p,
        min_period=params["bls_min_p"],
        max_period=params["bls_max_p"],
        durations=params["bls_durations"],
        n_frequencies=params["bls_n_freq"],
        alias_periods=params["alias_periods"],
        alias_tol=params["alias_tol"],
    )

    sig_ls = bool(np.isfinite(ls_res["ls_fap"]) and ls_res["ls_fap"] <= params["ls_fap_thresh"])
    sig_bls = bool(np.isfinite(bls_res["bls_snr"]) and bls_res["bls_snr"] >= params["bls_snr_thresh"])
    skew_p = meta_dict["skew_p"]

    if sig_bls and (not sig_ls or (np.isfinite(skew_p) and skew_p > 0.5)):
        suggested_method = "bls"
        best_period = bls_res["bls_period_days"]
    elif sig_ls:
        suggested_method = "lomb_scargle"
        best_period = ls_res["ls_period_days"]
    else:
        suggested_method = "none"
        best_period = np.nan

    secondary = params["secondary"]
    return {
        "source_id": meta_dict["source_id"],
        "ra": meta_dict["ra"],
        "dec": meta_dict["dec"],
        "gmag": meta_dict["gmag"],
        "variability_score": meta_dict["variability_score"],
        "is_variable_candidate": meta_dict["is_variable_candidate"],
        **ls_res,
        f"ls_{secondary}_power": zg_power,
        f"ls_{secondary}_fap": zg_fap,
        **bls_res,
        "significant_ls": sig_ls,
        "significant_bls": sig_bls,
        "suggested_method": suggested_method,
        "best_period_days": best_period,
    }


def run_periodogram_search(
    targets_df: pd.DataFrame,
    config: dict[str, Any],
) -> tuple[pd.DataFrame, PeriodogramStats]:
    """Run Lomb-Scargle and BLS period searches in parallel across CPU cores."""
    paths = config["paths"]
    var_cfg = config.get("variability", {})
    per_cfg = config.get("periodogram", {})
    perf_cfg = config.get("performance", {})

    parquet_path = Path(paths["processed_parquet"])
    out_csv_path = Path(paths["periodogram_csv"])
    out_csv_path.parent.mkdir(parents=True, exist_ok=True)

    primary = str(var_cfg.get("primary_band", "zr"))
    secondary = str(var_cfg.get("secondary_band", "zg"))

    params = {
        "secondary": secondary,
        "min_p": float(per_cfg.get("min_period_days", 0.05)),
        "max_p": float(per_cfg.get("max_period_days", 300.0)),
        "ls_spp": int(per_cfg.get("ls_samples_per_peak", 10)),
        "ls_fap_thresh": float(per_cfg.get("ls_fap_threshold", 0.001)),
        "bls_min_p": float(per_cfg.get("bls_min_period_days", 0.25)),
        "bls_max_p": float(per_cfg.get("bls_max_period_days", 30.0)),
        "bls_durations": [float(d) for d in per_cfg.get("bls_durations_days", [0.02, 0.04, 0.08, 0.15])],
        "bls_n_freq": int(per_cfg.get("bls_n_frequencies", 20000)),
        "bls_snr_thresh": float(per_cfg.get("bls_snr_threshold", 6.0)),
        "alias_periods": [
            float(p)
            for p in per_cfg.get(
                "alias_periods_days",
                [1.0, 0.99726957, 1.03505, 0.96724, 0.5, 0.49863478, 0.33333333, 0.25, 0.20, 29.53059],
            )
        ],
        "alias_tol": float(per_cfg.get("alias_tolerance_frac", 0.015)),
    }

    if targets_df.empty:
        empty_df = pd.DataFrame()
        empty_df.to_csv(out_csv_path, index=False)
        return empty_df, PeriodogramStats(0, 0, 0, 0, out_csv_path)

    target_ids = targets_df["source_id"].astype(str).tolist()
    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)
    lc_df = lc_df[lc_df["source_id"].isin(target_ids)]
    grouped = {sid: grp for sid, grp in lc_df.groupby("source_id", sort=False)}

    tasks: list[tuple[Any, ...]] = []
    for trow in targets_df.itertuples(index=False):
        sid = str(trow.source_id)
        star_df = grouped.get(sid)
        if star_df is None or star_df.empty:
            continue
        df_p = star_df[star_df["filtercode"] == primary]
        df_s = star_df[star_df["filtercode"] == secondary]
        meta_dict = {
            "source_id": sid,
            "ra": float(getattr(trow, "ra", np.nan)),
            "dec": float(getattr(trow, "dec", np.nan)),
            "gmag": float(getattr(trow, "gmag", np.nan)),
            "variability_score": float(getattr(trow, "variability_score", np.nan)),
            "is_variable_candidate": bool(getattr(trow, "is_variable_candidate", False)),
            "skew_p": float(getattr(trow, f"skewness_{primary}", np.nan)),
        }
        tasks.append(
            (
                meta_dict,
                df_p["mjd"].to_numpy(dtype=float),
                df_p["mag"].to_numpy(dtype=float),
                df_p["magerr"].to_numpy(dtype=float),
                df_s["mjd"].to_numpy(dtype=float),
                df_s["mag"].to_numpy(dtype=float),
                df_s["magerr"].to_numpy(dtype=float),
                params,
            )
        )

    n_workers = min(
        int(perf_cfg.get("periodogram_workers", 16)),
        max(1, (os.cpu_count() or 4) - 1),
        max(1, len(tasks)),
    )

    logger.info(
        "Running parallel Lomb-Scargle & BLS periodograms on %d stars across %d CPU workers (P=[%.3f, %.1f] d)",
        len(tasks),
        n_workers,
        params["min_p"],
        params["max_p"],
    )

    rows: list[dict[str, Any]] = []
    if n_workers > 1 and len(tasks) >= 4:
        with ProcessPoolExecutor(max_workers=n_workers) as executor:
            futures = [executor.submit(_periodogram_worker, t) for t in tasks]
            for fut in tqdm(
                as_completed(futures),
                total=len(futures),
                desc="Computing periodograms",
                unit="star",
            ):
                rows.append(fut.result())
    else:
        for t in tqdm(tasks, desc="Computing periodograms", unit="star"):
            rows.append(_periodogram_worker(t))

    res_df = pd.DataFrame(rows)
    if not res_df.empty:
        res_df = res_df.sort_values(
            ["significant_ls", "significant_bls", "ls_power", "bls_snr"],
            ascending=[False, False, False, False],
            ignore_index=True,
        )

    res_df.to_csv(out_csv_path, index=False)

    sig_ls_n = int(res_df["significant_ls"].sum()) if not res_df.empty else 0
    sig_bls_n = int(res_df["significant_bls"].sum()) if not res_df.empty else 0
    sig_any_n = int((res_df["significant_ls"] | res_df["significant_bls"]).sum()) if not res_df.empty else 0

    stats = PeriodogramStats(
        stars_analyzed=len(res_df),
        significant_ls=sig_ls_n,
        significant_bls=sig_bls_n,
        significant_any=sig_any_n,
        periodogram_csv_path=out_csv_path,
    )
    logger.info(
        "Periodogram search complete: analyzed=%d, sig_ls=%d, sig_bls=%d, sig_any=%d",
        stats.stars_analyzed,
        stats.significant_ls,
        stats.significant_bls,
        stats.significant_any,
    )
    return res_df, stats
