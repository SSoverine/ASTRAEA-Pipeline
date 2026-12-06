"""Unified runner for selectable astrophysical detection modules."""

from __future__ import annotations

import logging
from typing import Any

from src.detectors.exoplanets import run_exoplanet_detector
from src.detectors.other_stars import run_ml_anomaly_detector
from src.detectors.quasars_galaxies import run_quasar_galaxy_detector
from src.detectors.supernovae import run_supernova_detector
from src.periodogram import run_periodogram_search
from src.variability import run_variability_screening

logger = logging.getLogger(__name__)

AVAILABLE_MODULES: list[dict[str, Any]] = [
    {
        "id": "variable_stars",
        "name": "Variable Stars",
        "short_name": "Variables",
        "description": "Periodic & rotational stars (BY, ROT, EA, EW, RR, DSCT) via Stetson J, chi2, Lomb-Scargle & BLS.",
        "default_enabled": True,
    },
    {
        "id": "exoplanets",
        "name": "Exoplanet Transits",
        "short_name": "Exoplanets",
        "description": "Shallow, narrow periodic transit dips via tuned Box Least Squares + odd/even depth check.",
        "default_enabled": True,
    },
    {
        "id": "supernovae",
        "name": "Supernovae & Transients",
        "short_name": "Supernovae",
        "description": "Fast brightenings, novae, dwarf novae (CVs), and M-dwarf superflares with dual-band confirmation.",
        "default_enabled": True,
    },
    {
        "id": "quasars_galaxies",
        "name": "Quasars & Galaxies",
        "short_name": "QSO / Galaxies",
        "description": "Extragalactic AGN/QSOs and active galaxies via red-noise structure function, low eta & WISE W1-W2.",
        "default_enabled": True,
    },
    {
        "id": "ml_anomalies",
        "name": "Other Stars & ML Anomalies",
        "short_name": "ML Anomalies",
        "description": "Unsupervised Isolation Forest anomaly detection for dippers, outbursts, compact stars & unknowns.",
        "default_enabled": True,
    },
]


def run_selected_modules(
    selected_modules: list[str],
    config: dict[str, Any],
    progress_cb: Any = None,
) -> dict[str, int]:
    """Execute the user-selected detection modules on the processed Parquet dataset."""
    selected = set(selected_modules)
    counts: dict[str, int] = {}

    def _notify(msg: str, pct: int) -> None:
        logger.info("[%d%%] %s", pct, msg)
        if progress_cb:
            progress_cb(msg, pct)

    # Always ensure variability features exist since other modules use them
    _notify("Computing core multi-band variability features...", 15)
    features_df, candidates_df, var_stats = run_variability_screening(config)

    if "variable_stars" in selected:
        _notify("Running Lomb-Scargle & BLS periodograms (Variable Stars)...", 35)
        _, per_stats = run_periodogram_search(candidates_df, config)
        counts["variable_stars"] = per_stats.stars_analyzed

    if "exoplanets" in selected:
        _notify("Scanning for Exoplanet Transits (tuned BLS)...", 55)
        exo_df = run_exoplanet_detector(config)
        counts["exoplanets"] = len(exo_df)

    if "supernovae" in selected:
        _notify("Scanning for Supernovae & Eruptive Transients...", 70)
        sn_df = run_supernova_detector(config)
        counts["supernovae"] = len(sn_df)

    if "quasars_galaxies" in selected:
        _notify("Scanning for Quasars (AGN) & Active Galaxies...", 85)
        qso_df = run_quasar_galaxy_detector(config)
        counts["quasars_galaxies"] = len(qso_df)

    if "ml_anomalies" in selected:
        _notify("Running Isolation Forest ML Anomaly Detection...", 95)
        anom_df = run_ml_anomaly_detector(config)
        counts["ml_anomalies"] = len(anom_df)

    _notify("All selected detection modules completed.", 100)
    return counts
