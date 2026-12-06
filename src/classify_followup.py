#!/usr/bin/env python3
"""Astrophysical follow-up for top variable star candidates:
1. Gaia DR3 astrometry & stellar parameters (Plx, e_Plx, pmRA, pmDE, BP-RP, RUWE, Teff).
2. SIMBAD cross-match within 5 arcsec.
3. QSO/AGN, Infrared & Variable Catalog Cross-Match (5 arcsec via VizieR):
   - Gaia DR3 QSO Candidates (I/356/qsocand)
   - Milliquas (VII/294/catalog, fallback VII/290/catalog)
   - AllWISE (II/328/allwise): W1mag, W2mag, W3mag, W1-W2
   - ATLAS Variable Stars (J/AJ/156/241)
4. 20"x20" Pan-STARRS1 color cutouts with a 2" target aperture circle.
5. Self-contained HTML visual inspection dashboard (reports/top3_inspection.html).
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import logging
import shutil
import sys
from pathlib import Path
from typing import Any

import astropy.units as u
import matplotlib
import numpy as np
import pandas as pd
import requests
import yaml
from astropy.coordinates import SkyCoord
from astroquery.simbad import Simbad
from PIL import Image

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.catalog import DEFAULT_VIZIER_SERVERS, _query_vizier_with_fallback  # noqa: E402

logger = logging.getLogger(__name__)

DEFAULT_TARGETS = [
    "2049602618940304256",
    "2049602206623356928",
    "2049602825098742784",
]

SIMBAD_SERVERS = [
    "simbad.harvard.edu",
    "simbad.cds.unistra.fr",
]

PS1_FILENAMES_URL = "https://ps1images.stsci.edu/cgi-bin/ps1filenames.py"
PS1_FITSCUT_URL = "https://ps1images.stsci.edu/cgi-bin/fitscut.cgi"
HIPS2FITS_URL = "https://alasky.u-strasbg.fr/hips-image-services/hips2fits"
PS1_PIXEL_SCALE_ARCSEC = 0.25


def load_target_records(source_ids: list[str], config: dict[str, Any]) -> pd.DataFrame:
    """Load target coordinates and pipeline variability/periodogram metrics from local CSVs."""
    vetted_path = Path(config["paths"]["vetted_csv"])
    meta_path = Path(config["paths"]["metadata_csv"])
    cand_path = Path(config["paths"]["catalog_dir"]) / "gaia_unknown_candidates.csv"

    vet_df = pd.read_csv(vetted_path) if vetted_path.exists() else pd.DataFrame()
    if not vet_df.empty and "source_id" in vet_df.columns:
        vet_df["source_id"] = vet_df["source_id"].astype(str)

    fallback_dfs = []
    for p in (meta_path, cand_path):
        if p.exists():
            d = pd.read_csv(p)
            if "source_id" in d.columns:
                d["source_id"] = d["source_id"].astype(str)
                fallback_dfs.append(d)

    rows: list[dict[str, Any]] = []
    for sid in source_ids:
        rec: dict[str, Any] = {"source_id": sid}
        found = False

        if not vet_df.empty:
            sub = vet_df[vet_df["source_id"] == sid]
            if not sub.empty:
                r = sub.iloc[0]
                found = True
                for col in (
                    "ra", "dec", "gmag", "variability_score",
                    "reduced_chi2_zr", "von_neumann_eta_zr", "stetson_j", "amp_95_05_zr",
                    "ls_period_days", "ls_power", "ls_fap", "ls_zg_fap",
                    "bls_period_days", "bls_snr", "best_period_days", "suggested_method",
                    "in_gaia_vari", "in_chen_ztf", "in_asassn", "plot_path",
                ):
                    if col in r.index:
                        rec[col] = r[col]

        if not found:
            for d in fallback_dfs:
                sub = d[d["source_id"] == sid]
                if not sub.empty:
                    r = sub.iloc[0]
                    found = True
                    rec["ra"] = float(r["ra"])
                    rec["dec"] = float(r["dec"])
                    rec["gmag"] = float(r.get("gmag", np.nan))
                    break

        if not found:
            raise ValueError(f"Could not find source_id {sid} in local pipeline CSVs.")
        rows.append(rec)

    return pd.DataFrame(rows)


def _vizier_cone_first_row(
    ra: float,
    dec: float,
    catalog_id: str,
    radius_arcsec: float,
    config: dict[str, Any],
    columns: list[str] | None = None,
) -> pd.Series | None:
    """Query a single VizieR catalog within radius_arcsec and return the closest row, or None."""
    cat_cfg = config["catalog"]
    timeout = int(cat_cfg.get("vizier_timeout_sec", 120))
    servers = list(cat_cfg.get("vizier_servers", DEFAULT_VIZIER_SERVERS))
    center = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")

    tables = _query_vizier_with_fallback(
        center=center,
        radius=radius_arcsec * u.arcsec,
        catalog_id=catalog_id,
        columns=columns or ["*"],
        timeout=timeout,
        servers=servers,
    )
    if not tables or len(tables) == 0:
        return None
    df = tables[0].to_pandas()
    if df.empty:
        return None
    return df.iloc[0]


def query_gaia_params(
    source_id: str,
    ra: float,
    dec: float,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Query VizieR Gaia DR3 (I/355/gaiadr3) for astrometric and stellar parameters."""
    cat_cfg = config["catalog"]
    vizier_id = str(cat_cfg.get("gaia_vizier_id", "I/355/gaiadr3"))
    timeout = int(cat_cfg.get("vizier_timeout_sec", 120))
    servers = list(cat_cfg.get("vizier_servers", DEFAULT_VIZIER_SERVERS))

    center = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")
    cols = [
        "Source", "RA_ICRS", "DE_ICRS", "Gmag", "BP-RP",
        "Plx", "e_Plx", "pmRA", "pmDE", "RUWE", "Teff", "logg",
    ]
    tables = _query_vizier_with_fallback(
        center=center,
        radius=3.0 * u.arcsec,
        catalog_id=vizier_id,
        columns=cols,
        timeout=timeout,
        servers=servers,
    )

    out: dict[str, Any] = {
        "Gmag": np.nan, "BP-RP": np.nan, "Plx": np.nan, "e_Plx": np.nan,
        "pmRA": np.nan, "pmDE": np.nan, "RUWE": np.nan, "Teff": np.nan, "logg": np.nan,
    }
    if not tables or len(tables) == 0:
        return out

    df = tables[0].to_pandas()
    if df.empty:
        return out

    df["Source_str"] = df["Source"].astype(str).str.strip()
    exact = df[df["Source_str"] == str(source_id)]
    row = exact.iloc[0] if not exact.empty else df.iloc[0]

    for key in out:
        if key in row.index:
            val = pd.to_numeric(row[key], errors="coerce")
            out[key] = float(val) if pd.notna(val) else np.nan
    return out


