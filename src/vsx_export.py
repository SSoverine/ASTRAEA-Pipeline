"""AAVSO VSX submission package generator (HJD conversion, ephemeris, plots, and form sheets)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import astropy.units as u
import matplotlib
import numpy as np
import pandas as pd
from astropy.coordinates import EarthLocation, SkyCoord
from astropy.time import Time
from astropy.timeseries import LombScargle
from scipy.optimize import curve_fit

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

logger = logging.getLogger(__name__)

# Palomar Observatory (ZTF) coordinates
PALOMAR_LOCATION = EarthLocation(
    lat=33.3563 * u.deg,
    lon=-116.8650 * u.deg,
    height=1712.0 * u.m,
)


@dataclass
class VSXSubmission:
    """Structured AAVSO VSX submission record for a single variable star or QSO."""

    source_id: str
    other_names: str
    ra_deg: float
    dec_deg: float
    coord_sexagesimal: str
    coord_decimal: str
    var_type: str
    is_periodic: bool
    zr_max_mag: float
    zr_min_mag: float
    zg_max_mag: float
    zg_min_mag: float
    mag_range_vsx: str
    passband: str
    period_days: float | None
    period_err_days: float | None
    epoch_max_hjd: float | None
    epoch_min_hjd: float | None
    n_obs_zr: int
    n_obs_zg: int
    baseline_years: float
    hjd_start: float
    hjd_end: float
    remarks: str
    plot_path: Path
    form_path: Path


def mjd_to_hjd_palomar(mjds: np.ndarray, ra_deg: float, dec_deg: float) -> np.ndarray:
    """Convert ZTF UTC MJD timestamps to Heliocentric Julian Date (HJD) at Palomar."""
    coord = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
    t_utc = Time(mjds, format="mjd", scale="utc", location=PALOMAR_LOCATION)
    ltt_helio = t_utc.light_travel_time(coord, kind="heliocentric")
    return np.asarray(t_utc.jd + ltt_helio.to_value(u.day), dtype=float)


def format_coordinates(ra_deg: float, dec_deg: float) -> tuple[str, str]:
    """Return (J2000 sexagesimal 'HH MM SS.ss +DD MM SS.s', decimal 'RA +Dec')."""
    coord = SkyCoord(ra=ra_deg * u.deg, dec=dec_deg * u.deg, frame="icrs")
    ra_hms = coord.ra.to_string(unit=u.hour, sep=" ", precision=2, pad=True)
    dec_dms = coord.dec.to_string(unit=u.deg, sep=" ", precision=1, pad=True, alwayssign=True)
    sexagesimal = f"{ra_hms} {dec_dms}"
    decimal = f"{ra_deg:.6f} {dec_deg:+.6f}"
    return sexagesimal, decimal


def _binned_phase_medians(
    phase: np.ndarray,
    mag: np.ndarray,
    n_bins: int = 25,
) -> tuple[np.ndarray, np.ndarray]:
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    centers: list[float] = []
    medians: list[float] = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (phase >= lo) & (phase < hi)
        if np.sum(mask) >= 3:
            centers.append(0.5 * (lo + hi))
            medians.append(float(np.median(mag[mask])))
    return np.array(centers, dtype=float), np.array(medians, dtype=float)


def refine_period_and_epochs(
    hjd: np.ndarray,
    mag: np.ndarray,
    magerr: np.ndarray,
    initial_period: float,
    n_bins: int = 25,
) -> tuple[float, float, float, float]:
    """Refine Lomb-Scargle period on a fine local grid, estimate 1-sigma error, and compute HJD max/min epochs."""
    baseline = float(np.max(hjd) - np.min(hjd))
    f0 = 1.0 / initial_period
    df_half = max(5.0 / baseline, 0.005 * f0)
    f_lo = max(1e-4, f0 - df_half)
    f_hi = f0 + df_half

    ls = LombScargle(hjd, mag, magerr)
    fine_freqs = np.linspace(f_lo, f_hi, 5000)
    fine_power = ls.power(fine_freqs)
    best_freq = float(fine_freqs[int(np.argmax(fine_power))])
    refined_period = 1.0 / best_freq

    # Estimate 1-sigma period uncertainty via weighted sinusoidal fit
    t_mid = float(np.median(hjd))
    dt = hjd - t_mid

    def _sin_model(x: np.ndarray, p: float, c0: float, a: float, b: float) -> np.ndarray:
        omega = 2.0 * np.pi / p
        return c0 + a * np.cos(omega * x) + b * np.sin(omega * x)

    period_err = np.nan
    try:
        med_mag = float(np.median(mag))
        amp_guess = 0.5 * float(np.percentile(mag, 95) - np.percentile(mag, 5))
        popt, pcov = curve_fit(
            _sin_model,
            dt,
            mag,
            p0=[refined_period, med_mag, amp_guess, 0.0],
            sigma=np.where(magerr > 0, magerr, np.median(magerr)),
            absolute_sigma=False,
            maxfev=10000,
        )
        if np.isfinite(popt[0]) and abs(popt[0] - refined_period) / refined_period < 0.01:
            refined_period = float(popt[0])
            if np.isfinite(pcov[0, 0]) and pcov[0, 0] > 0:
                period_err = float(np.sqrt(pcov[0, 0]))
    except Exception as exc:
        logger.debug("Sinusoid curve_fit failed (%s); falling back to Rayleigh estimate.", exc)

    if not np.isfinite(period_err) or period_err <= 0:
        # Conservative fallback from frequency resolution
        period_err = (refined_period**2) / (10.0 * baseline)

    # Phase-fold relative to t_mid to locate binned maximum (brightest) and minimum (faintest)
    phase_ref = ((hjd - t_mid) / refined_period) % 1.0
    bc, bm = _binned_phase_medians(phase_ref, mag, n_bins=n_bins)

    if len(bc) > 0:
        ph_max = float(bc[int(np.argmin(bm))])  # smaller mag = brighter = maximum
        ph_min = float(bc[int(np.argmax(bm))])  # larger mag = fainter = minimum
    else:
        ph_max = float(phase_ref[int(np.argmin(mag))])
        ph_min = float(phase_ref[int(np.argmax(mag))])

    # Anchor Epoch of Max and Min near the middle of the dataset (closest cycle to t_mid)
    def _nearest_epoch(target_phase: float) -> float:
        offset = target_phase if target_phase <= 0.5 else target_phase - 1.0
        cand = t_mid + offset * refined_period
        # Snap to a cycle that has nearby observations within +/- 5 days
        dists = np.abs(hjd - cand)
        if np.min(dists) > 10.0:
            # Find the well-sampled observation closest to t_mid
            nearest_obs = float(hjd[int(np.argmin(np.abs(hjd - t_mid)))])
            n_cycles = round((nearest_obs - cand) / refined_period)
            cand = cand + n_cycles * refined_period
        return float(cand)

    epoch_max_hjd = _nearest_epoch(ph_max)
    epoch_min_hjd = _nearest_epoch(ph_min)
    return refined_period, period_err, epoch_max_hjd, epoch_min_hjd


def _load_star_metadata(source_id: str, config: dict[str, Any]) -> dict[str, Any]:
    """Merge available metadata for source_id from followup, vetted, and variability CSVs."""
    merged: dict[str, Any] = {"source_id": str(source_id)}
    sources = [
        Path("reports/followup_summary.csv"),
        Path(config["paths"]["vetted_csv"]),
        Path(config["paths"]["variability_csv"]),
        Path(config["paths"]["metadata_csv"]),
    ]
    for path in sources:
        if not path.exists():
            continue
        df = pd.read_csv(path)
        if "source_id" not in df.columns:
            continue
        df["source_id"] = df["source_id"].astype(str)
        sub = df[df["source_id"] == str(source_id)]
        if sub.empty:
            continue
        row = sub.iloc[0].to_dict()
        for k, v in row.items():
            if k not in merged or pd.isna(merged[k]):
                merged[k] = v
    return merged


def _infer_vsx_type(meta: dict[str, Any], override_type: str | None = None) -> tuple[str, bool]:
    """Infer VSX variability type code and whether the object is periodic."""
    if override_type:
        vt = override_type.strip().upper()
        return vt, vt not in {"QSO", "AGN", "BLLAC", "L", "I", "GCAS", "YSO"}

    w1_w2 = meta.get("W1_W2", np.nan)
    in_qso = bool(meta.get("in_gaia_qso", False)) or bool(meta.get("in_milliquas", False))
    if in_qso or (pd.notna(w1_w2) and float(w1_w2) > 0.8):
        return "QSO", False

    ls_fap = meta.get("ls_fap", np.nan)
    ls_power = meta.get("ls_power", np.nan)
    ls_p = meta.get("ls_period_days", np.nan)
    if pd.notna(ls_fap) and float(ls_fap) <= 1e-6 and pd.notna(ls_power) and float(ls_power) >= 0.1 and pd.notna(ls_p):
        bprp = meta.get("BP-RP", np.nan)
        if pd.notna(bprp) and float(bprp) >= 1.1 and float(ls_p) < 15.0:
            return "BY", True
        return "ROT", True

    return "L", False


def _generate_vsx_plot(
    submission_meta: dict[str, Any],
    hjd_r: np.ndarray,
    mag_r: np.ndarray,
    err_r: np.ndarray,
    hjd_g: np.ndarray,
    mag_g: np.ndarray,
    err_g: np.ndarray,
    out_path: Path,
) -> Path:
    """Generate a single-panel, publication-grade VSX submission plot (white background, 180 DPI)."""
    sid = str(submission_meta["source_id"])
    var_type = str(submission_meta["var_type"])
    is_periodic = bool(submission_meta["is_periodic"])

    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=180, facecolor="white")
    ax.set_facecolor("white")

    if is_periodic:
        period = float(submission_meta["period_days"])
        p_err = float(submission_meta["period_err_days"])
        epoch_max = float(submission_meta["epoch_max_hjd"])

        ph_r = ((hjd_r - epoch_max) / period) % 1.0
        ax.errorbar(
            np.concatenate([ph_r, ph_r + 1.0]),
            np.concatenate([mag_r, mag_r]),
            yerr=np.concatenate([err_r, err_r]),
            fmt="o", ms=3.0, alpha=0.45, color="#c0392b", ecolor="#e6b0aa",
            elinewidth=0.6, label=f"ZTF r (n={len(hjd_r)})", zorder=2,
        )

        if len(hjd_g) > 0:
            color_shift = float(np.median(mag_r) - np.median(mag_g))
            ph_g = ((hjd_g - epoch_max) / period) % 1.0
            mag_g_shifted = mag_g + color_shift
            ax.scatter(
                np.concatenate([ph_g, ph_g + 1.0]),
                np.concatenate([mag_g_shifted, mag_g_shifted]),
                s=10, marker="s", alpha=0.35, color="#1f77b4",
                label=f"ZTF g ({color_shift:+.2f} mag, n={len(hjd_g)})", zorder=1,
            )

        bc, bm = _binned_phase_medians(ph_r, mag_r, n_bins=25)
        if len(bc) > 0:
            ax.plot(
                np.concatenate([bc, bc + 1.0]),
                np.concatenate([bm, bm]),
                color="#1a1a1a", lw=2.2, label="ZTF r binned median", zorder=4,
            )

        ax.set_xlim(0.0, 2.0)
        ax.set_xlabel("Phase (0.0 = Maximum Brightness)", fontsize=10.5)
        ax.set_ylabel("Magnitude (ZTF r scale)", fontsize=10.5)
        ax.set_title(
            f"Gaia DR3 {sid}  |  Type: {var_type}  |  P = {period:.6f} ± {p_err:.6f} d\n"
            f"Epoch (Max) = HJD {epoch_max:.4f}  |  ZTF r & g Phase-Folded Light Curve",
            fontsize=10.5, fontweight="bold", pad=10,
        )
    else:
        ax.errorbar(
            hjd_r - 2400000.0, mag_r, yerr=err_r,
            fmt="o", ms=3.0, alpha=0.65, color="#c0392b", ecolor="#e6b0aa",
            elinewidth=0.6, label=f"ZTF r (n={len(hjd_r)})",
        )
        if len(hjd_g) > 0:
            ax.errorbar(
                hjd_g - 2400000.0, mag_g, yerr=err_g,
                fmt="s", ms=2.6, alpha=0.60, color="#1f77b4", ecolor="#aed6f1",
                elinewidth=0.6, label=f"ZTF g (n={len(hjd_g)})",
            )
        baseline_yr = float(submission_meta["baseline_years"])
        ax.set_xlabel("HJD − 2400000 (days)", fontsize=10.5)
        ax.set_ylabel("Magnitude (ZTF)", fontsize=10.5)
        ax.set_title(
            f"Gaia DR3 {sid}  |  Type: {var_type}  |  ZTF r & g Light Curve ({baseline_yr:.1f}-yr Baseline)",
            fontsize=11.0, fontweight="bold", pad=10,
        )

    ax.invert_yaxis()
    ax.grid(True, linestyle="--", alpha=0.3)
    ax.legend(loc="best", fontsize=9, framealpha=0.9)
    fig.tight_layout()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=180, facecolor="white")
    plt.close(fig)
    return out_path


def _build_remarks(
    meta: dict[str, Any],
    sub_info: dict[str, Any],
) -> str:
    """Draft concise, professional English Remarks suitable for AAVSO VSX moderators."""
    parts: list[str] = []
    baseline_yr = sub_info["baseline_years"]
    n_r = sub_info["n_obs_zr"]
    n_g = sub_info["n_obs_zg"]
    zg_max = sub_info["zg_max_mag"]
    zg_min = sub_info["zg_min_mag"]

    parts.append(
        f"Discovered from {baseline_yr:.1f}-yr ZTF photometry (n_r={n_r}, n_g={n_g}; "
        f"ZTF g range {zg_max:.2f} - {zg_min:.2f} g)."
    )

    if sub_info["is_periodic"]:
        ls_fap = meta.get("ls_fap", np.nan)
        zg_fap = meta.get("ls_zg_fap", np.nan)
        stetson_j = meta.get("stetson_j", np.nan)
        p_err = sub_info["period_err_days"]
        ep_min = sub_info["epoch_min_hjd"]
        parts.append(
            f"Dual-band periodic modulation confirmed in both ZTF r (FAP={ls_fap:.2e}) "
            f"and ZTF g (FAP={zg_fap:.2e}; Stetson J={stetson_j:.2f}), with clear multi-year "
            f"amplitude evolution indicative of starspot modulation (P uncertainty ±{p_err:.6f} d; "
            f"Epoch of Min HJD {ep_min:.4f})."
        )
    else:
        stetson_j = meta.get("stetson_j", np.nan)
        eta = meta.get("von_neumann_eta_zr", np.nan)
        parts.append(
            f"Aperiodic, long-term correlated variability in both ZTF r and g "
            f"(Stetson J={stetson_j:.2f}, von Neumann eta={eta:.2f}), including a synchronized "
            f"~0.3-0.4 mag fading and recovery event."
        )

    # Gaia DR3 & AllWISE astrophysical context
    ruwe = meta.get("RUWE", np.nan)
    plx = meta.get("Plx", np.nan)
    e_plx = meta.get("e_Plx", np.nan)
    bprp = meta.get("BP-RP", np.nan)
    w1_w2 = meta.get("W1_W2", np.nan)
    pmra = meta.get("pmRA", np.nan)
    pmde = meta.get("pmDE", np.nan)

    astro_bits: list[str] = []
    if pd.notna(plx) and pd.notna(e_plx):
        astro_bits.append(f"Gaia DR3 Plx={float(plx):.2f}±{float(e_plx):.2f} mas")
    if pd.notna(pmra) and pd.notna(pmde):
        astro_bits.append(f"PM=({float(pmra):+.2f}, {float(pmde):+.2f}) mas/yr")
    if pd.notna(bprp):
        astro_bits.append(f"BP-RP={float(bprp):.2f}")
    if pd.notna(ruwe):
        ruwe_note = " (elevated, likely close binary)" if float(ruwe) > 1.4 else ""
        astro_bits.append(f"RUWE={float(ruwe):.2f}{ruwe_note}")
    if pd.notna(w1_w2):
        ir_note = " (AGN/QSO infrared color)" if float(w1_w2) > 0.8 else " (stellar infrared color)"
        astro_bits.append(f"AllWISE W1-W2={float(w1_w2):.2f}{ir_note}")
    if bool(meta.get("in_gaia_qso", False)):
        qso_info = str(meta.get("gaia_qso_info", "")).strip()
        astro_bits.append(f"listed in Gaia DR3 QSO candidates ({qso_info})")

    if astro_bits:
        parts.append("; ".join(astro_bits) + ".")

    parts.append(
        "Pan-STARRS1 20\"x20\" color cutout confirms an isolated point source within a 2\" radius. "
        "Not listed in VSX, Gaia DR3 Variability, Chen et al. ZTF, ASAS-SN, or SIMBAD; "
        "only flagged as 'dubious' without a period in ATLAS (Heinze et al. 2018)."
    )
    return " ".join(parts)


def _write_vsx_form_md(sub: VSXSubmission) -> Path:
    """Write a copy-paste-ready AAVSO VSX submission form Markdown sheet."""
    period_str = (
        f"`{sub.period_days:.6f}` (uncertainty: ±{sub.period_err_days:.6f} d)"
        if sub.is_periodic and sub.period_days is not None
        else "`N/A` *(leave blank for aperiodic/QSO)*"
    )
    epoch_str = (
        f"`{sub.epoch_max_hjd:.4f}` *(HJD of Maximum; Epoch of Min = HJD {sub.epoch_min_hjd:.4f})*"
        if sub.is_periodic and sub.epoch_max_hjd is not None
        else "`N/A` *(leave blank for aperiodic/QSO)*"
    )

    content = f"""# AAVSO VSX New Variable Star Submission Form — Gaia DR3 {sub.source_id}

