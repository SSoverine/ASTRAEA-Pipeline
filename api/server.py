#!/usr/bin/env python3
"""FastAPI backend serving ZTF light curves, periodograms, cutouts, and selectable scan modules."""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests
import yaml
from astropy.timeseries import BoxLeastSquares, LombScargle
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from src.catalog import build_candidate_catalog
from src.detectors.runner import AVAILABLE_MODULES, run_selected_modules
from src.preprocess import preprocess_light_curves
from src.vsx_export import export_vsx_package, format_coordinates
from src.ztf_fetcher import ZTFFetcher

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("astro.api")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"
DECISIONS_PATH = PROJECT_ROOT / "data/processed/vetting_decisions.json"
RAW_CUTOUTS_DIR = PROJECT_ROOT / "reports/figures/cutouts_raw"
HIPS2FITS_URL = "https://alasky.u-strasbg.fr/hips-image-services/hips2fits"

app = FastAPI(title="Observatory Time-Domain Discovery API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _clean_val(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, (np.floating, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    if isinstance(val, (np.integer, int)):
        return int(val)
    if isinstance(val, (np.bool_, bool)):
        return bool(val)
    if pd.isna(val):
        return None
    return val


def _clean_dict(d: dict[str, Any]) -> dict[str, Any]:
    return {k: _clean_val(v) for k, v in d.items()}


class DataStore:
    """In-memory cached store of Parquet light curves, catalogs, and vetting decisions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.config: dict[str, Any] = {}
        self.lc_df: pd.DataFrame = pd.DataFrame()
        self.var_df: pd.DataFrame = pd.DataFrame()
        self.vet_df: pd.DataFrame = pd.DataFrame()
        self.followup_df: pd.DataFrame = pd.DataFrame()
        self.gaia_cat_df: pd.DataFrame = pd.DataFrame()
        self.module_dfs: dict[str, pd.DataFrame] = {}
        self.decisions: dict[str, dict[str, Any]] = {}
        self._periodogram_cache: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        with self._lock:
            with CONFIG_PATH.open("r", encoding="utf-8") as fh:
                self.config = yaml.safe_load(fh)
            paths = self.config["paths"]

            pq = PROJECT_ROOT / paths["processed_parquet"]
            self.lc_df = pd.read_parquet(pq) if pq.exists() else pd.DataFrame()
            if not self.lc_df.empty:
                self.lc_df["source_id"] = self.lc_df["source_id"].astype(str)

            def _read_csv(rel: str) -> pd.DataFrame:
                p = PROJECT_ROOT / rel
                if not p.exists():
                    return pd.DataFrame()
                df = pd.read_csv(p)
                if "source_id" in df.columns:
                    df["source_id"] = df["source_id"].astype(str)
                return df

            self.var_df = _read_csv(paths["variability_csv"])
            self.vet_df = _read_csv(paths["vetted_csv"])
            if self.vet_df.empty:
                self.vet_df = _read_csv(paths["periodogram_csv"])
            self.followup_df = _read_csv("reports/followup_summary.csv")
            self.gaia_cat_df = _read_csv(f"{paths['catalog_dir']}/gaia_unknown_candidates.csv")

            self.module_dfs = {
                "variable_stars": self.vet_df,
                "exoplanets": _read_csv("data/processed/detections_exoplanets.csv"),
                "supernovae": _read_csv("data/processed/detections_supernovae.csv"),
                "quasars_galaxies": _read_csv("data/processed/detections_quasars_galaxies.csv"),
                "ml_anomalies": _read_csv("data/processed/detections_ml_anomalies.csv"),
            }

            if DECISIONS_PATH.exists():
                try:
                    self.decisions = json.loads(DECISIONS_PATH.read_text(encoding="utf-8"))
                except Exception:
                    self.decisions = {}
            else:
                self.decisions = {}

            self._periodogram_cache.clear()
            logger.info(
                "DataStore loaded: %d light-curve rows, module counts=%s",
                len(self.lc_df),
                {k: len(v) for k, v in self.module_dfs.items()},
            )

    def save_decision(self, source_id: str, status: str | None, classification: str | None, notes: str | None) -> dict[str, Any]:
        with self._lock:
            cur = dict(self.decisions.get(source_id, {}))
            if status is not None:
                cur["status"] = status
            if classification is not None:
                cur["classification"] = classification
            if notes is not None:
                cur["notes"] = notes
            cur["updated_at"] = time.time()
            self.decisions[source_id] = cur
            DECISIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
            DECISIONS_PATH.write_text(json.dumps(self.decisions, indent=2), encoding="utf-8")
            return cur

    def get_merged_row(self, source_id: str) -> dict[str, Any]:
        merged: dict[str, Any] = {"source_id": source_id}
        for df in (self.followup_df, self.vet_df, self.var_df):
            if df.empty or "source_id" not in df.columns:
                continue
            sub = df[df["source_id"] == source_id]
            if not sub.empty:
                for k, v in sub.iloc[0].to_dict().items():
                    if k not in merged or merged[k] is None or (isinstance(merged[k], float) and math.isnan(merged[k])):
                        merged[k] = v
        # Also pull module-specific fields
        for mod_id, mdf in self.module_dfs.items():
            if mod_id == "variable_stars" or mdf.empty:
                continue
            sub = mdf[mdf["source_id"] == source_id]
            if not sub.empty:
                for k, v in sub.iloc[0].to_dict().items():
                    if k not in merged or merged[k] is None or (isinstance(merged[k], float) and math.isnan(merged[k])):
                        merged[k] = v
        return _clean_dict(merged)

    def compute_periodogram_curves(self, source_id: str, star_lc: pd.DataFrame) -> dict[str, Any]:
        if source_id in self._periodogram_cache:
            return self._periodogram_cache[source_id]

        df_r = star_lc[star_lc["filtercode"] == "zr"].sort_values("mjd")
        if len(df_r) < 15:
            return {"ls_periods": [], "ls_power": [], "bls_periods": [], "bls_snr": []}

        mjd = df_r["mjd"].to_numpy(dtype=float)
        mag = df_r["mag"].to_numpy(dtype=float)
        err = df_r["magerr"].to_numpy(dtype=float)

        # Log-spaced + linear hybrid grid for fast, clean interactive Plotly rendering
        ls = LombScargle(mjd, mag, err)
        freqs_ls = np.linspace(1.0 / 100.0, 1.0 / 0.08, 6000)
        power_ls = ls.power(freqs_ls)
        periods_ls = 1.0 / freqs_ls

        # Downsample preserving local peaks (bins of 5 -> 1200 points)
        n_bins = 1200
        step = max(1, len(periods_ls) // n_bins)
        ls_p_out: list[float] = []
        ls_pow_out: list[float] = []
        for i in range(0, len(periods_ls), step):
            chunk_pow = power_ls[i : i + step]
            if len(chunk_pow) == 0:
                continue
            j = i + int(np.argmax(chunk_pow))
            ls_p_out.append(round(float(periods_ls[j]), 5))
            ls_pow_out.append(round(float(power_ls[j]), 5))

        # Fast BLS grid (2500 frequencies -> downsampled to 800 peak-preserving points)
        bls_p_out: list[float] = []
        bls_snr_out: list[float] = []
        try:
            bls = BoxLeastSquares(mjd, -mag, dy=err)
            freqs_bls = np.linspace(1.0 / 30.0, 1.0 / 0.25, 2500)
            res = bls.power(1.0 / freqs_bls, np.array([0.03, 0.08, 0.15]), objective="snr")
            p_b = np.asarray(res.period, dtype=float)
            s_b = np.asarray(res.power, dtype=float)
            b_step = max(1, len(p_b) // 800)
            for i in range(0, len(p_b), b_step):
                c_s = s_b[i : i + b_step]
                if len(c_s) == 0 or not np.any(np.isfinite(c_s)):
                    continue
                j = i + int(np.nanargmax(c_s))
                bls_p_out.append(round(float(p_b[j]), 5))
                bls_snr_out.append(round(float(s_b[j]), 3))
        except Exception as exc:
            logger.debug("BLS curve skipped for %s: %s", source_id, exc)

        # Reverse so periods increase left-to-right
        ls_p_out.reverse()
        ls_pow_out.reverse()
        bls_p_out.reverse()
        bls_snr_out.reverse()

        result = {
            "ls_periods": ls_p_out,
            "ls_power": ls_pow_out,
            "bls_periods": bls_p_out,
            "bls_snr": bls_snr_out,
        }
        self._periodogram_cache[source_id] = result
        return result

    def find_gaia_neighbors(self, source_id: str, ra: float, dec: float, fov_arcsec: float = 20.0) -> list[dict[str, Any]]:
        """Find nearby Gaia DR3 sources within the PS1 cutout FOV for overlay circles."""
        if self.gaia_cat_df.empty:
            return []
        half = fov_arcsec / 2.0
        cos_dec = math.cos(math.radians(dec))
        dra = (self.gaia_cat_df["ra"].to_numpy(dtype=float) - ra) * cos_dec * 3600.0
        ddec = (self.gaia_cat_df["dec"].to_numpy(dtype=float) - dec) * 3600.0
        mask = (np.abs(dra) <= half) & (np.abs(ddec) <= half)
        neighbors: list[dict[str, Any]] = []
        for idx in np.where(mask)[0]:
            row = self.gaia_cat_df.iloc[idx]
            sid = str(row["source_id"])
            if sid == source_id:
                continue
            sep = float(math.hypot(dra[idx], ddec[idx]))
            neighbors.append(
                {
                    "source_id": sid,
                    "dra_arcsec": round(float(dra[idx]), 2),
                    "ddec_arcsec": round(float(ddec[idx]), 2),
                    "sep_arcsec": round(sep, 2),
                    "gmag": _clean_val(row.get("gmag")),
                }
            )
        return neighbors


store = DataStore()


class ScanState:
    def __init__(self) -> None:
        self.running: bool = False
        self.progress: int = 0
        self.stage: str = "Idle"
        self.logs: list[str] = []
        self.last_counts: dict[str, int] = {}
        self.error: str | None = None

    def log(self, msg: str, pct: int | None = None) -> None:
        ts = time.strftime("%H:%M:%S")
        self.logs.append(f"[{ts}] {msg}")
        self.logs = self.logs[-100:]
        self.stage = msg
        if pct is not None:
            self.progress = pct


scan_state = ScanState()


class DecisionRequest(BaseModel):
    status: str | None = None
    classification: str | None = None
    notes: str | None = None


class ScanRequest(BaseModel):
    ra_deg: float = 290.0
    dec_deg: float = 35.0
    radius_deg: float = 0.2
    limit: int | None = 50
    run_ingestion: bool = False
    modules: list[str] = [
        "variable_stars",
        "exoplanets",
        "supernovae",
        "quasars_galaxies",
        "ml_anomalies",
    ]


class ConfigUpdateRequest(BaseModel):
    ra_deg: float | None = None
    dec_deg: float | None = None
    radius_deg: float | None = None
    gmag_min: float | None = None
    gmag_max: float | None = None
    mad_sigma_threshold: float | None = None
    min_zr_obs: int | None = None


def _is_tier_a(row: dict[str, Any], module: str) -> bool:
    sj = row.get("stetson_j") or 0.0
    eta = row.get("von_neumann_eta_zr")
    ls_fap = row.get("ls_fap")
    zg_fap = row.get("ls_zg_fap")
    ls_pow = row.get("ls_power") or 0.0
    chi2 = row.get("reduced_chi2_zr") or 0.0

    if module == "variable_stars":
        dual = (ls_fap is not None and ls_fap <= 1e-10 and zg_fap is not None and zg_fap <= 1e-4 and ls_pow >= 0.15)
        return bool(dual or sj >= 0.8 or (eta is not None and eta <= 1.0 and chi2 >= 2.5))
    if module == "exoplanets":
        return bool((row.get("bls_snr") or 0.0) >= 12.0 and (row.get("transit_depth_mag") or 1.0) <= 0.15)
    if module == "supernovae":
        return bool(row.get("dual_band_confirmed") and (row.get("peak_snr") or 0.0) >= 6.0)
    if module == "quasars_galaxies":
        return bool((row.get("module_score") or 0.0) >= 3.5 or row.get("in_gaia_qso"))
    if module == "ml_anomalies":
        return bool((row.get("anomaly_score") or 0.0) >= 0.05)
    return False


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "stars_in_parquet": int(store.lc_df["source_id"].nunique()) if not store.lc_df.empty else 0,
        "total_observations": int(len(store.lc_df)),
        "modules": {k: len(v) for k, v in store.module_dfs.items()},
    }


@app.get("/api/modules")
def get_modules() -> dict[str, Any]:
    items = []
    for mod in AVAILABLE_MODULES:
        mid = mod["id"]
        df = store.module_dfs.get(mid, pd.DataFrame())
        items.append({**mod, "count": int(len(df))})
    return {"modules": items}


@app.get("/api/candidates")
def list_candidates(
    module: str = Query("variable_stars"),
    tier_a_only: bool = Query(False),
    min_stetson_j: float | None = Query(None),
    min_amp: float | None = Query(None),
    status: str | None = Query(None),
    search: str | None = Query(None),
) -> dict[str, Any]:
    df = store.module_dfs.get(module, pd.DataFrame())
    if df.empty:
        return {"module": module, "total": 0, "reviewed": 0, "items": []}

    # Build quick lookup from var_df for missing fields (like amp_95_05_zr, stetson_j)
    var_lookup: dict[str, dict[str, Any]] = {}
    if not store.var_df.empty:
        var_lookup = {
            str(r["source_id"]): r
            for r in store.var_df[["source_id", "gmag", "stetson_j", "amp_95_05_zr", "reduced_chi2_zr", "von_neumann_eta_zr"]].to_dict(orient="records")
        }

    items: list[dict[str, Any]] = []
    reviewed_total = 0

    for raw in df.to_dict(orient="records"):
        sid = str(raw["source_id"])
        vr = var_lookup.get(sid, {})
        row = _clean_dict({**vr, **{k: v for k, v in raw.items() if _clean_val(v) is not None}})

        dec_info = store.decisions.get(sid, {})
        cur_status = dec_info.get("status", "unreviewed")
        if cur_status != "unreviewed":
            reviewed_total += 1

        tier_a = _is_tier_a(row, module)
        period = row.get("best_period_days") or row.get("ls_period_days") or row.get("bls_period_days")
        sj = row.get("stetson_j")
        amp = row.get("amp_95_05_zr") or row.get("peak_brightening_zr_mag") or row.get("transit_depth_mag")

        if tier_a_only and not tier_a:
            continue
        if min_stetson_j is not None and (sj is None or sj < min_stetson_j):
            continue
        if min_amp is not None and (amp is None or amp < min_amp):
            continue
        if status and status != "all" and cur_status != status:
            continue
        if search and search.strip().lower() not in sid.lower():
            continue

        items.append(
            {
                "source_id": sid,
                "gmag": row.get("gmag"),
                "period_days": period,
                "stetson_j": sj,
                "amp": amp,
                "ls_fap": row.get("ls_fap"),
                "ls_zg_fap": row.get("ls_zg_fap"),
                "bls_snr": row.get("bls_snr"),
                "module_score": row.get("module_score") or row.get("variability_score"),
                "subtype": row.get("subtype") or row.get("suggested_method"),
                "tier_a": tier_a,
                "status": cur_status,
                "classification": dec_info.get("classification") or ("QSO" if row.get("in_gaia_qso") else "ROT"),
            }
        )

    return {
        "module": module,
        "total": len(df),
        "filtered": len(items),
        "reviewed": reviewed_total,
        "items": items,
    }


@app.get("/api/targets/{source_id}")
def get_target_detail(source_id: str) -> dict[str, Any]:
    if store.lc_df.empty:
        raise HTTPException(status_code=404, detail="Processed light curve dataset not loaded.")

    star_lc = store.lc_df[store.lc_df["source_id"] == source_id]
    if star_lc.empty:
        raise HTTPException(status_code=404, detail=f"Target {source_id} not found in light curve dataset.")

    meta = store.get_merged_row(source_id)
    ra = float(star_lc["ra"].iloc[0])
    dec = float(star_lc["dec"].iloc[0])
    coord_sex, coord_dec = format_coordinates(ra, dec)

    df_r = star_lc[star_lc["filtercode"] == "zr"].sort_values("mjd")
    df_g = star_lc[star_lc["filtercode"] == "zg"].sort_values("mjd")

    plx = meta.get("Plx")
    dist_ly = round((1000.0 / plx) * 3.26156, 1) if (plx is not None and plx > 0) else None

    dec_info = store.decisions.get(source_id, {})
    periodograms = store.compute_periodogram_curves(source_id, star_lc)
    neighbors = store.find_gaia_neighbors(source_id, ra, dec, fov_arcsec=20.0)

    best_p = meta.get("best_period_days") or meta.get("ls_period_days") or 1.0
    zr_max = float(np.percentile(df_r["mag"], 2)) if len(df_r) >= 5 else None
    zr_min = float(np.percentile(df_r["mag"], 98)) if len(df_r) >= 5 else None

    remarks = (
        f"Gaia DR3 {source_id} ({coord_sex}): ZTF r={zr_max:.2f}-{zr_min:.2f} (n_r={len(df_r)}, n_g={len(df_g)}), "
        f"P={best_p:.6f} d, Stetson J={meta.get('stetson_j') or 0:.2f}, "
        f"RUWE={meta.get('RUWE') or 'N/A'}, W1-W2={meta.get('W1_W2') if meta.get('W1_W2') is not None else 'N/A'}."
        if zr_max is not None and zr_min is not None
        else f"Gaia DR3 {source_id} ({coord_sex})"
    )

    latex_row = (
        f"Gaia DR3 {source_id} & {ra:.5f} & {dec:+.5f} & "
        f"{meta.get('gmag') or 0:.2f} & {best_p:.5f} & "
        f"{meta.get('stetson_j') or 0:.2f} & {dec_info.get('classification', 'ROT')} \\\\"
    )

    return {
        "source_id": source_id,
        "ra": ra,
        "dec": dec,
        "coord_sexagesimal": coord_sex,
        "coord_decimal": coord_dec,
        "status": dec_info.get("status", "unreviewed"),
        "classification": dec_info.get("classification", "QSO" if meta.get("in_gaia_qso") else "ROT"),
        "notes": dec_info.get("notes", ""),
        "telemetry": {
            "gmag": meta.get("Gmag") or meta.get("gmag"),
            "bp_rp": meta.get("BP-RP"),
            "plx": plx,
            "e_plx": meta.get("e_Plx"),
            "dist_ly": dist_ly,
            "pmra": meta.get("pmRA"),
            "pmde": meta.get("pmDE"),
            "ruwe": meta.get("RUWE"),
            "teff": meta.get("Teff"),
            "w1_w2": meta.get("W1_W2"),
            "stetson_j": meta.get("stetson_j"),
            "reduced_chi2": meta.get("reduced_chi2_zr"),
            "eta": meta.get("von_neumann_eta_zr"),
            "skewness": meta.get("skewness_zr"),
            "amp_zr": meta.get("amp_95_05_zr"),
            "ls_period": meta.get("ls_period_days"),
            "ls_power": meta.get("ls_power"),
            "ls_fap": meta.get("ls_fap"),
            "ls_zg_fap": meta.get("ls_zg_fap"),
            "bls_period": meta.get("bls_period_days"),
            "bls_snr": meta.get("bls_snr"),
            "best_period": best_p,
            "in_gaia_qso": meta.get("in_gaia_qso"),
            "atlas_class": meta.get("atlas_class"),
            "simbad_id": meta.get("simbad_id"),
            "subtype": meta.get("subtype"),
            "tier_a": _is_tier_a(meta, "variable_stars"),
        },
        "light_curve": {
            "zr": {
                "mjd": [round(float(x), 5) for x in df_r["mjd"]],
                "mag": [round(float(x), 4) for x in df_r["mag"]],
                "magerr": [round(float(x), 4) for x in df_r["magerr"]],
            },
            "zg": {
                "mjd": [round(float(x), 5) for x in df_g["mjd"]],
                "mag": [round(float(x), 4) for x in df_g["mag"]],
                "magerr": [round(float(x), 4) for x in df_g["magerr"]],
            },
        },
        "periodogram": periodograms,
        "neighbors": neighbors,
        "vsx_remarks": remarks,
        "latex_row": latex_row,
    }


@app.get("/api/cutout/{source_id}")
def get_cutout_image(source_id: str) -> Response:
    """Serve a clean 20\"x20\" Pan-STARRS1 DR1 JPEG cutout (cached locally)."""
    RAW_CUTOUTS_DIR.mkdir(parents=True, exist_ok=True)
    cached = RAW_CUTOUTS_DIR / f"{source_id}.jpg"
    if cached.exists() and cached.stat().st_size > 1000:
        return FileResponse(cached, media_type="image/jpeg")

    star_lc = store.lc_df[store.lc_df["source_id"] == source_id] if not store.lc_df.empty else pd.DataFrame()
    if star_lc.empty:
        raise HTTPException(status_code=404, detail="Target coordinates not found")

    ra = float(star_lc["ra"].iloc[0])
    dec = float(star_lc["dec"].iloc[0])

    try:
        resp = requests.get(
            HIPS2FITS_URL,
            params={
                "hips": "CDS/P/PanSTARRS/DR1/color-z-zg-g",
                "width": "280",
                "height": "280",
                "fov": f"{20.0 / 3600.0:.7f}",
                "projection": "TAN",
                "coordsys": "icrs",
                "ra": f"{ra:.7f}",
                "dec": f"{dec:.7f}",
                "format": "jpg",
            },
            timeout=20,
        )
        resp.raise_for_status()
        cached.write_bytes(resp.content)
        return Response(content=resp.content, media_type="image/jpeg")
    except Exception as exc:
        logger.warning("PS1 HiPS2FITS fetch failed for %s: %s", source_id, exc)
        raise HTTPException(status_code=503, detail="Cutout image temporarily unavailable")


@app.post("/api/targets/{source_id}/decision")
def set_decision(source_id: str, payload: DecisionRequest) -> dict[str, Any]:
    updated = store.save_decision(source_id, payload.status, payload.classification, payload.notes)
    return {"source_id": source_id, **updated}


@app.post("/api/targets/{source_id}/export/vsx-png")
def export_vsx_png(source_id: str) -> dict[str, Any]:
    dec_info = store.decisions.get(source_id, {})
    cls = dec_info.get("classification")
    overrides = {source_id: cls} if cls else {}
    subs = export_vsx_package(
        source_ids=[source_id],
        config=store.config,
        output_dir=PROJECT_ROOT / "reports/vsx_submissions",
        type_overrides=overrides,
    )
    sub = subs[0]
    return {
        "source_id": source_id,
        "plot_path": str(sub.plot_path.resolve()),
        "form_path": str(sub.form_path.resolve()),
        "remarks": sub.remarks,
    }


@app.get("/api/config")
def get_config() -> dict[str, Any]:
    return store.config


@app.post("/api/config")
def update_config(payload: ConfigUpdateRequest) -> dict[str, Any]:
    cfg = dict(store.config)
    if payload.ra_deg is not None:
        cfg["cone_search"]["ra_deg"] = payload.ra_deg
    if payload.dec_deg is not None:
        cfg["cone_search"]["dec_deg"] = payload.dec_deg
    if payload.radius_deg is not None:
        cfg["cone_search"]["radius_deg"] = payload.radius_deg
    if payload.gmag_min is not None:
        cfg["catalog"]["gmag_min"] = payload.gmag_min
    if payload.gmag_max is not None:
        cfg["catalog"]["gmag_max"] = payload.gmag_max
    if payload.mad_sigma_threshold is not None:
        cfg["preprocessing"]["mad_sigma_threshold"] = payload.mad_sigma_threshold
    if payload.min_zr_obs is not None:
        cfg["preprocessing"]["min_zr_obs"] = payload.min_zr_obs

    with CONFIG_PATH.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg, fh, sort_keys=False)
    store.reload()
    return {"status": "updated", "config": store.config}