def query_simbad_5arcsec(ra: float, dec: float) -> dict[str, Any]:
    """Query SIMBAD within 5 arcsec of target coordinates with mirror fallback."""
    coord = SkyCoord(ra=ra * u.deg, dec=dec * u.deg, frame="icrs")
    last_exc: Exception | None = None

    for server in SIMBAD_SERVERS:
        try:
            simbad = Simbad()
            simbad.server = server
            simbad.TIMEOUT = 30
            simbad.add_votable_fields("otype")
            res = simbad.query_region(coord, radius=5.0 * u.arcsec)

            if res is None or len(res) == 0:
                return {"simbad_match": False, "simbad_id": "None", "simbad_otype": "None"}

            df = res.to_pandas()
            col_map = {c.lower(): c for c in df.columns}
            id_col = col_map.get("main_id")
            otype_col = col_map.get("otype")

            main_id = str(df.iloc[0][id_col]).strip() if id_col else "Unknown"
            otype = str(df.iloc[0][otype_col]).strip() if otype_col else "Unknown"
            return {"simbad_match": True, "simbad_id": main_id, "simbad_otype": otype}
        except Exception as exc:
            last_exc = exc
            logger.warning("SIMBAD mirror %s failed (%s); trying next...", server, exc)

    return {"simbad_match": False, "simbad_id": "UNAVAILABLE", "simbad_otype": str(last_exc)}


