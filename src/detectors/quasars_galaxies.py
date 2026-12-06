"""Quasar (QSO/AGN) and Active Galaxy variability detector via red-noise / DRW structure function."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _structure_function_ratio(mjd: np.ndarray, mag: np.ndarray) -> float:
    """Compute ratio of long-timescale (>100 d) to short-timescale (<15 d) RMS variability.

    QSOs/AGN follow a Damped Random Walk (red noise), so SF(long) / SF(short) >> 1.
    """
    if len(mjd) < 30:
        return np.nan
    # Subsample to at most 250 epochs for O(N^2) speed
    if len(mjd) > 250:
        idx = np.linspace(0, len(mjd) - 1, 250, dtype=int)
        t = mjd[idx]
        m = mag[idx]
    else:
        t = mjd
        m = mag

    dt = np.abs(t[:, None] - t[None, :])
    dm = np.abs(m[:, None] - m[None, :])
    upper = np.triu_indices(len(t), k=1)
    dt_u = dt[upper]
    dm_u = dm[upper]

    short_mask = (dt_u > 0.2) & (dt_u <= 15.0)
    long_mask = dt_u >= 100.0
    if not np.any(short_mask) or not np.any(long_mask):
        return np.nan

    sf_short = float(np.median(dm_u[short_mask]))
    sf_long = float(np.median(dm_u[long_mask]))
    if sf_short <= 0:
        return np.nan
    return sf_long / sf_short


def run_quasar_galaxy_detector(config: dict[str, Any]) -> pd.DataFrame:
    """Identify QSO/AGN and active galaxy candidates via slow red-noise variability + IR/astrometry."""
    paths = config["paths"]
    parquet_path = Path(paths["processed_parquet"])
    var_path = Path(paths["variability_csv"])
    followup_path = Path("reports/followup_summary.csv")
    out_path = Path(paths.get("quasars_csv", "data/processed/detections_quasars_galaxies.csv"))
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not parquet_path.exists() or not var_path.exists():
        empty = pd.DataFrame()
        empty.to_csv(out_path, index=False)
        return empty

    var_df = pd.read_csv(var_path)
    var_df["source_id"] = var_df["source_id"].astype(str)

    # Pre-filter for slow/correlated variability (low von Neumann eta or strong Stetson J)
    pool = var_df[
        (var_df["von_neumann_eta_zr"].fillna(2.0) <= 1.45)
        | (var_df["stetson_j"].fillna(0.0) >= 0.45)
    ].copy()

    followup_map: dict[str, dict[str, Any]] = {}
    if followup_path.exists():
        fdf = pd.read_csv(followup_path)
        if "source_id" in fdf.columns:
            fdf["source_id"] = fdf["source_id"].astype(str)
            followup_map = {str(r["source_id"]): r for r in fdf.to_dict(orient="records")}

    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)
    lc_df = lc_df[(lc_df["source_id"].isin(pool["source_id"])) & (lc_df["filtercode"] == "zr")]
    grouped = {sid: grp for sid, grp in lc_df.groupby("source_id", sort=False)}

    rows: list[dict[str, Any]] = []
    for row in pool.itertuples(index=False):
        sid = str(row.source_id)
        grp = grouped.get(sid)
        if grp is None or len(grp) < 40:
            continue

        sf_ratio = _structure_function_ratio(
            grp["mjd"].to_numpy(dtype=float),
            grp["mag"].to_numpy(dtype=float),
        )
        eta = float(row.von_neumann_eta_zr) if pd.notna(row.von_neumann_eta_zr) else 2.0
        sj = float(row.stetson_j) if pd.notna(row.stetson_j) else 0.0
        gr_color = (
            float(row.median_mag_zg - row.median_mag_zr)
            if (pd.notna(row.median_mag_zg) and pd.notna(row.median_mag_zr))
            else np.nan
        )

        # Combine red-noise structure function, low eta, Stetson J, and any follow-up WISE/Gaia hints
        f_info = followup_map.get(sid, {})
        w1_w2 = f_info.get("W1_W2", np.nan)
        in_gaia_qso = bool(f_info.get("in_gaia_qso", False))
        plx = f_info.get("Plx", np.nan)
        e_plx = f_info.get("e_Plx", np.nan)

        ir_bonus = 3.0 if (pd.notna(w1_w2) and float(w1_w2) > 0.8) else 0.0
        qso_bonus = 4.0 if in_gaia_qso else 0.0
        blue_bonus = 0.8 if (np.isfinite(gr_color) and gr_color < 0.7) else 0.0
        sf_term = max(0.0, (sf_ratio - 1.0)) * 2.0 if np.isfinite(sf_ratio) else 0.0
        eta_term = max(0.0, 1.5 - eta) * 2.5

        score = sf_term + eta_term + max(0.0, sj) + ir_bonus + qso_bonus + blue_bonus
        if score < 1.5:
            continue

        if in_gaia_qso or (pd.notna(w1_w2) and float(w1_w2) > 0.8):
            subtype = "Confirmed QSO / AGN"
        elif np.isfinite(sf_ratio) and sf_ratio >= 1.6 and np.isfinite(gr_color) and gr_color < 0.7:
            subtype = "QSO / AGN Candidate"
        elif np.isfinite(sf_ratio) and sf_ratio >= 1.5:
            subtype = "Active Galaxy / Long-Term Var"
        else:
            subtype = "Slow Red-Noise Source"

        rows.append(
            {
                "source_id": sid,
                "ra": float(row.ra),
                "dec": float(row.dec),
                "gmag": float(row.gmag) if pd.notna(row.gmag) else np.nan,
                "module": "quasars_galaxies",
                "sf_long_short_ratio": sf_ratio,
                "von_neumann_eta_zr": eta,
                "stetson_j": sj,
                "g_minus_r": gr_color,
                "W1_W2": float(w1_w2) if pd.notna(w1_w2) else np.nan,
                "in_gaia_qso": in_gaia_qso,
                "Plx": float(plx) if pd.notna(plx) else np.nan,
                "e_Plx": float(e_plx) if pd.notna(e_plx) else np.nan,
                "module_score": score,
                "subtype": subtype,
            }
        )

    out_df = pd.DataFrame(rows)
    if not out_df.empty:
        out_df = out_df.sort_values("module_score", ascending=False, ignore_index=True)
    out_df.to_csv(out_path, index=False)
    logger.info("Quasar/Galaxy detector complete: %d candidates saved to %s", len(out_df), out_path)
    return out_df
