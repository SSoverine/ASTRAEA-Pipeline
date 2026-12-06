"""Target selection from Gaia DR3 and known-variable filtering via AAVSO VSX."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import astropy.units as u
import numpy as np
import pandas as pd
from astropy.coordinates import SkyCoord
from astroquery.vizier import Vizier

logger = logging.getLogger(__name__)


@dataclass
class CatalogStats:
    """Summary statistics from target selection and VSX cross-matching."""

    total_gaia_stars: int
    vsx_sources_in_region: int
    known_variables_removed: int
    unknown_candidates: int
    catalog_csv_path: Path | None = None


DEFAULT_VIZIER_SERVERS = [
    "vizier.cds.unistra.fr",
    "vizier.cfa.harvard.edu",
    "vizier.nao.ac.jp",
]


def _query_vizier_with_fallback(
    center: SkyCoord,
    radius: u.Quantity,
    catalog_id: str,
    columns: list[str],
    timeout: int,
    servers: list[str],
    column_filters: dict[str, str] | None = None,
):
    """Query VizieR with automatic mirror fallback on HTTP or connection errors."""
    last_exc: Exception | None = None
    for server in servers:
        vizier = Vizier(
            columns=columns,
            column_filters=column_filters or {},
            row_limit=-1,
            timeout=timeout,
            vizier_server=server,
        )
        try:
            return vizier.query_region(center, radius=radius, catalog=catalog_id)
        except Exception as exc:
            last_exc = exc
            logger.warning("VizieR mirror %s failed for %s (%s); trying next mirror...", server, catalog_id, exc)
    raise RuntimeError(f"All VizieR mirrors failed for {catalog_id}: {last_exc}") from last_exc


def query_gaia_dr3(config: dict[str, Any]) -> pd.DataFrame:
    """Query Gaia DR3 via VizieR within the configured cone and Gmag range."""
    cone = config["cone_search"]
    cat_cfg = config["catalog"]

    ra_deg = float(cone["ra_deg"])
    dec_deg = float(cone["dec_deg"])
    radius_deg = float(cone["radius_deg"])
    gmag_min = float(cat_cfg["gmag_min"])
    gmag_max = float(cat_cfg["gmag_max"])
    vizier_id = str(cat_cfg["gaia_vizier_id"])
    timeout = int(cat_cfg.get("vizier_timeout_sec", 120))
    servers = list(cat_cfg.get("vizier_servers", DEFAULT_VIZIER_SERVERS))

    logger.info(
        "Querying Gaia DR3 (%s) at RA=%.4f, Dec=%.4f, radius=%.4f deg, Gmag=[%.2f, %.2f]",
        vizier_id,
        ra_deg,
        dec_deg,
        radius_deg,
        gmag_min,
        gmag_max,
    )

    center = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
    tables = _query_vizier_with_fallback(
        center=center,
        radius=radius_deg * u.deg,
        catalog_id=vizier_id,
        columns=["Source", "RA_ICRS", "DE_ICRS", "Gmag"],
        column_filters={"Gmag": f"{gmag_min}..{gmag_max}"},
        timeout=timeout,
        servers=servers,
    )

    if not tables or len(tables) == 0:
        logger.warning("Gaia DR3 query returned no tables.")
        return pd.DataFrame(columns=["source_id", "ra", "dec", "gmag"])

    df = tables[0].to_pandas()
    rename_map = {
        "Source": "source_id",
        "RA_ICRS": "ra",
        "DE_ICRS": "dec",
        "Gmag": "gmag",
    }
    missing = [col for col in rename_map if col not in df.columns]
    if missing:
        raise ValueError(f"Expected columns {missing} missing from Gaia DR3 response: {list(df.columns)}")

    df = df[list(rename_map.keys())].rename(columns=rename_map)
    df["source_id"] = df["source_id"].astype(str).str.strip()
    for col in ("ra", "dec", "gmag"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["source_id", "ra", "dec", "gmag"])
    df = df[(df["gmag"] >= gmag_min) & (df["gmag"] <= gmag_max)]
    df = df.drop_duplicates(subset=["source_id"]).reset_index(drop=True)

    logger.info("Found %d Gaia DR3 stars within Gmag [%.2f, %.2f].", len(df), gmag_min, gmag_max)
    return df


def query_vsx(config: dict[str, Any]) -> pd.DataFrame:
    """Query AAVSO VSX via VizieR in a slightly padded cone around the target region."""
    cone = config["cone_search"]
    cat_cfg = config["catalog"]

    ra_deg = float(cone["ra_deg"])
    dec_deg = float(cone["dec_deg"])
    radius_deg = float(cone["radius_deg"]) + float(cone.get("vsx_padding_deg", 0.05))
    vizier_id = str(cat_cfg["vsx_vizier_id"])
    timeout = int(cat_cfg.get("vizier_timeout_sec", 120))
    servers = list(cat_cfg.get("vizier_servers", DEFAULT_VIZIER_SERVERS))

    logger.info(
        "Querying AAVSO VSX (%s) at RA=%.4f, Dec=%.4f, padded radius=%.4f deg",
        vizier_id,
        ra_deg,
        dec_deg,
        radius_deg,
    )

    center = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
    tables = _query_vizier_with_fallback(
        center=center,
        radius=radius_deg * u.deg,
        catalog_id=vizier_id,
        columns=["Name", "RAJ2000", "DEJ2000", "Type"],
        timeout=timeout,
        servers=servers,
    )

    if not tables or len(tables) == 0:
        logger.info("AAVSO VSX query returned 0 known variables in this region.")
        return pd.DataFrame(columns=["name", "ra", "dec", "var_type"])

    table = tables[0]
    df = table.to_pandas()

    if "RAJ2000" not in df.columns or "DEJ2000" not in df.columns:
        raise ValueError(f"Expected RAJ2000/DEJ2000 columns missing from VSX response: {list(df.columns)}")

    if np.issubdtype(df["RAJ2000"].dtype, np.number) and np.issubdtype(df["DEJ2000"].dtype, np.number):
        ra_vals = pd.to_numeric(df["RAJ2000"], errors="coerce")
        dec_vals = pd.to_numeric(df["DEJ2000"], errors="coerce")
    else:
        coords = SkyCoord(
            df["RAJ2000"].astype(str).tolist(),
            df["DEJ2000"].astype(str).tolist(),
            unit=(u.hourangle, u.deg),
            frame="icrs",
        )
        ra_vals = coords.ra.deg
        dec_vals = coords.dec.deg

    out = pd.DataFrame(
        {
            "name": df["Name"].astype(str) if "Name" in df.columns else "",
            "ra": ra_vals,
            "dec": dec_vals,
            "var_type": df["Type"].astype(str) if "Type" in df.columns else "",
        }
    )
    out = out.dropna(subset=["ra", "dec"]).reset_index(drop=True)
    logger.info("Found %d AAVSO VSX known variables in padded region.", len(out))
    return out


def filter_known_variables(
    gaia_df: pd.DataFrame,
    vsx_df: pd.DataFrame,
    threshold_arcsec: float = 5.0,
) -> tuple[pd.DataFrame, int]:
    """Remove Gaia sources that cross-match within threshold_arcsec of any VSX source."""
    if gaia_df.empty or vsx_df.empty:
        return gaia_df.copy().reset_index(drop=True), 0

    gaia_coords = SkyCoord(
        ra=gaia_df["ra"].to_numpy(dtype=float) * u.deg,
        dec=gaia_df["dec"].to_numpy(dtype=float) * u.deg,
        frame="icrs",
    )
    vsx_coords = SkyCoord(
        ra=vsx_df["ra"].to_numpy(dtype=float) * u.deg,
        dec=vsx_df["dec"].to_numpy(dtype=float) * u.deg,
        frame="icrs",
    )

    _, sep2d, _ = gaia_coords.match_to_catalog_sky(vsx_coords)
    is_known = sep2d <= (threshold_arcsec * u.arcsec)
    n_known = int(np.sum(is_known))

    unknown_df = gaia_df.loc[~is_known].copy().reset_index(drop=True)
    logger.info(
        "Cross-match (<= %.1f arcsec): removed %d known variables, %d unknown candidates remain.",
        threshold_arcsec,
        n_known,
        len(unknown_df),
    )
    return unknown_df, n_known


def build_candidate_catalog(config: dict[str, Any]) -> tuple[pd.DataFrame, CatalogStats]:
    """Run Gaia DR3 target selection and AAVSO VSX cross-matching."""
    gaia_df = query_gaia_dr3(config)
    vsx_df = query_vsx(config)

    threshold_arcsec = float(config["catalog"].get("crossmatch_radius_arcsec", 5.0))
    unknown_df, n_known = filter_known_variables(gaia_df, vsx_df, threshold_arcsec=threshold_arcsec)

    catalog_dir = Path(config["paths"]["catalog_dir"])
    catalog_dir.mkdir(parents=True, exist_ok=True)
    catalog_csv_path = catalog_dir / "gaia_unknown_candidates.csv"
    unknown_df.to_csv(catalog_csv_path, index=False)

    stats = CatalogStats(
        total_gaia_stars=len(gaia_df),
        vsx_sources_in_region=len(vsx_df),
        known_variables_removed=n_known,
        unknown_candidates=len(unknown_df),
        catalog_csv_path=catalog_csv_path,
    )
    return unknown_df, stats