def query_qso_wise_atlas(
    ra: float,
    dec: float,
    config: dict[str, Any],
    radius_arcsec: float = 5.0,
) -> dict[str, Any]:
    """Cross-match target (5\") against Gaia QSO, Milliquas, AllWISE, and ATLAS Variable Stars."""
    out: dict[str, Any] = {
        "in_gaia_qso": False,
        "gaia_qso_info": "None",
        "in_milliquas": False,
        "milliquas_info": "None",
        "W1mag": np.nan,
        "W2mag": np.nan,
        "W3mag": np.nan,
        "W1_W2": np.nan,
        "in_atlas_var": False,
        "atlas_class": "None",
    }

    # 1. Gaia DR3 QSO Candidates (I/356/qsocand)
    try:
        row = _vizier_cone_first_row(ra, dec, "I/356/qsocand", radius_arcsec, config)
        if row is not None:
            out["in_gaia_qso"] = True
            z_val = row.get("z", row.get("zQSOC", np.nan))
            p_val = row.get("PQSO", np.nan)
            parts = []
            if pd.notna(p_val):
                parts.append(f"PQSO={float(p_val):.3f}")
            if pd.notna(z_val):
                parts.append(f"z={float(z_val):.3f}")
            out["gaia_qso_info"] = ", ".join(parts) if parts else "Matched"
    except Exception as exc:
        logger.warning("Gaia QSO query failed: %s", exc)
        out["gaia_qso_info"] = "ERROR"

    # 2. Milliquas (VII/294/catalog with fallback to VII/290/catalog)
    mq_done = False
    for mq_cat in ("VII/294/catalog", "VII/290/catalog"):
        try:
            row = _vizier_cone_first_row(ra, dec, mq_cat, radius_arcsec, config)
            mq_done = True
            if row is not None:
                out["in_milliquas"] = True
                name = str(row.get("Name", "")).strip()
                mtype = str(row.get("Type", "")).strip()
                z_val = row.get("z", np.nan)
                z_str = f"z={float(z_val):.3f}" if pd.notna(z_val) else ""
                out["milliquas_info"] = " ".join(p for p in (name, f"[{mtype}]" if mtype else "", z_str) if p) or "Matched"
            break
        except Exception as exc:
            logger.warning("Milliquas (%s) query failed: %s", mq_cat, exc)
    if not mq_done:
        out["milliquas_info"] = "ERROR"

    # 3. AllWISE (II/328/allwise)
    try:
        row = _vizier_cone_first_row(
            ra, dec, "II/328/allwise", radius_arcsec, config,
            columns=["AllWISE", "RAJ2000", "DEJ2000", "W1mag", "W2mag", "W3mag"],
        )
        if row is not None:
            for col in ("W1mag", "W2mag", "W3mag"):
                if col in row.index:
                    v = pd.to_numeric(row[col], errors="coerce")
                    out[col] = float(v) if pd.notna(v) else np.nan
            if np.isfinite(out["W1mag"]) and np.isfinite(out["W2mag"]):
                out["W1_W2"] = float(out["W1mag"] - out["W2mag"])
    except Exception as exc:
        logger.warning("AllWISE query failed: %s", exc)

    # 4. ATLAS Variable Stars (J/AJ/156/241)
    try:
        row = _vizier_cone_first_row(ra, dec, "J/AJ/156/241", radius_arcsec, config)
        if row is not None:
            out["in_atlas_var"] = True
            cls = row.get("Class", row.get("Type", row.get("VarType", "Matched")))
            out["atlas_class"] = str(cls).strip() if pd.notna(cls) else "Matched"
    except Exception as exc:
        logger.warning("ATLAS Variable Stars query failed: %s", exc)
        out["atlas_class"] = "ERROR"

    return out


