"""ML Anomaly & Other Exotic Stars detector (Isolation Forest + Dipper/Flare/Compact tags)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler

logger = logging.getLogger(__name__)


def run_ml_anomaly_detector(config: dict[str, Any], contamination: float = 0.03) -> pd.DataFrame:
    """Run Isolation Forest on light-curve variability features to surface exotic anomalies."""
    paths = config["paths"]
    var_path = Path(paths["variability_csv"])
    out_path = Path(paths.get("anomalies_csv", "data/processed/detections_ml_anomalies.csv"))
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not var_path.exists():
        empty = pd.DataFrame()
        empty.to_csv(out_path, index=False)
        return empty

    df = pd.read_csv(var_path)
    if len(df) < 10:
        empty = pd.DataFrame()
        empty.to_csv(out_path, index=False)
        return empty

    df["source_id"] = df["source_id"].astype(str)
    df["g_minus_r"] = df["median_mag_zg"] - df["median_mag_zr"]
    df["log_chi2_zr"] = np.log1p(np.clip(df["reduced_chi2_zr"].fillna(1.0), 0.0, None))

    feature_cols = [
        "log_chi2_zr",
        "von_neumann_eta_zr",
        "stetson_j",
        "stetson_k_zr",
        "amp_95_05_zr",
        "skewness_zr",
        "kurtosis_zr",
        "mad_sigma_zr",
        "noise_floor_zscore_zr",
        "g_minus_r",
    ]
    avail_cols = [c for c in feature_cols if c in df.columns]
    X = df[avail_cols].copy()
    for c in avail_cols:
        X[c] = pd.to_numeric(X[c], errors="coerce")
        med = float(X[c].median()) if X[c].notna().any() else 0.0
        X[c] = X[c].fillna(med)

    scaler = RobustScaler()
    X_scaled = scaler.fit_transform(X.to_numpy(dtype=float))

    iso = IsolationForest(
        n_estimators=200,
        contamination=min(max(contamination, 0.005), 0.25),
        random_state=42,
        n_jobs=-1,
    )
    preds = iso.fit_predict(X_scaled)
    # decision_function: lower/more negative = more anomalous; negate so higher = more anomalous
    raw_scores = -iso.decision_function(X_scaled)

    df["anomaly_score"] = raw_scores
    df["is_anomaly"] = preds == -1

    subtypes: list[str] = []
    for row in df.itertuples(index=False):
        sk = float(row.skewness_zr) if pd.notna(row.skewness_zr) else 0.0
        sj = float(row.stetson_j) if pd.notna(row.stetson_j) else 0.0
        eta = float(row.von_neumann_eta_zr) if pd.notna(row.von_neumann_eta_zr) else 2.0
        gr = float(row.g_minus_r) if pd.notna(row.g_minus_r) else 0.8

        if sk >= 1.0 and sj >= 0.5:
            subtypes.append("Dipper / Eclipsing Outlier")
        elif sk <= -1.0 and sj >= 0.5:
            subtypes.append("Outburst / Flare Outlier")
        elif eta <= 0.7 and sj >= 0.8:
            subtypes.append("Long-Term / Secular Anomaly")
        elif gr < 0.2:
            subtypes.append("Blue / Compact Star Anomaly")
        else:
            subtypes.append("ML Feature Anomaly")

    df["subtype"] = subtypes
    df["module"] = "ml_anomalies"
    df["module_score"] = df["anomaly_score"]

    # Keep flagged anomalies (plus top 40 overall so the queue is rich)
    anomalies = df[df["is_anomaly"] | (df["anomaly_score"] >= df["anomaly_score"].nlargest(min(40, len(df))).min())].copy()
    anomalies = anomalies.sort_values("anomaly_score", ascending=False, ignore_index=True)

    keep_cols = [
        "source_id", "ra", "dec", "gmag", "module", "anomaly_score", "module_score",
        "subtype", "reduced_chi2_zr", "von_neumann_eta_zr", "stetson_j",
        "amp_95_05_zr", "skewness_zr", "kurtosis_zr", "g_minus_r",
    ]
    avail_keep = [c for c in keep_cols if c in anomalies.columns]
    out_df = anomalies[avail_keep]
    out_df.to_csv(out_path, index=False)
    logger.info("ML Anomaly detector complete: %d anomalies saved to %s", len(out_df), out_path)
    return out_df
