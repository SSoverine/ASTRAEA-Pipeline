# Candidate Vetting & AAVSO VSX Submission Workflow

Before submitting any candidate to the [AAVSO International Variable Star Index (VSX)](https://www.aavso.org/vsx/), follow this vetting checklist to eliminate blends, glares, and previously cataloged objects.

---

## Step 1: Prioritize Tier-A Candidates

After running `analyze.py` and `vet.py` (or `run_scan.py`), inspect `data/processed/vetted_candidates.csv` or `reports/morning_report.md`. Strong true variables typically satisfy at least one of:
- **Dual-band periodic:** `ls_fap <= 1e-10`, `ls_zg_fap <= 1e-4`, `ls_power >= 0.15`
- **Detached eclipsing binary:** `bls_snr >= 45` and `stetson_j >= 1.5` (always inspect both `P` and `2P` phase-folded panels!)
- **Long-term / QSO / YSO:** `von_neumann_eta_zr <= 0.8` and `stetson_j >= 1.0`

---

## Step 2: Run Astrophysical Follow-Up & Cutout Inspection

```bash
env/bin/python src/classify_followup.py \
  --source-ids <ID1> <ID2> <ID3> \
  --output-html reports/inspection.html
```

Open `reports/inspection.html` in a browser and check:
1. **Pan-STARRS1 `20"×20"` Cutout:** Confirm the target is cleanly isolated inside the `2"` aperture and free of diffraction spikes or glare halos from nearby saturated bright stars.
2. **Gaia DR3 Astrometry:**
   - Significant parallax (`Plx / e_Plx >= 3`) or proper motion → **Galactic star**.
   - `RUWE > 1.4` on an isolated PS1 source → strong indicator of an **unresolved close binary** (e.g., `BY`/`RS` active binary).
   - Zero parallax + zero proper motion + `AllWISE W1 − W2 > 0.8` → **extragalactic QSO/AGN**.
3. **Catalog Novelty:** Verify the object has no confirmed variable classification in VSX, Gaia DR3 Variability, Chen et al. ZTF, ASAS-SN, SIMBAD, or ATLAS (`dubious` without a period in ATLAS does **not** count as a confirmed variable).

---

## Step 3: Export Ready-to-Submit VSX Packages

```bash
env/bin/python export_vsx.py --source-ids <ID1> <ID2>
```

You can override the automatically inferred VSX variability type per star if needed:

```bash
env/bin/python export_vsx.py \
  --source-ids 2049575302947724800 2049592723335086080 \
  --type-override 2049575302947724800=EA 2049592723335086080=EW
```

For each star, `export_vsx.py` generates:
- `reports/vsx_submissions/{source_id}_vsx_form.md` — Copy-paste fields (`Other Names`, J2000 sexagesimal & decimal coordinates, `Variability Type`, `Max - Min r` magnitude range, Palomar **HJD** Epoch of Maximum/Minimum, refined Period ± uncertainty, and concise moderator Remarks).
- `reports/vsx_submissions/{source_id}_vsx_plot.png` — Clean 180-DPI white-background phase-folded (or unfolded HJD for aperiodic/QSO) light curve ready to upload as the VSX discovery attachment.