def _download_ps1_image_bytes(
    session: requests.Session,
    ra: float,
    dec: float,
    fov_arcsec: float,
) -> tuple[bytes, str]:
    """Fetch Pan-STARRS1 color cutout bytes via STScI PS1 API with HiPS2FITS PS1 fallback."""
    try:
        params = {"ra": f"{ra:.7f}", "dec": f"{dec:.7f}", "filters": "gri", "type": "stack"}
        resp = session.get(PS1_FILENAMES_URL, params=params, timeout=8)
        resp.raise_for_status()

        lines = [ln.strip() for ln in resp.text.splitlines() if ln.strip()]
        if len(lines) >= 2:
            headers = lines[0].split()
            fn_by_filter: dict[str, str] = {}
            for ln in lines[1:]:
                parts = ln.split()
                if len(parts) >= len(headers):
                    row_dict = dict(zip(headers, parts))
                    flt = row_dict.get("filter", "")
                    fn = row_dict.get("filename", "")
                    if flt and fn and flt not in fn_by_filter:
                        fn_by_filter[flt] = fn
            if all(f in fn_by_filter for f in ("i", "r", "g")):
                size_px = int(round(fov_arcsec / PS1_PIXEL_SCALE_ARCSEC))
                cut_params = {
                    "red": fn_by_filter["i"],
                    "green": fn_by_filter["r"],
                    "blue": fn_by_filter["g"],
                    "x": f"{ra:.7f}",
                    "y": f"{dec:.7f}",
                    "size": str(size_px),
                    "wcs": "1",
                    "asinh": "True",
                    "autoscale": "99.5",
                    "format": "jpg",
                }
                img_resp = session.get(PS1_FITSCUT_URL, params=cut_params, timeout=15)
                img_resp.raise_for_status()
                return img_resp.content, "PS1 (i/r/g)"
    except Exception as exc:
        logger.warning("STScI PS1 API unavailable (%s); falling back to CDS HiPS2FITS Pan-STARRS1...", exc)

    hips_params = {
        "hips": "CDS/P/PanSTARRS/DR1/color-z-zg-g",
        "width": "240",
        "height": "240",
        "fov": f"{fov_arcsec / 3600.0:.7f}",
        "projection": "TAN",
        "coordsys": "icrs",
        "ra": f"{ra:.7f}",
        "dec": f"{dec:.7f}",
        "format": "jpg",
    }
    hips_resp = session.get(HIPS2FITS_URL, params=hips_params, timeout=30)
    hips_resp.raise_for_status()
    return hips_resp.content, "PS1 DR1 (z/g)"


