"""Offline unit tests for core ASTRAEA astronomy, preprocessing, and statistics modules."""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from src.periodogram import _alias_mask
from src.preprocess import mad_outlier_filter, select_nearest_oid
from src.variability import (
    _reduced_chi2,
    _stetson_j_multiband,
    _stetson_k,
    _von_neumann_eta,
    _weighted_mean_and_std,
)
from src.vsx_export import format_coordinates, mjd_to_hjd_palomar


class TestPreprocess(unittest.TestCase):
    def test_select_nearest_oid_prefers_primary_field_over_overlap_and_rejects_neighbor(self) -> None:
        # Target star at (290.10000, 34.80000):
        # - Primary ZTF field: 100 obs, 0.05" offset
        # - Secondary overlap field: 20 obs, 0.03" offset (same star!)
        # - Neighbor blend: 150 obs, 1.30" offset (different star!)
        n_prim, n_ovl, n_nb = 100, 20, 150
        df = pd.DataFrame(
            {
                "oid": ["primary"] * n_prim + ["overlap"] * n_ovl + ["neighbor"] * n_nb,
                "ztf_ra": [290.100015] * n_prim + [290.100009] * n_ovl + [290.10044] * n_nb,
                "ztf_dec": [34.80000] * n_prim + [34.80000] * n_ovl + [34.80000] * n_nb,
                "mag": [16.5] * (n_prim + n_ovl) + [15.2] * n_nb,
            }
        )
        out = select_nearest_oid(df, target_ra=290.10000, target_dec=34.80000, target_gmag=16.5)
        self.assertEqual(len(out), n_prim)
        self.assertEqual(out["oid"].unique().tolist(), ["primary"])

    def test_mad_outlier_filter_clips_extreme_spike_and_handles_zero_mad(self) -> None:
        mags = np.full(100, 16.0)
        mags[:50] = 16.01
        mags[50:99] = 15.99
        mags[99] = 19.5  # extreme cosmic ray / bad zero-point
        df = pd.DataFrame({"mag": mags})
        cleaned, n_removed = mad_outlier_filter(df, sigma_threshold=8.0)
        self.assertEqual(n_removed, 1)
        self.assertEqual(len(cleaned), 99)

        # Constant-magnitude edge case (MAD == 0) should drop 0 rows
        const_df = pd.DataFrame({"mag": np.full(20, 15.0)})
        const_clean, n_rem_const = mad_outlier_filter(const_df, sigma_threshold=8.0)
        self.assertEqual(n_rem_const, 0)
        self.assertEqual(len(const_clean), 20)


class TestVariabilityMetrics(unittest.TestCase):
    def test_smooth_sinusoid_yields_low_eta_and_positive_stetson_j(self) -> None:
        t = np.linspace(58200.0, 58300.0, 200)
        mag_r = 16.0 + 0.15 * np.sin(2 * np.pi * (t - 58200.0) / 10.0)
        mag_g = 16.8 + 0.18 * np.sin(2 * np.pi * (t - 58200.0) / 10.0)
        err = np.full_like(t, 0.015)

        w_mean_r, _ = _weighted_mean_and_std(mag_r, err)
        w_mean_g, _ = _weighted_mean_and_std(mag_g, err)
        rchi2 = _reduced_chi2(mag_r, err, w_mean_r)
        eta = _von_neumann_eta(t, mag_r)
        sk = _stetson_k(mag_r, err, w_mean_r)
        sj, n_pairs = _stetson_j_multiband(t, mag_r, err, w_mean_r, t + 0.05, mag_g, err, w_mean_g, max_dt_days=0.5)

        self.assertGreater(rchi2, 20.0)
        self.assertLess(eta, 0.2)
        self.assertGreater(sk, 0.8)
        self.assertEqual(n_pairs, 200)
        self.assertGreater(sj, 5.0)


class TestPeriodogramAndVSX(unittest.TestCase):
    def test_alias_mask_flags_diurnal_and_keeps_true_period(self) -> None:
        periods = np.array([0.500, 1.001, 2.25776, 6.31065, 29.53])
        mask = _alias_mask(periods, alias_periods=[0.5, 1.0, 29.53059], tolerance_frac=0.015)
        self.assertEqual(mask.tolist(), [True, True, False, False, True])

    def test_palomar_mjd_to_hjd_and_coordinate_formatting(self) -> None:
        mjds = np.array([58200.0, 59500.0])
        hjds = mjd_to_hjd_palomar(mjds, ra_deg=290.10689, dec_deg=34.86684)
        # HJD should be within +/- 0.006 days (~8.3 light-minutes) of JD = MJD + 2400000.5
        diffs = np.abs(hjds - (mjds + 2400000.5))
        self.assertTrue(np.all(diffs < 0.006))

        sex, dec_str = format_coordinates(290.106892, 34.866839)
        self.assertEqual(sex, "19 20 25.65 +34 52 00.6")
        self.assertEqual(dec_str, "290.106892 +34.866839")


if __name__ == "__main__":
    unittest.main()