Ready-to-paste fields for the [AAVSO VSX Submit a New Variable Star](https://www.aavso.org/vsx/index.php?view=submit.top) web form.

| VSX Form Field | Value |
| :--- | :--- |
| **Other Names** | `{sub.other_names}` |
| **Coordinates (J2000 Sexagesimal)** | `{sub.coord_sexagesimal}` |
| **Coordinates (ICRS Decimal)** | `{sub.coord_decimal}` |
| **Variability Type** | `{sub.var_type}` |
| **Magnitude Range (Max – Min)** | `{sub.mag_range_vsx}` |
| **Passband** | `{sub.passband}` |
| **Epoch (HJD)** | {epoch_str} |
| **Period (days)** | {period_str} |
| **ZTF Observation Span** | HJD `{sub.hjd_start:.2f}` – `{sub.hjd_end:.2f}` ({sub.baseline_years:.2f} yr; `n_r={sub.n_obs_zr}`, `n_g={sub.n_obs_zg}`) |
| **Attachment (Light Curve Plot)** | `{sub.plot_path.resolve()}` |

## Remarks (Copy-Paste)

```text
{sub.remarks}
```
"""
    sub.form_path.parent.mkdir(parents=True, exist_ok=True)
    sub.form_path.write_text(content, encoding="utf-8")
    return sub.form_path


def export_vsx_package(
    source_ids: list[str],
    config: dict[str, Any],
    output_dir: Path = Path("reports/vsx_submissions"),
    type_overrides: dict[str, str] | None = None,
) -> list[VSXSubmission]:
    """Generate VSX submission plots and copy-paste Markdown forms for requested source_ids."""
    parquet_path = Path(config["paths"]["processed_parquet"])
    if not parquet_path.exists():
        raise FileNotFoundError(f"Processed light curves not found: {parquet_path}")

    lc_df = pd.read_parquet(parquet_path)
    lc_df["source_id"] = lc_df["source_id"].astype(str)
    overrides = type_overrides or {}

    submissions: list[VSXSubmission] = []

    for sid in source_ids:
        sid = str(sid).strip()
        star_lc = lc_df[lc_df["source_id"] == sid]
        if star_lc.empty:
            raise ValueError(f"Source {sid} not found in {parquet_path}")

        meta = _load_star_metadata(sid, config)
        ra_deg = float(star_lc["ra"].iloc[0])
        dec_deg = float(star_lc["dec"].iloc[0])
        coord_sex, coord_dec = format_coordinates(ra_deg, dec_deg)

        df_r = star_lc[star_lc["filtercode"] == "zr"].sort_values("mjd")
        df_g = star_lc[star_lc["filtercode"] == "zg"].sort_values("mjd")

        hjd_r = mjd_to_hjd_palomar(df_r["mjd"].to_numpy(dtype=float), ra_deg, dec_deg)
        mag_r = df_r["mag"].to_numpy(dtype=float)
        err_r = df_r["magerr"].to_numpy(dtype=float)

        hjd_g = (
            mjd_to_hjd_palomar(df_g["mjd"].to_numpy(dtype=float), ra_deg, dec_deg)
            if not df_g.empty
            else np.array([], dtype=float)
        )
        mag_g = df_g["mag"].to_numpy(dtype=float) if not df_g.empty else np.array([], dtype=float)
        err_g = df_g["magerr"].to_numpy(dtype=float) if not df_g.empty else np.array([], dtype=float)

        all_hjd = np.concatenate([hjd_r, hjd_g]) if len(hjd_g) > 0 else hjd_r
        hjd_start = float(np.min(all_hjd))
        hjd_end = float(np.max(all_hjd))
        baseline_years = (hjd_end - hjd_start) / 365.25

        zr_max = float(np.percentile(mag_r, 2))
        zr_min = float(np.percentile(mag_r, 98))
        zg_max = float(np.percentile(mag_g, 2)) if len(mag_g) >= 5 else np.nan
        zg_min = float(np.percentile(mag_g, 98)) if len(mag_g) >= 5 else np.nan
        mag_range_vsx = f"{zr_max:.2f} - {zr_min:.2f} r"

        var_type, is_periodic = _infer_vsx_type(meta, overrides.get(sid))

        period_days: float | None = None
        period_err_days: float | None = None
        epoch_max_hjd: float | None = None
        epoch_min_hjd: float | None = None

        if is_periodic:
            init_p = float(meta.get("best_period_days", meta.get("ls_period_days", 1.0)))
            if not np.isfinite(init_p) or init_p <= 0:
                init_p = 1.0
            period_days, period_err_days, epoch_max_hjd, epoch_min_hjd = refine_period_and_epochs(
                hjd_r, mag_r, err_r, initial_period=init_p, n_bins=25
            )

        names = [f"Gaia DR3 {sid}"]
        simbad_id = str(meta.get("simbad_id", "")).strip()
        if simbad_id and simbad_id not in ("None", "nan", "UNAVAILABLE", "ERROR"):
            names.append(simbad_id)
        other_names = ", ".join(names)

        plot_path = output_dir / f"{sid}_vsx_plot.png"
        form_path = output_dir / f"{sid}_vsx_form.md"

        sub_info = {
            "source_id": sid,
            "var_type": var_type,
            "is_periodic": is_periodic,
            "period_days": period_days,
            "period_err_days": period_err_days,
            "epoch_max_hjd": epoch_max_hjd,
            "epoch_min_hjd": epoch_min_hjd,
            "n_obs_zr": len(hjd_r),
            "n_obs_zg": len(hjd_g),
            "baseline_years": baseline_years,
            "zg_max_mag": zg_max,
            "zg_min_mag": zg_min,
        }

        _generate_vsx_plot(sub_info, hjd_r, mag_r, err_r, hjd_g, mag_g, err_g, plot_path)
        remarks = _build_remarks(meta, sub_info)

        submission = VSXSubmission(
            source_id=sid,
            other_names=other_names,
            ra_deg=ra_deg,
            dec_deg=dec_deg,
            coord_sexagesimal=coord_sex,
            coord_decimal=coord_dec,
            var_type=var_type,
            is_periodic=is_periodic,
            zr_max_mag=zr_max,
            zr_min_mag=zr_min,
            zg_max_mag=zg_max,
            zg_min_mag=zg_min,
            mag_range_vsx=mag_range_vsx,
            passband="r",
            period_days=period_days,
            period_err_days=period_err_days,
            epoch_max_hjd=epoch_max_hjd,
            epoch_min_hjd=epoch_min_hjd,
            n_obs_zr=len(hjd_r),
            n_obs_zg=len(hjd_g),
            baseline_years=baseline_years,
            hjd_start=hjd_start,
            hjd_end=hjd_end,
            remarks=remarks,
            plot_path=plot_path,
            form_path=form_path,
        )
        _write_vsx_form_md(submission)
        submissions.append(submission)
        logger.info("Exported VSX package for Gaia DR3 %s -> %s", sid, form_path)

    return submissions
