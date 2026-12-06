# ASTRAEA Architecture & Scientific Methodology

This document details the data flow, statistical methods, and engineering safeguards used across the ASTRAEA pipeline.

---

## 1. End-to-End Pipeline Data Flow

```text
Gaia DR3 (I/355/gaiadr3) ──┐
                           ├──► 5" SkyCoord X-Match ──► Unknown Candidate List
AAVSO VSX (B/vsx/vsx) ─────┘                                    │
                                                                ▼
                                                Adaptive IRSA ZTF Fetcher
                                                (1.5" cone, atomic CSV cache)
                                                                │
                                                                ▼
                                                Parallel Preprocessor (12 cores)
                                                (catflags==0, single-oid, 8σ MAD)
                                                                │
                                                                ▼
                                                data/processed/ztf_unknown_stars.parquet
                                                                │
                          ┌─────────────────────────────────────┼──────────────────────────────┐
                          ▼                                     ▼                              ▼
               Variability Screening                 Specialized Detectors           Astrophysical Follow-Up
          (chi2, eta, Stetson J, noise floor)     (Exoplanets, SNe, QSOs, ML)     (Gaia, AllWISE, SIMBAD, PS1)
                          │                                                                    │
                          ▼                                                                    ▼
          Parallel LS + BLS Periodograms                                              AAVSO VSX Export
          (16 cores, alias-masked, zg check)                                       (Palomar HJD + 180-DPI PNG)
                          │
                          ▼
             Secondary Catalog Vetting
       (Gaia Vari, Chen ZTF, ASAS-SN + 2x2 plots)
```

---

## 2. Neighbor-Blending & Multi-`oid` Disambiguation (`src/preprocess.py`)

Crowded Galactic fields introduce two major systematics in raw ZTF cone queries:
1. **Adjacent Star Blending:** A `5"` cone frequently captures a nearby star's ZTF `oid`. ASTRAEA reduces the IRSA query radius to `0.00042°` (`~1.5"`).
2. **Primary vs. Overlap Survey Grids:** A single star in ZTF often has *two* `oid`s in the same filter (e.g., primary survey field with ~1,070 epochs and a secondary overlap field with ~70 epochs). Naively picking the astrometrically closest `oid` can select the 70-epoch overlap field and drop the star.

ASTRAEA resolves this in `select_nearest_oid()`:
- Computes the median `(ra, dec)` angular separation of each `oid` relative to the target Gaia DR3 coordinates (falling back to closest median magnitude to Gaia `Gmag` if coordinates are absent).
- Groups all `oid`s within `0.5"` of the closest match (same physical star across overlapping ZTF fields) and selects the `oid` with the **highest observation count**.

Outlier rejection uses an **`8σ` MAD filter** (`1.4826 × MAD`) per star per band — strict enough to remove cosmic rays and bad zero-points while preserving deep, narrow eclipses in detached Algol-type (`EA`) binaries.

---

## 3. Variability Metrics & Empirical Noise Floor (`src/variability.py`)

For each star in `zr` (primary) and `zg` (secondary), ASTRAEA computes:
- **Reduced $\chi^2_\nu$** relative to the inverse-variance weighted mean.
- **von Neumann $\eta$:** Ratio of mean-square successive differences to sample variance. White noise yields $\eta \approx 2.0$; smooth, correlated variability (rotators, long-period variables, QSOs) yields $\eta \ll 1.5$.
- **Multi-band Stetson $J$:** Pairs `zr` and `zg` observations within `0.5 d` via a greedy two-pointer matcher and measures correlated normalized residuals across both filters.
- **Empirical Noise Floor ($z$-score):** Fits a 3-iteration sigma-clipped polynomial to $\log_{10}(\sigma_{\text{MAD}, r})$ versus Gaia `Gmag` to model the magnitude-dependent photometric floor and flag stars with excess intrinsic scatter.

---

## 4. Parallel Period Search & Alias Masking (`src/periodogram.py`)

- **Lomb-Scargle (`0.05 – 300 d`):** Uses `astropy.timeseries.LombScargle` with Baluev False Alarm Probability (`ls_fap`) and evaluates the secondary `zg` band at the exact `zr` period (`ls_zg_fap`) to verify dual-band coherence.
- **Bounded-Grid Box Least Squares (`0.25 – 30 d`):** Uses a fixed `20,000`-frequency grid (`bls.power`) followed by a `500`-point fine refinement (`±0.5%`) around the top peak. This prevents `autopower` frequency-grid explosion over 7.6-year ZTF baselines while achieving ~2s/star (~0.13s/star effective across 16 CPU cores).
- **Alias Masking:** Masks diurnal harmonics (`1.0 d`, `0.99727 d`, `0.5 d`, `0.49863 d`, `0.333 d`, `0.25 d`, `0.20 d`), lunar synodic (`29.53 d`), and diurnal-lunar beat periods (`1.03505 d`, `0.96724 d`).

---

## 5. Time-Budgeted Overnight Execution (`run_scan.py`)

`run_scan.py --hours H` reserves `--reserve-minutes` (default `25 min`) at the end of the wall-clock window:
1. `ZTFFetcher.fetch_all(..., deadline_monotonic=...)` submits downloads in bounded batches and cleanly halts new HTTP requests when the fetch deadline arrives.
2. Every completed star is already atomically written (`.tmp` → `os.replace`) to `data/raw/ztf/{source_id}.csv`.
3. Parallel preprocessing, variability screening, periodograms, specialized detectors, and vetting immediately run on all cached stars and output `reports/morning_report.md`.
