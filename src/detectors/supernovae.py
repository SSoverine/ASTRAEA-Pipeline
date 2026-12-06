"""Supernova, Nova, Cataclysmic Variable, and Eruptive Transient detector."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
MAD_SCALE = 1.4826


def run_supernova_detector(config: dict[str, Any]) -> pd.DataFrame:
    """Detect sudden brightening outbursts (SNe, CVs, Dwarf Novae, M-dwarf superflares)."""
    paths = config["paths"]
    parquet_path = Path(paths["processed_parquet"])
    var_path = Path(paths["variability_csv"])
    out_path = Path(paths.get("supernovae_csv", "data/processed/detections_supernovae.csv"))
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not parquet_path.exists():
        empty = pd.DataFrame()
        empty.to_csv(out_path, index=False)
        return empty

    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)

    var_map: dict[str, dict[str, Any]] = {}
    if var_path.exists():
        vdf = pd.read_csv(var_path)
        vdf["source_id"] = vdf["source_id"].astype(str)
        var_map = {str(r["source_id"]): r for r in vdf.to_dict(orient="records")}

    rows: list[dict[str, Any]] = []
    for sid, grp in lc_df.groupby("source_id", sort=False):
        df_r = grp[grp["filtercode"] == "zr"].sort_values("mjd")
        df_g = grp[grp["filtercode"] == "zg"].sort_values("mjd")
        if len(df_r) < 30:
            continue

        mjd_r = df_r["mjd"].to_numpy(dtype=float)
        mag_r = df_r["mag"].to_numpy(dtype=float)
        med_r = float(np.median(mag_r))
        sig_r = float(MAD_SCALE * np.median(np.abs(mag_r - med_r)))
        if sig_r <= 0:
            continue

        # Brightening = mag significantly SMALLER than quiescent baseline
        bright_delta = med_r - mag_r
        bright_sigma = bright_delta / sig_r
        outburst_mask = (bright_sigma >= 4.5) & (bright_delta >= 0.12)
        n_bright = int(np.sum(outburst_mask))
        if n_bright < 2:
            continue

        peak_idx = int(np.argmax(bright_delta))
        peak_mjd = float(mjd_r[peak_idx])
        peak_mag_drop = float(bright_delta[peak_idx])
        peak_snr = float(bright_sigma[peak_idx])

        # Check contiguous window around peak (+/- 60 days)
        win = outburst_mask & (np.abs(mjd_r - peak_mjd) <= 60.0)
        n_win = int(np.sum(win))
        dur_days = float(np.max(mjd_r[win]) - np.min(mjd_r[win])) if n_win >= 2 else 0.0

        # Check dual-band confirmation in zg within +/- 20 days of peak
        zg_confirmed = False
        zg_peak_drop = 0.0
        if len(df_g) >= 10:
            mjd_g = df_g["mjd"].to_numpy(dtype=float)
            mag_g = df_g["mag"].to_numpy(dtype=float)
            med_g = float(np.median(mag_g))
            sig_g = float(MAD_SCALE * np.median(np.abs(mag_g - med_g)))
            near_g = np.abs(mjd_g - peak_mjd) <= 20.0
            if np.any(near_g) and sig_g > 0:
                g_drop = float(np.max(med_g - mag_g[near_g]))
                zg_peak_drop = g_drop
                if g_drop >= 0.10 and (g_drop / sig_g) >= 3.5:
                    zg_confirmed = True

        # Classify transient morphology
        if peak_mag_drop >= 0.8 and 5.0 <= dur_days <= 150.0 and zg_confirmed:
            subtype = "SN / Nova Candidate"
        elif dur_days <= 2.0 and zg_peak_drop > peak_mag_drop:
            subtype = "Flare / CV Outburst"
        elif zg_confirmed:
            subtype = "Dual-Band Brightening"
        else:
            subtype = "Single-Band Outburst"

        score = peak_snr * (1.8 if zg_confirmed else 0.7) * (1.0 + np.log1p(n_win))
        vm = var_map.get(sid, {})
        rows.append(
            {
                "source_id": sid,
                "ra": float(grp["ra"].iloc[0]),
                "dec": float(grp["dec"].iloc[0]),
                "gmag": float(vm.get("gmag", med_r)),
                "module": "supernovae",
                "peak_mjd": peak_mjd,
                "peak_brightening_zr_mag": peak_mag_drop,
                "peak_brightening_zg_mag": zg_peak_drop,
                "peak_snr": peak_snr,
                "event_duration_days": dur_days,
                "n_outburst_epochs": n_win,
                "dual_band_confirmed": zg_confirmed,
                "stetson_j": float(vm.get("stetson_j", np.nan)),
                "skewness_zr": float(vm.get("skewness_zr", np.nan)),
                "module_score": score,
                "subtype": subtype,
            }
        )

    out_df = pd.DataFrame(rows)
    if not out_df.empty:
        out_df = out_df.sort_values("module_score", ascending=False, ignore_index=True)
    out_df.to_csv(out_path, index=False)
    logger.info("Supernova/transient detector complete: %d candidates saved to %s", len(out_df), out_path)
    return out_df
