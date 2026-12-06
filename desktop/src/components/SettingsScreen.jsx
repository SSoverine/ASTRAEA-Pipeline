import React, { useEffect, useState } from "react";
import { Save, RefreshCw } from "lucide-react";
import { apiGet, apiPost } from "../api";

export default function SettingsScreen({ backendOnline, onCheckBackend, onToast }) {
  const [apiEndpoint, setApiEndpoint] = useState("http://127.0.0.1:8765");
  const [cacheDir, setCacheDir] = useState("data/raw/ztf");
  const [minZrObs, setMinZrObs] = useState("80");
  const [madSigma, setMadSigma] = useState("8.0");
  const [gmagMax, setGmagMax] = useState("18.0");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!backendOnline) return;
    apiGet("/api/config")
      .then((cfg) => {
        if (cfg?.paths?.raw_ztf_dir) setCacheDir(cfg.paths.raw_ztf_dir);
        if (cfg?.preprocessing?.min_zr_obs) setMinZrObs(String(cfg.preprocessing.min_zr_obs));
        if (cfg?.preprocessing?.mad_sigma_threshold) setMadSigma(String(cfg.preprocessing.mad_sigma_threshold));
        if (cfg?.catalog?.gmag_max) setGmagMax(String(cfg.catalog.gmag_max));
      })
      .catch(() => {});
  }, [backendOnline]);

  const handleSave = async () => {
    setSaving(true);
    try {
      if (backendOnline) {
        await apiPost("/api/config", {
          min_zr_obs: Number(minZrObs),
          mad_sigma_threshold: Number(madSigma),
          gmag_max: Number(gmagMax),
        });
      }
      onToast?.("Configuration saved");
    } catch (err) {
      onToast?.(`Save failed: ${err.message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <main className="flex-1 h-[calc(100vh-52px)] overflow-y-auto px-6 py-7">
      <div className="max-w-2xl mx-auto space-y-6">
        <div className="flex items-end justify-between border-b border-white/[0.08] pb-4">
          <div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-white">
              Observatory Settings
            </h1>
            <p className="text-xs text-slate-400 mt-1">
              Local FastAPI engine connection, cache paths, and preprocessing defaults.
            </p>
          </div>
          <button
            disabled={saving}
            onClick={handleSave}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#F8FAFC] hover:bg-white text-xs font-display font-semibold text-[#05060A] transition-colors"
          >
            <Save className="w-3.5 h-3.5" />
            <span>{saving ? "Saving..." : "Save Changes"}</span>
          </button>
        </div>

        <div className="glass-panel rounded-2xl p-5 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span
              className={`w-2.5 h-2.5 rounded-full ${
                backendOnline ? "bg-emerald-400" : "bg-rose-500"
              }`}
            />
            <div>
              <div className="text-sm font-medium text-white">Local FastAPI Engine</div>
              <div className="text-xs font-mono-num text-slate-400">
                {backendOnline ? "LIVE • 127.0.0.1:8765" : "OFFLINE • Local cache active"}
              </div>
            </div>
          </div>
          <button
            onClick={onCheckBackend}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white/[0.04] hover:bg-white/[0.08] border border-white/[0.08] text-xs text-slate-200"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>Re-check</span>
          </button>
        </div>

        <div className="glass-panel rounded-2xl p-5 space-y-4">
          <Field label="FastAPI Endpoint" value={apiEndpoint} onChange={setApiEndpoint} />
          <Field label="ZTF Cache Directory" value={cacheDir} onChange={setCacheDir} />
          <div className="grid grid-cols-3 gap-3">
            <Field label="Min Clean zr Obs" value={minZrObs} onChange={setMinZrObs} type="number" />
            <Field label="MAD Sigma Clip" value={madSigma} onChange={setMadSigma} type="number" />
            <Field label="Max Gaia Gmag" value={gmagMax} onChange={setGmagMax} type="number" />
          </div>
        </div>
      </div>
    </main>
  );
}

function Field({ label, value, onChange, type = "text" }) {
  return (
    <div>
      <label className="block text-[11px] uppercase tracking-wider text-slate-400 mb-1.5">
        {label}
      </label>
      <input
        type={type}
        step="any"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full bg-[#05060A]/90 border border-white/[0.08] focus:border-sky-400/70 rounded-lg px-3 py-2 text-xs font-mono-num text-white outline-none transition-colors"
      />
    </div>
  );
}
