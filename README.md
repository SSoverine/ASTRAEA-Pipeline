# ASTRAEA — ZTF Time-Domain Astrophysics Discovery Pipeline

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-emerald.svg)](LICENSE)
[![Data: ZTF & Gaia DR3](https://img.shields.io/badge/Data-ZTF%20%7C%20Gaia%20DR3%20%7C%20PS1-orange.svg)](https://irsa.ipac.caltech.edu/)

**ASTRAEA** is an end-to-end, high-throughput Python pipeline (with an optional FastAPI + Electron desktop workstation) for discovering **previously uncataloged variable stars, eclipsing binaries, flaring red dwarfs, and extragalactic quasars/AGN** using **Zwicky Transient Facility (ZTF)** dual-band (`zr`, `zg`) light curves and **Gaia DR3**.

Designed for both quick targeted tests and unattended multi-hour sky-cone scans, ASTRAEA handles polite adaptive IRSA ingestion, neighbor-blend disambiguation, multi-core Lomb-Scargle & Box Least Squares (BLS) periodograms, automated secondary catalog cross-matching, Pan-STARRS1 optical cutout inspection, and ready-to-submit **AAVSO VSX** packages.

---

## Key Features

- **Automated Target Selection & De-duplication:** Queries Gaia DR3 (`I/355/gaiadr3`) via VizieR (with automatic mirror fallback) and removes all known variable stars from AAVSO VSX (`B/vsx/vsx`) within a `5"` cross-match radius.
- **Resilient, Resumable ZTF Ingestion:** Downloads dual-band ZTF light curves from NASA IRSA with a tight `1.5"` cone (`0.00042°`), adaptive rate limiting on HTTP `429/504`, atomic per-star CSV caching, and wall-clock time-budget control (`--hours 8`).
- **Blend-Aware Preprocessing:** Keeps only clean (`catflags == 0`) observations, disambiguates overlapping ZTF survey field `oid`s (preferring the highest-cadence primary field matching the target star while rejecting adjacent neighbors), applies an `8σ` MAD filter, and exports to compressed Apache Parquet in parallel.
- **Multi-Core Variability & Periodogram Engine:** Computes reduced $\chi^2_\nu$, von Neumann $\eta$, dual-band Stetson $J$, Stetson $K$, skewness, kurtosis, and an empirical magnitude-dependent photometric noise floor; runs **Lomb-Scargle** (`P = 0.05–300 d` with independent `zg` confirmation) and **Box Least Squares (BLS)** across CPU cores with diurnal/lunar beat-alias masking.
- **Selectable Specialized Detection Modules:**
  - `variable_stars` — Periodic rotators, pulsators, and eclipsing binaries (`BY`, `ROT`, `EA`, `EB`, `EW`, `RR`)
  - `exoplanets` — Tuned narrow-duration BLS transit search + odd/even eclipse depth check
  - `supernovae` — Sudden dual-band brightening, nova, dwarf nova, and flare detector
  - `quasars_galaxies` — Red-noise structure function (`SF_long / SF_short`) + AllWISE `W1 − W2` & Gaia astrometry
  - `ml_anomalies` — Unsupervised `IsolationForest` outlier detection for dippers, outbursts, and exotic objects
- **Astrophysical Follow-Up & AAVSO VSX Export:** Cross-matches top candidates against Gaia DR3 Variability (`I/358/vclassre`), Chen et al. ZTF (`J/ApJS/249/18`), ASAS-SN (`II/366/catv2021`), ATLAS (`J/AJ/156/241`), Gaia QSO (`I/356/qsocand`), Milliquas (`VII/294/catalog`), AllWISE (`II/328/allwise`), and SIMBAD; fetches `20"×20"` Pan-STARRS1 color cutouts; converts Palomar `MJD` to **HJD**; and generates publication-grade plots + copy-paste VSX submission sheets.

---

## Real-World Benchmark (8-Hour Lyra Cone Scan)

In a single `7.89`-hour unattended run on a `0.55°` cone centered at `RA = 290.0°, Dec = +35.0°`:
- **10,745** ZTF light curves cached (**98.9%** fetch success rate)
- **8,529** stars retained (**14,225,466** clean `zr + zg` observations)
- **1,181** variable candidates analyzed with parallel Lomb-Scargle + BLS
- **100** Tier-A novel candidates (0 matches in VSX, Gaia DR3 Variability, Chen et al. ZTF, or ASAS-SN), including visually confirmed discoveries such as:
  - **Bright Detached Eclipsing Binary (`EA`)** — `Gaia DR3 2049575302947724800` (`G = 14.15`, `P = 2.2578 d`, `BLS SNR = 98.8`, `Stetson J = 4.00`)
  - **Contact / Semi-Detached Binary (`EW`/`EB`)** — `Gaia DR3 2049592723335086080` (`G = 16.98`, `2P = 0.5343 d`, `LS FAP = 6.9e-140`)
  - **Active Flaring Rotational M/K Dwarf (`BY`+`UV`)** — `Gaia DR3 2049575509106192768` (`G = 16.38`, `P = 2.5890 d`, `0.4 mag` `zg` flares)
  - **Close Active Binary (`BY`)** — `Gaia DR3 2049602618940304256` (`G = 16.65`, `P = 6.3107 d`, `RUWE = 16.77`, `Stetson J = 2.55`, PS1 isolated)
  - **Uncataloged `z ≈ 1.1` Quasar (`QSO`)** — `Gaia DR3 2049602206623356928` (`G = 17.86`, `W1 − W2 = +1.45`, zero parallax & PM)

---

## Quick Start

### 1. Installation

```bash
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>

python3 -m venv env
env/bin/pip install --upgrade pip
env/bin/pip install -r requirements.txt
```

### 2. Quick 20-Star End-to-End Test (~2 minutes)

```bash
env/bin/python main.py --limit 20
env/bin/python analyze.py
env/bin/python vet.py
```

### 3. Unattended 8-Hour Sky-Cone Scan

`run_scan.py` automatically stops fetching when `(hours - 25 min)` elapses so all downloaded data is cleanly preprocessed, analyzed across CPU cores, vetted, and summarized in `reports/morning_report.md`:

```bash
env/bin/python run_scan.py --hours 8 --ra 290.0 --dec 35.0 --radius 0.55
```

To run detached in the background:

```bash
nohup env/bin/python run_scan.py --hours 8 --ra 290.0 --dec 35.0 --radius 0.55 > reports/overnight_stdout.log 2>&1 &
tail -f reports/overnight_stdout.log
```

### 4. Astrophysical Follow-Up & HTML Inspection Dashboard

Run Gaia DR3 astrometry (`Plx`, `PM`, `RUWE`, `Teff`), SIMBAD, Gaia QSO, Milliquas, AllWISE (`W1 − W2`), ATLAS Variable Stars, and `20"×20"` Pan-STARRS1 color cutouts on your top candidates:

```bash
env/bin/python src/classify_followup.py \
  --source-ids 2049602618940304256 2049602206623356928 2049575302947724800 \
  --output-html reports/top_inspection.html
```

### 5. Export AAVSO VSX Submission Packages

Generate HJD-converted ephemerides, 180-DPI white-background VSX plots, and pre-filled Markdown submission sheets:

```bash
env/bin/python export_vsx.py --source-ids 2049602618940304256 2049602206623356928
```

Outputs are written to `reports/vsx_submissions/{source_id}_vsx_form.md` and `{source_id}_vsx_plot.png`.

### 6. Optional: Desktop Inspection Workstation (FastAPI + Electron)

```bash
cd desktop
npm install
npm run build
npm start
```

---

## Repository Structure

```text
.
├── config.yaml                  # Cone search, magnitude cuts, rate limits, thresholds & CPU workers
├── main.py                      # CLI: Gaia DR3 + VSX selection, ZTF ingestion & preprocessing
├── analyze.py                   # CLI: Variability screening + parallel Lomb-Scargle & BLS
├── vet.py                       # CLI: Secondary catalog cross-match + parallel 2x2 diagnostic plots
├── run_scan.py                  # CLI: Time-budgeted unattended multi-hour scan orchestrator
├── export_vsx.py                # CLI: AAVSO VSX HJD ephemeris, plots & copy-paste form exporter
├── src/
│   ├── catalog.py               # Gaia DR3 & AAVSO VSX VizieR queries with mirror fallback
│   ├── ztf_fetcher.py           # Adaptive-throttled IRSA ZTF downloader with atomic caching
│   ├── preprocess.py            # Parallel CSV parser, single-oid disambiguation & MAD clipping
│   ├── variability.py           # Stetson J/K, chi2, von Neumann eta & empirical noise floor
│   ├── periodogram.py           # Parallel alias-masked Lomb-Scargle & bounded-grid BLS
│   ├── vetting.py               # Secondary catalog cross-matching & 2x2 diagnostic plot cards
│   ├── classify_followup.py     # Gaia/SIMBAD/AllWISE/QSO/ATLAS follow-up, PS1 cutouts & HTML report
│   ├── vsx_export.py            # Palomar MJD->HJD conversion, period refinement & VSX packages
│   └── detectors/               # Selectable astrophysical detection modules
│       ├── exoplanets.py        # Tuned BLS transit & odd/even depth detector
│       ├── supernovae.py        # Dual-band brightening / transient / flare detector
│       ├── quasars_galaxies.py  # Red-noise structure function & AGN/QSO scorer
│       ├── other_stars.py       # Isolation Forest ML anomaly detector
│       └── runner.py            # Unified multi-module orchestrator
├── api/
│   └── server.py                # FastAPI backend for the interactive workstation
├── desktop/                     # Optional Electron + React + Tailwind + Plotly.js workstation
├── docs/
│   ├── ARCHITECTURE.md          # Detailed pipeline & algorithm documentation
│   └── VSX_WORKFLOW.md          # Guide to vetting blends and submitting to AAVSO VSX
├── tests/
│   └── test_pipeline.py         # Offline unit test suite
├── requirements.txt
├── pyproject.toml
├── CONTRIBUTING.md
└── LICENSE
```

---

## Configuration

All pipeline parameters live in [`config.yaml`](config.yaml):

| Section | Key Parameters |
| :--- | :--- |
| `cone_search` | `ra_deg`, `dec_deg`, `radius_deg`, `vsx_padding_deg` |
| `catalog` | `gmag_min` (`14.0`), `gmag_max` (`18.0`), `crossmatch_radius_arcsec` (`5.0`), `vizier_servers` |
| `ztf` | `search_radius_deg` (`0.00042°` ≈ `1.5"`), `max_workers`, `min_request_interval_sec`, `max_retries` |
| `performance` | `preprocess_workers`, `periodogram_workers`, `plot_workers` |
| `preprocessing` | `allowed_bands` (`zr`, `zg`), `required_catflags` (`0`), `min_zr_obs` (`80`), `mad_sigma_threshold` (`8.0`) |
| `variability` | `chi2_threshold`, `eta_threshold`, `stetson_j_threshold`, `noise_floor_sigma_threshold` |
| `periodogram` | `min_period_days`, `max_period_days`, `bls_n_frequencies`, `alias_periods_days` |

---

## Running Tests

```bash
env/bin/python -m unittest discover -s tests -v
```

---

## Documentation

- [Pipeline Architecture & Algorithms](docs/ARCHITECTURE.md)
- [Vetting & AAVSO VSX Submission Guide](docs/VSX_WORKFLOW.md)
- [Contributing Guidelines](CONTRIBUTING.md)

---

## Acknowledgments

This project makes use of public astronomical archives and open-source software:
- **Zwicky Transient Facility (ZTF)** via NASA/IPAC Infrared Science Archive (IRSA)
- **ESA Gaia DR3** and **CDS Strasbourg / Harvard CfA VizieR & SIMBAD**
- **AAVSO International Variable Star Index (VSX)**
- **Pan-STARRS1** Surveys (STScI / CDS HiPS2FITS) and **AllWISE**
- **Astropy**, **Astroquery**, **SciPy**, **scikit-learn**, and **PyArrow**