def fetch_ps1_color_cutout(
    source_id: str,
    ra: float,
    dec: float,
    out_path: Path,
    meta: dict[str, Any],
    fov_arcsec: float = 20.0,
    circle_radius_arcsec: float = 2.0,
    refresh: bool = False,
) -> Path | None:
    """Fetch a 20\"x20\" Pan-STARRS1 color cutout and overlay a 2\" circle."""
    if out_path.exists() and not refresh:
        logger.info("Reusing existing PS1 cutout: %s", out_path)
        return out_path

    session = requests.Session()
    session.headers.update({"User-Agent": "ztf-variable-star-followup/1.0"})

    img_bytes, survey_label = _download_ps1_image_bytes(session, ra, dec, fov_arcsec)
    img = Image.open(io.BytesIO(img_bytes))
    arr = np.asarray(img)

    half = fov_arcsec / 2.0
    fig, ax = plt.subplots(figsize=(5.5, 5.8), dpi=150)
    ax.imshow(arr, extent=[-half, half, -half, half], origin="upper")

    ap = Circle(
        (0.0, 0.0),
        radius=circle_radius_arcsec,
        edgecolor="#00ff88",
        facecolor="none",
        linewidth=1.6,
        linestyle="-",
        label=f'{circle_radius_arcsec:.0f}" radius aperture',
    )
    ax.add_patch(ap)
    ax.plot(0.0, 0.0, marker="+", color="#00ff88", ms=7, mew=1.2)

    ax.set_xlabel("ΔRA (arcsec, East left)")
    ax.set_ylabel("ΔDec (arcsec, North up)")
    ax.set_xlim(-half, half)
    ax.set_ylim(-half, half)
    ax.legend(loc="upper right", fontsize=8, framealpha=0.75)

    plx = meta.get("Plx", np.nan)
    ruwe = meta.get("RUWE", np.nan)
    teff = meta.get("Teff", np.nan)
    bprp = meta.get("BP-RP", np.nan)
    gmag = meta.get("Gmag", np.nan)

    plx_str = f"{plx:.2f} mas" if np.isfinite(plx) else "N/A"
    ruwe_str = f"{ruwe:.2f}" if np.isfinite(ruwe) else "N/A"
    teff_str = f"{teff:.0f} K" if np.isfinite(teff) else "N/A"
    bprp_str = f"{bprp:.2f}" if np.isfinite(bprp) else "N/A"

    ax.set_title(
        f"{survey_label} {fov_arcsec:.0f}\"×{fov_arcsec:.0f}\" — Gaia DR3 {source_id}\n"
        f"G={gmag:.2f} | BP-RP={bprp_str} | Plx={plx_str} | RUWE={ruwe_str} | Teff={teff_str}",
        fontsize=8.8,
        fontweight="bold",
        pad=8,
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


def ensure_report_lightcurve_plot(source_id: str, config: dict[str, Any], figures_dir: Path) -> Path | None:
    """Copy the 2x2 diagnostic light curve PNG into reports/figures/{source_id}.png."""
    dest = figures_dir / f"{source_id}.png"
    src_vet = Path(config["paths"]["vetting_plots_dir"]) / f"{source_id}.png"
    if src_vet.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_vet, dest)
        return dest
    if dest.exists():
        return dest
    return None


def classify_hint(row: dict[str, Any]) -> str:
    """Astrophysical classification hint combining Gaia astrometry, RUWE, and WISE W1-W2."""
    w1_w2 = row.get("W1_W2", np.nan)
    plx = row.get("Plx", np.nan)
    e_plx = row.get("e_Plx", np.nan)
    pm = row.get("pm_tot", np.nan)
    ruwe = row.get("RUWE", np.nan)

    if row.get("in_gaia_qso") or row.get("in_milliquas"):
        return "Cataloged QSO / AGN"
    if np.isfinite(w1_w2) and w1_w2 > 0.8:
        return "Strong AGN / QSO candidate (W1-W2 > 0.8)"

    plx_snr = plx / e_plx if (np.isfinite(plx) and np.isfinite(e_plx) and e_plx > 0) else np.nan
    galactic = (np.isfinite(plx_snr) and plx_snr >= 3.0) or (np.isfinite(pm) and pm >= 1.5)

    if not galactic:
        return "Extragalactic/QSO candidate (zero Plx & PM)"
    if np.isfinite(ruwe) and ruwe > 1.4:
        return "Galactic star (elevated RUWE: likely active binary)"
    return "Galactic star (single-star astrometry)"


def _img_to_data_uri(path: Path | None) -> str:
    if path is None or not path.exists():
        return ""
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _fmt(val: Any, fmt: str = ".3f", fallback: str = "N/A") -> str:
    try:
        f = float(val)
        if np.isfinite(f):
            return format(f, fmt)
    except (TypeError, ValueError):
        pass
    return fallback


