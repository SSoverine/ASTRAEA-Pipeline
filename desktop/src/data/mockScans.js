// Deterministic pseudo-random helper for realistic offline / mock light curves
function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function generateSyntheticDetail(star) {
  const seed = parseInt(star.source_id.slice(-7), 10) || 4242;
  const rng = mulberry32(seed);
  const p = star.period_days || 5.0;
  const gmag = star.gmag || 16.5;
  const amp = star.amp || 0.14;
  const cls = star.classification || "ROT";
  const colorOffset = cls === "QSO" ? 0.36 : 0.85;

  const zrMjd = [];
  const zrMag = [];
  const zrErr = [];
  const zgMjd = [];
  const zgMag = [];
  const zgErr = [];

  // 7 observing seasons (MJD 58200 to 60950)
  for (let season = 0; season < 7; season++) {
    const start = 58220 + season * 365;
    for (let i = 0; i < 48; i++) {
      const t = start + rng() * 210;
      const ph = ((t - 58200) / p) % 1;
      let signal = 0;

      if (cls === "EA") {
        // Detached eclipsing binary dips
        const d1 = Math.abs(ph - 0.5);
        const d2 = Math.min(ph, 1 - ph);
        if (d1 < 0.045) signal = amp * Math.cos((d1 / 0.045) * (Math.PI / 2));
        else if (d2 < 0.04) signal = 0.45 * amp * Math.cos((d2 / 0.04) * (Math.PI / 2));
      } else if (cls === "EW") {
        signal = amp * Math.abs(Math.sin(Math.PI * ph));
      } else if (cls === "QSO") {
        signal =
          0.5 * amp * Math.sin((t - 58200) / 260) +
          0.45 * amp * Math.cos((t - 58200) / 140) +
          (t > 59600 && t < 59920 ? 0.8 * amp : 0);
      } else {
        // Spot modulation with subtle seasonal amplitude envelope
        const env = 0.7 + 0.35 * Math.sin(season * 1.1 + 0.4);
        signal = 0.5 * amp * env * Math.sin(2 * Math.PI * ph);
      }

      const noiseR = (rng() - 0.5) * 0.032;
      zrMjd.push(Number(t.toFixed(4)));
      zrMag.push(Number((gmag + signal + noiseR).toFixed(4)));
      zrErr.push(Number((0.012 + rng() * 0.008).toFixed(4)));

      if (i % 2 === 0) {
        const tg = t + 0.04;
        const noiseG = (rng() - 0.5) * 0.038;
        zgMjd.push(Number(tg.toFixed(4)));
        zgMag.push(Number((gmag + colorOffset + signal * 1.15 + noiseG).toFixed(4)));
        zgErr.push(Number((0.015 + rng() * 0.01).toFixed(4)));
      }
    }
  }

  // Sort by MJD
  const sortSeries = (m, y, e) => {
    const idx = m.map((_, i) => i).sort((a, b) => m[a] - m[b]);
    return {
      mjd: idx.map((i) => m[i]),
      mag: idx.map((i) => y[i]),
      magerr: idx.map((i) => e[i]),
    };
  };

  // Synthetic Lomb-Scargle & BLS periodograms peaking cleanly at star.period_days
  const lsPeriods = [];
  const lsPower = [];
  const blsPeriods = [];
  const blsSnr = [];
  const nPts = 360;
  for (let i = 0; i < nPts; i++) {
    const per = Math.pow(10, -1.1 + (i / (nPts - 1)) * 3.0); // 0.08 to 80d
    let pow = 0.015 + rng() * 0.025;
    if (cls !== "QSO" && star.period_days) {
      const dist = Math.abs(Math.log10(per) - Math.log10(p));
      if (dist < 0.025) pow += 0.42 * Math.exp(-Math.pow(dist / 0.008, 2));
      const dHalf = Math.abs(Math.log10(per) - Math.log10(p / 2));
      if (dHalf < 0.02) pow += 0.16 * Math.exp(-Math.pow(dHalf / 0.008, 2));
    }
    // Small diurnal alias
    if (Math.abs(per - 1.0) < 0.02) pow += 0.09;
    lsPeriods.push(Number(per.toFixed(5)));
    lsPower.push(Number(pow.toFixed(4)));

    if (per >= 0.25 && per <= 30) {
      let snr = 3.2 + rng() * 2.4;
      if (star.period_days) {
        const distB = Math.abs(Math.log10(per) - Math.log10(p));
        if (distB < 0.025) snr += (star.bls_snr ? Math.min(star.bls_snr, 45) : 18) * Math.exp(-Math.pow(distB / 0.009, 2));
      }
      blsPeriods.push(Number(per.toFixed(5)));
      blsSnr.push(Number(snr.toFixed(2)));
    }
  }

  const distLy = star.plx && star.plx > 0 ? Math.round((1000 / star.plx) * 3.26156) : null;

  return {
    source_id: star.source_id,
    ra: star.ra,
    dec: star.dec,
    coord_sexagesimal: star.coord_sexagesimal,
    coord_decimal: `${star.ra.toFixed(5)} ${star.dec >= 0 ? "+" : ""}${star.dec.toFixed(5)}`,
    status: star.status,
    classification: star.classification,
    telemetry: {
      gmag: star.gmag,
      bp_rp: star.bp_rp,
      plx: star.plx,
      e_plx: star.e_plx,
      dist_ly: distLy,
      ruwe: star.ruwe,
      teff: star.teff,
      w1_w2: star.w1_w2,
      stetson_j: star.stetson_j,
      reduced_chi2: star.reduced_chi2,
      eta: star.eta,
      skewness: star.skewness,
      amp_zr: star.amp,
      ls_period: star.period_days,
      ls_fap: star.ls_fap,
      ls_zg_fap: star.ls_zg_fap,
      bls_snr: star.bls_snr,
      best_period: star.period_days || 1.0,
      in_gaia_qso: star.classification === "QSO",
      tier_a: star.tier_a,
    },
    light_curve: {
      zr: sortSeries(zrMjd, zrMag, zrErr),
      zg: sortSeries(zgMjd, zgMag, zgErr),
    },
    periodogram: {
      ls_periods: lsPeriods,
      ls_power: lsPower,
      bls_periods: blsPeriods,
      bls_snr: blsSnr,
    },
    neighbors: star.neighbors || [],
    vsx_remarks:
      star.vsx_remarks ||
      `Gaia DR3 ${star.source_id} (${star.coord_sexagesimal}): ZTF dual-band ${star.classification} candidate, P=${star.period_days ? star.period_days.toFixed(5) + " d" : "N/A"}, Stetson J=${star.stetson_j?.toFixed(2) ?? "—"}, RUWE=${star.ruwe?.toFixed(2) ?? "—"}, W1-W2=${star.w1_w2?.toFixed(2) ?? "—"}.`,
    latex_row: `Gaia DR3 ${star.source_id} & ${star.ra.toFixed(5)} & ${star.dec >= 0 ? "+" : ""}${star.dec.toFixed(5)} & ${star.gmag.toFixed(2)} & ${star.period_days ? star.period_days.toFixed(5) : "--"} & ${star.stetson_j?.toFixed(2) ?? "--"} & ${star.classification} \\\\`,
    isSynthetic: true,
  };
}

