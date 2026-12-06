# Contributing to ASTRAEA

Contributions from astronomers, citizen scientists, and software engineers are welcome!

## Getting Started

1. Fork the repository and create a feature branch:
   ```bash
   git checkout -b feat/my-detector
   ```
2. Set up a local Python virtual environment and install dependencies:
   ```bash
   python3 -m venv env
   env/bin/pip install -r requirements.txt
   ```
3. Run the offline unit test suite before and after making changes:
   ```bash
   env/bin/python -m unittest discover -s tests -v
   ```

## Adding a New Detection Module

All specialized astrophysical detectors live under `src/detectors/`:

1. Create `src/detectors/<your_module>.py` exposing a function that accepts `config: dict[str, Any]`, reads `data/processed/ztf_unknown_stars.parquet` and/or `data/processed/variability_features.csv`, and writes a ranked CSV to `data/processed/detections_<your_module>.csv`.
2. Register the module metadata in `AVAILABLE_MODULES` and invoke it inside `run_selected_modules()` in `src/detectors/runner.py`.
3. Add unit tests for any new statistical or signal-processing logic in `tests/`.

## Scientific & Code Standards

- **Never leak cataloged variables:** Always cross-match against AAVSO VSX (`B/vsx/vsx`) and secondary catalogs (`I/358/vclassre`, `J/ApJS/249/18/table2`, `II/366/catv2021`) before labeling a target as novel.
- **Avoid committing large data artifacts:** Raw ZTF CSVs, Parquet datasets, cutouts, and scan logs are intentionally excluded via `.gitignore`.
- **Keep CLI tools resumable and polite:** Any new external API calls should include timeouts, exponential backoff retries, and local caching.