def generate_html_dashboard(summary_df: pd.DataFrame, html_path: Path) -> Path:
    """Generate a self-contained HTML visual inspection dashboard for the follow-up candidates."""
    cards_html: list[str] = []

    for row in summary_df.to_dict(orient="records"):
        sid = html.escape(str(row["source_id"]))
        hint = html.escape(str(row.get("astrophysical_hint", "")))

        lc_path = Path(row["lc_plot_path"]) if row.get("lc_plot_path") else None
        cut_path = Path(row["cutout_path"]) if row.get("cutout_path") else None
        lc_uri = _img_to_data_uri(lc_path)
        cut_uri = _img_to_data_uri(cut_path)

        w1_w2 = row.get("W1_W2", np.nan)
        if np.isfinite(w1_w2):
            if w1_w2 > 0.8:
                wise_badge = f'<span class="badge badge-agn">W1-W2 = {w1_w2:.2f} (AGN/QSO)</span>'
            elif w1_w2 < 0.2:
                wise_badge = f'<span class="badge badge-star">W1-W2 = {w1_w2:.2f} (Stellar)</span>'
            else:
                wise_badge = f'<span class="badge badge-mid">W1-W2 = {w1_w2:.2f}</span>'
        else:
            wise_badge = '<span class="badge badge-na">WISE: No match</span>'

        def _flag_badge(label: str, matched: bool, detail: str = "") -> str:
            if matched:
                extra = f": {html.escape(detail)}" if detail and detail not in ("None", "Matched") else ""
                return f'<span class="badge badge-warn">{html.escape(label)} MATCH{extra}</span>'
            return f'<span class="badge badge-ok">{html.escape(label)}: Clear</span>'

        flags_html = " ".join([
            _flag_badge("VSX", False),
            _flag_badge("Gaia Vari", bool(row.get("in_gaia_vari", False))),
            _flag_badge("Chen ZTF", bool(row.get("in_chen_ztf", False))),
            _flag_badge("ASAS-SN", bool(row.get("in_asassn", False))),
            _flag_badge("ATLAS Var", bool(row.get("in_atlas_var", False)), str(row.get("atlas_class", ""))),
            _flag_badge("Gaia QSO", bool(row.get("in_gaia_qso", False)), str(row.get("gaia_qso_info", ""))),
            _flag_badge("Milliquas", bool(row.get("in_milliquas", False)), str(row.get("milliquas_info", ""))),
            _flag_badge("SIMBAD", bool(row.get("simbad_match", False)), f"{row.get('simbad_id', '')} ({row.get('simbad_otype', '')})"),
        ])

        period_val = row.get("best_period_days", row.get("ls_period_days", np.nan))
        metrics_rows = f"""
        <tr><th>Coordinates (ICRS)</th><td>RA = {_fmt(row.get('ra'), '.5f')}°, Dec = {_fmt(row.get('dec'), '+.5f')}°</td>
            <th>Gaia Gmag / BP-RP</th><td>{_fmt(row.get('Gmag'), '.2f')} / {_fmt(row.get('BP-RP'), '.2f')}</td></tr>
        <tr><th>Best Period / LS FAP</th><td>{_fmt(period_val, '.5f')} d &nbsp; (FAP = {_fmt(row.get('ls_fap'), '.2e')})</td>
            <th>Stetson J / &chi;&sup2;<sub>&nu;</sub></th><td>{_fmt(row.get('stetson_j'), '.2f')} / {_fmt(row.get('reduced_chi2_zr'), '.2f')}</td></tr>
        <tr><th>Parallax (Plx &plusmn; e_Plx)</th><td>{_fmt(row.get('Plx'), '.3f')} &plusmn; {_fmt(row.get('e_Plx'), '.3f')} mas</td>
            <th>Proper Motion (pmRA, pmDE)</th><td>{_fmt(row.get('pmRA'), '+.2f')}, {_fmt(row.get('pmDE'), '+.2f')} mas/yr</td></tr>
        <tr><th>RUWE / Teff</th><td>{_fmt(row.get('RUWE'), '.2f')} / {_fmt(row.get('Teff'), '.0f')} K</td>
            <th>AllWISE W1 / W2 / W3</th><td>{_fmt(row.get('W1mag'), '.2f')} / {_fmt(row.get('W2mag'), '.2f')} / {_fmt(row.get('W3mag'), '.2f')}</td></tr>
        """

        lc_img_tag = f'<img src="{lc_uri}" alt="Light Curve {sid}" />' if lc_uri else '<div class="missing">Light curve PNG not found</div>'
        cut_img_tag = f'<img src="{cut_uri}" alt="PS1 Cutout {sid}" />' if cut_uri else '<div class="missing">PS1 cutout PNG not found</div>'

        cards_html.append(f"""
        <section class="card">
          <div class="card-header">
            <div>
              <h2>Gaia DR3 {sid}</h2>
              <p class="subtitle">{hint}</p>
            </div>
            <div>{wise_badge}</div>
          </div>
          <div class="flags">{flags_html}</div>
          <table class="metrics">{metrics_rows}</table>
          <div class="plots">
            <div class="plot-lc">{lc_img_tag}</div>
            <div class="plot-cutout">{cut_img_tag}</div>
          </div>
        </section>
        """)

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>ZTF Top Candidates — Visual Inspection Dashboard</title>
<style>
  :root {{
    --bg: #0f1419; --card: #161d26; --border: #273240; --text: #e6edf3; --muted: #8b949e;
  }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg); color: var(--text); margin: 0; padding: 24px;
  }}
  header {{ max-width: 1500px; margin: 0 auto 24px; border-bottom: 1px solid var(--border); padding-bottom: 14px; }}
  header h1 {{ margin: 0 0 6px; font-size: 1.6rem; }}
  header p {{ margin: 0; color: var(--muted); font-size: 0.95rem; }}
  main {{ max-width: 1500px; margin: 0 auto; display: flex; flex-direction: column; gap: 28px; }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 20px; }}
  .card-header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }}
  .card-header h2 {{ margin: 0; font-size: 1.3rem; color: #58a6ff; }}
  .subtitle {{ margin: 4px 0 0; color: #d2a8ff; font-size: 0.95rem; font-weight: 500; }}
  .flags {{ margin: 12px 0 14px; display: flex; flex-wrap: wrap; gap: 6px; }}
  .badge {{ display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
  .badge-ok {{ background: #143625; color: #56d364; border: 1px solid #238636; }}
  .badge-warn {{ background: #3b2314; color: #ffa657; border: 1px solid #d29922; }}
  .badge-agn {{ background: #3d1438; color: #ff7b72; border: 1px solid #f85149; }}
  .badge-star {{ background: #122d42; color: #79c0ff; border: 1px solid #388bfd; }}
  .badge-mid {{ background: #2d2a16; color: #e3b341; border: 1px solid #9e6a03; }}
  .badge-na {{ background: #21262d; color: var(--muted); border: 1px solid var(--border); }}
  table.metrics {{ width: 100%; border-collapse: collapse; margin-bottom: 16px; font-size: 0.88rem; }}
  table.metrics th, table.metrics td {{ border: 1px solid var(--border); padding: 7px 10px; text-align: left; }}
  table.metrics th {{ background: #1c2530; color: var(--muted); width: 19%; font-weight: 600; }}
  table.metrics td {{ width: 31%; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  .plots {{ display: grid; grid-template-columns: 2.15fr 1fr; gap: 16px; align-items: start; }}
  .plots img {{ width: 100%; height: auto; border-radius: 6px; border: 1px solid var(--border); background: #fff; }}
  .missing {{ padding: 40px; text-align: center; color: var(--muted); border: 1px dashed var(--border); border-radius: 6px; }}
  @media (max-width: 1000px) {{ .plots {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
  <header>
    <h1>ZTF Unknown Variable Star Discovery — Top Candidates Inspection</h1>
    <p>Self-contained visual inspection report combining ZTF light curves, periodograms, Pan-STARRS1 20&quot;&times;20&quot; cutouts, Gaia DR3 astrometry, AllWISE infrared colors, and QSO/variable catalog cross-matches.</p>
  </header>
  <main>
    {''.join(cards_html)}
  </main>
</body>
</html>
"""
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(doc, encoding="utf-8")
    return html_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Astrophysical follow-up (Gaia DR3, SIMBAD, QSO/WISE/ATLAS, PS1 cutouts, HTML report)."
    )
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--source-ids", nargs="+", default=DEFAULT_TARGETS)
    parser.add_argument("--figures-dir", type=Path, default=Path("reports/figures"))
    parser.add_argument("--cutout-dir", type=Path, default=Path("reports/figures/cutouts"))
    parser.add_argument("--output-csv", type=Path, default=Path("reports/followup_summary.csv"))
    parser.add_argument("--output-html", type=Path, default=Path("reports/top3_inspection.html"))
    parser.add_argument("--refresh-cutouts", action="store_true", help="Re-download PS1 cutouts even if cached.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    with args.config.open("r", encoding="utf-8") as fh:
        config = yaml.safe_load(fh)

    targets_df = load_target_records(args.source_ids, config)
    results: list[dict[str, Any]] = []

    for trow in targets_df.to_dict(orient="records"):
        sid = str(trow["source_id"])
        ra = float(trow["ra"])
        dec = float(trow["dec"])
        logger.info("Following up Gaia DR3 %s (RA=%.5f, Dec=%+.5f)...", sid, ra, dec)

        gaia = query_gaia_params(sid, ra, dec, config)
        simbad = query_simbad_5arcsec(ra, dec)
        qwa = query_qso_wise_atlas(ra, dec, config, radius_arcsec=5.0)

        pmra = gaia["pmRA"]
        pmde = gaia["pmDE"]
        pm_tot = float(np.hypot(pmra, pmde)) if (np.isfinite(pmra) and np.isfinite(pmde)) else np.nan
        plx = gaia["Plx"]
        dist_pc = float(1000.0 / plx) if (np.isfinite(plx) and plx > 0) else np.nan

        cutout_path = args.cutout_dir / f"{sid}_ps1_cutout.png"
        try:
            saved_cutout = fetch_ps1_color_cutout(
                sid, ra, dec, cutout_path, gaia, refresh=args.refresh_cutouts
            )
        except Exception as exc:
            logger.warning("PS1 cutout failed for %s: %s", sid, exc)
            saved_cutout = None

        lc_plot_path = ensure_report_lightcurve_plot(sid, config, args.figures_dir)

        record = {
            **trow,
            **gaia,
            "pm_tot": pm_tot,
            "dist_pc": dist_pc,
            **simbad,
            **qwa,
            "lc_plot_path": str(lc_plot_path) if lc_plot_path else "",
            "cutout_path": str(saved_cutout) if saved_cutout else "",
        }
        record["astrophysical_hint"] = classify_hint(record)
        results.append(record)

    summary_df = pd.DataFrame(results)
    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    summary_df.to_csv(args.output_csv, index=False)

    html_out = generate_html_dashboard(summary_df, args.output_html)

    sep = "=" * 104
    print(f"\n{sep}")
    print("QSO / ALLWISE / ATLAS CROSS-MATCH SUMMARY (5\" RADIUS)")
    print(sep)
    qwa_cols = [
        "source_id", "Gmag", "BP-RP", "W1mag", "W2mag", "W3mag", "W1_W2",
        "in_gaia_qso", "gaia_qso_info", "in_milliquas", "milliquas_info",
        "in_atlas_var", "atlas_class", "astrophysical_hint",
    ]
    print(summary_df[qwa_cols].to_string(index=False))
    print(f"\nSummary CSV:       {args.output_csv.resolve()}")
    print(f"HTML Dashboard:    {html_out.resolve()}")
    print(f"{sep}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