def _scan_worker(req: ScanRequest) -> None:
    try:
        scan_state.running = True
        scan_state.error = None
        scan_state.progress = 2
        scan_state.logs = []
        scan_state.log(f"Starting scan with modules: {', '.join(req.modules)}", 5)

        cfg = dict(store.config)
        cfg["cone_search"]["ra_deg"] = req.ra_deg
        cfg["cone_search"]["dec_deg"] = req.dec_deg
        cfg["cone_search"]["radius_deg"] = req.radius_deg

        if req.run_ingestion:
            scan_state.log(f"Querying Gaia DR3 + VSX at RA={req.ra_deg}, Dec={req.dec_deg}, r={req.radius_deg} deg...", 10)
            candidates_df, cat_stats = build_candidate_catalog(cfg)
            scan_state.log(f"Found {cat_stats.unknown_candidates} unknown candidates.", 20)
            work_df = candidates_df.head(req.limit).copy() if req.limit else candidates_df
            fetcher = ZTFFetcher(cfg)
            fetch_stats = fetcher.fetch_all(work_df)
            scan_state.log(
                f"ZTF fetch done (new={fetch_stats.downloaded}, cached={fetch_stats.cached}, failed={fetch_stats.failed}).",
                45,
            )
            prep_stats = preprocess_light_curves(work_df, cfg)
            scan_state.log(f"Preprocessed {prep_stats.stars_retained} stars ({prep_stats.total_obs_final} obs).", 55)

        counts = run_selected_modules(
            req.modules,
            cfg,
            progress_cb=lambda msg, pct: scan_state.log(msg, 55 + int(pct * 0.43) if req.run_ingestion else pct),
        )
        scan_state.last_counts = counts
        store.reload()
        scan_state.log(f"Scan complete! Detections: {counts}", 100)
    except Exception as exc:
        logger.exception("Background scan failed")
        scan_state.error = str(exc)
        scan_state.log(f"ERROR: {exc}")
    finally:
        scan_state.running = False


@app.post("/api/scan/start")
def start_scan(req: ScanRequest) -> dict[str, Any]:
    if scan_state.running:
        raise HTTPException(status_code=409, detail="A scan is already running.")
    if not req.modules:
        raise HTTPException(status_code=400, detail="Select at least one detection module.")
    t = threading.Thread(target=_scan_worker, args=(req,), daemon=True)
    t.start()
    return {"status": "started", "modules": req.modules}


@app.get("/api/scan/status")
def get_scan_status() -> dict[str, Any]:
    return {
        "running": scan_state.running,
        "progress": scan_state.progress,
        "stage": scan_state.stage,
        "logs": scan_state.logs,
        "last_counts": scan_state.last_counts,
        "error": scan_state.error,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8765)