export const INITIAL_SCANS = [
  {
    id: "scan-01-lyra",
    name: "Scan #01 • Lyra Cone",
    ra: 290.0,
    dec: 35.0,
    radius: 0.2,
    date: "2026-11-30",
    totalTargets: 1934,
    totalObs: 3250684,
    flaggedCount: 332,
    tierACount: 23,
    isLiveBackend: true,
    stars: [
      {
        source_id: "2049602618940304256",
        ra: 290.10689,
        dec: 34.86684,
        coord_sexagesimal: "19 20 25.65 +34 52 00.6",
        gmag: 16.65,
        period_days: 6.31065,
        amp: 0.162,
        stetson_j: 2.55,
        reduced_chi2: 13.38,
        eta: 1.52,
        skewness: 0.37,
        ls_fap: 8.95e-170,
        ls_zg_fap: 1.53e-54,
        bls_snr: 64.17,
        plx: 2.05,
        e_plx: 0.72,
        ruwe: 16.77,
        bp_rp: 1.30,
        w1_w2: 0.01,
        teff: null,
        tier_a: true,
        status: "approved",
        classification: "BY",
        neighbors: [{ source_id: "2049602618940304001", dra_arcsec: -4.2, ddec_arcsec: -4.6, sep_arcsec: 6.2, gmag: 18.9 }],
      },
      {
        source_id: "2049621688595119360",
        ra: 290.03251,
        dec: 34.97894,
        coord_sexagesimal: "19 20 07.80 +34 58 44.2",
        gmag: 15.13,
        period_days: 3.07571,
        amp: 0.097,
        stetson_j: 1.39,
        reduced_chi2: 6.86,
        eta: 1.05,
        skewness: 0.38,
        ls_fap: 1.09e-91,
        ls_zg_fap: 9.73e-24,
        bls_snr: 39.30,
        plx: 5.18,
        e_plx: 0.05,
        ruwe: 2.72,
        bp_rp: 2.20,
        w1_w2: 0.04,
        teff: 3847,
        tier_a: true,
        status: "approved",
        classification: "BY",
        neighbors: [{ source_id: "2049621688595119002", dra_arcsec: 5.1, ddec_arcsec: -7.8, sep_arcsec: 9.3, gmag: 16.1 }],
      },
      {
        source_id: "2049602206623356928",
        ra: 290.02210,
        dec: 34.82444,
        coord_sexagesimal: "19 20 05.30 +34 49 28.0",
        gmag: 17.86,
        period_days: null,
        amp: 0.35,
        stetson_j: 1.24,
        reduced_chi2: 4.29,
        eta: 0.50,
        skewness: 0.28,
        ls_fap: 7.29e-17,
        ls_zg_fap: 7.71e-3,
        bls_snr: 25.98,
        plx: -0.10,
        e_plx: 0.09,
        ruwe: 1.05,
        bp_rp: 0.69,
        w1_w2: 1.45,
        teff: 6067,
        tier_a: true,
        status: "approved",
        classification: "QSO",
        neighbors: [],
      },
      {
        source_id: "2049621894753550080",
        ra: 290.01965,
        dec: 34.99368,
        coord_sexagesimal: "19 20 04.72 +34 59 37.2",
        gmag: 15.28,
        period_days: 6.79896,
        amp: 0.081,
        stetson_j: 0.89,
        reduced_chi2: 4.29,
        eta: 0.79,
        skewness: 0.34,
        ls_fap: 3.52e-29,
        ls_zg_fap: 1.22e-17,
        bls_snr: 24.83,
        plx: 2.46,
        e_plx: 0.22,
        ruwe: 9.39,
        bp_rp: 2.07,
        w1_w2: 0.07,
        teff: null,
        tier_a: true,
        status: "approved",
        classification: "BY",
        neighbors: [{ source_id: "2049621894753550111", dra_arcsec: -5.4, ddec_arcsec: -3.1, sep_arcsec: 6.2, gmag: 16.4 }],
      },
      {
        source_id: "2049616534634274176",
        ra: 289.91185,
        dec: 34.96948,
        coord_sexagesimal: "19 19 38.84 +34 58 10.1",
        gmag: 17.03,
        period_days: 7.03013,
        amp: 0.123,
        stetson_j: 1.32,
        reduced_chi2: 6.14,
        eta: 0.90,
        skewness: -0.37,
        ls_fap: 1.46e-41,
        ls_zg_fap: 9.11e-10,
        bls_snr: 27.39,
        plx: 0.90,
        e_plx: 0.06,
        ruwe: 0.98,
        bp_rp: 1.48,
        w1_w2: -0.15,
        teff: 4259,
        tier_a: true,
        status: "unreviewed",
        classification: "ROT",
        neighbors: [],
      },
      {
        source_id: "2049609177350411008",
        ra: 290.18094,
        dec: 34.95305,
        coord_sexagesimal: "19 20 43.43 +34 57 11.0",
        gmag: 17.22,
        period_days: 3.44730,
        amp: 0.081,
        stetson_j: 0.61,
        reduced_chi2: 2.31,
        eta: 1.62,
        skewness: 0.03,
        ls_fap: 4.18e-53,
        ls_zg_fap: 3.69e-20,
        bls_snr: 17.49,
        plx: 0.29,
        e_plx: 0.06,
        ruwe: 0.97,
        bp_rp: 1.34,
        w1_w2: -0.04,
        teff: 4896,
        tier_a: true,
        status: "unreviewed",
        classification: "ROT",
        neighbors: [],
      },
      {
        source_id: "2049602825098742784",
        ra: 290.09745,
        dec: 34.88923,
        coord_sexagesimal: "19 20 23.39 +34 53 21.2",
        gmag: 14.28,
        period_days: 20.09060,
        amp: 0.070,
        stetson_j: 1.17,
        reduced_chi2: 3.63,
        eta: 0.86,
        skewness: 0.22,
        ls_fap: 4.73e-44,
        ls_zg_fap: 1.30e-22,
        bls_snr: 21.23,
        plx: 0.02,
        e_plx: 0.02,
        ruwe: 1.11,
        bp_rp: 1.99,
        w1_w2: -0.17,
        teff: 4743,
        tier_a: true,
        status: "unreviewed",
        classification: "AGB",
        neighbors: [],
      },
      {
        source_id: "2049619279113687680",
        ra: 289.94102,
        dec: 35.02114,
        coord_sexagesimal: "19 19 45.84 +35 01 16.1",
        gmag: 17.36,
        period_days: 0.50788,
        amp: 0.783,
        stetson_j: 1.53,
        reduced_chi2: 195.98,
        eta: 1.79,
        skewness: 0.54,
        ls_fap: 2.64e-5,
        ls_zg_fap: 0.14,
        bls_snr: 76.76,
        plx: 0.35,
        e_plx: 0.07,
        ruwe: 1.07,
        bp_rp: 1.00,
        w1_w2: null,
        teff: 5051,
        tier_a: true,
        status: "blend",
        classification: "ROT",
        neighbors: [{ source_id: "2049619279113687000", dra_arcsec: 7.4, ddec_arcsec: 1.1, sep_arcsec: 7.5, gmag: 9.8 }],
      },
    ],
  },
  {
    id: "scan-02-cygnus",
    name: "Scan #02 • Cygnus Test",
    ra: 301.2,
    dec: 40.5,
    radius: 0.2,
    date: "2026-11-30",
    totalTargets: 1420,
    totalObs: 2180400,
    flaggedCount: 194,
    tierACount: 6,
    isLiveBackend: false,
    stars: [
      {
        source_id: "2067841102938471296",
        ra: 301.18422,
        dec: 40.52104,
        coord_sexagesimal: "20 04 44.21 +40 31 15.7",
        gmag: 15.62,
        period_days: 2.41892,
        amp: 0.48,
        stetson_j: 3.84,
        reduced_chi2: 42.1,
        eta: 0.94,
        skewness: 2.45,
        ls_fap: 1.2e-112,
        ls_zg_fap: 4.1e-62,
        bls_snr: 88.4,
        plx: 1.28,
        e_plx: 0.04,
        ruwe: 1.04,
        bp_rp: 0.92,
        w1_w2: -0.02,
        teff: 5620,
        tier_a: true,
        status: "approved",
        classification: "EA",
        neighbors: [],
      },
      {
        source_id: "2067845912048192512",
        ra: 301.24115,
        dec: 40.48190,
        coord_sexagesimal: "20 04 57.88 +40 28 54.8",
        gmag: 16.18,
        period_days: 0.34182,
        amp: 0.36,
        stetson_j: 2.91,
        reduced_chi2: 29.4,
        eta: 1.38,
        skewness: 0.42,
        ls_fap: 3.4e-145,
        ls_zg_fap: 8.9e-71,
        bls_snr: 54.2,
        plx: 0.84,
        e_plx: 0.05,
        ruwe: 1.12,
        bp_rp: 1.05,
        w1_w2: 0.03,
        teff: 5310,
        tier_a: true,
        status: "unreviewed",
        classification: "EW",
        neighbors: [],
      },
      {
        source_id: "2067839011284920320",
        ra: 301.11085,
        dec: 40.55821,
        coord_sexagesimal: "20 04 26.60 +40 33 29.6",
        gmag: 17.44,
        period_days: null,
        amp: 0.42,
        stetson_j: 1.76,
        reduced_chi2: 8.9,
        eta: 0.41,
        skewness: -0.18,
        ls_fap: 2.1e-12,
        ls_zg_fap: 1.4e-4,
        bls_snr: 18.5,
        plx: 0.04,
        e_plx: 0.09,
        ruwe: 1.01,
        bp_rp: 0.58,
        w1_w2: 1.28,
        teff: null,
        tier_a: true,
        status: "unreviewed",
        classification: "QSO",
        neighbors: [],
      },
      {
        source_id: "2067848829104821760",
        ra: 301.29812,
        dec: 40.44912,
        coord_sexagesimal: "20 05 11.55 +40 26 56.8",
        gmag: 14.91,
        period_days: 4.88120,
        amp: 0.11,
        stetson_j: 1.15,
        reduced_chi2: 5.4,
        eta: 1.02,
        skewness: 0.14,
        ls_fap: 6.8e-64,
        ls_zg_fap: 2.2e-28,
        bls_snr: 22.1,
        plx: 3.92,
        e_plx: 0.04,
        ruwe: 3.18,
        bp_rp: 1.88,
        w1_w2: 0.02,
        teff: 4080,
        tier_a: true,
        status: "unreviewed",
        classification: "BY",
        neighbors: [],
      },
      {
        source_id: "2067842209184712192",
        ra: 301.16044,
        dec: 40.46110,
        coord_sexagesimal: "20 04 38.51 +40 27 40.0",
        gmag: 16.95,
        period_days: 0.61240,
        amp: 0.64,
        stetson_j: 2.12,
        reduced_chi2: 52.8,
        eta: 1.65,
        skewness: 0.88,
        ls_fap: 9.1e-18,
        ls_zg_fap: 0.32,
        bls_snr: 41.0,
        plx: 0.41,
        e_plx: 0.06,
        ruwe: 1.08,
        bp_rp: 1.12,
        w1_w2: -0.05,
        teff: 5120,
        tier_a: false,
        status: "rejected",
        classification: "ROT",
        neighbors: [{ source_id: "2067842209184712999", dra_arcsec: 2.4, ddec_arcsec: 1.8, sep_arcsec: 3.0, gmag: 12.1 }],
      },
    ],
  },
];
