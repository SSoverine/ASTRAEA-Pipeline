import React, { useCallback, useEffect, useMemo, useState } from "react";
import { apiGet, apiPost } from "./api";
import { INITIAL_SCANS, generateSyntheticDetail } from "./data/mockScans";
import TopNavBar from "./components/TopNavBar";
import NewScanScreen from "./components/NewScanScreen";
import VettingWorkspace from "./components/VettingWorkspace";
import ApprovedCatalogScreen from "./components/ApprovedCatalogScreen";
import SettingsScreen from "./components/SettingsScreen";

export default function App() {
  const [activeTab, setActiveTab] = useState("vetting");
  const [scans, setScans] = useState(INITIAL_SCANS);
  const [activeScanId, setActiveScanId] = useState(INITIAL_SCANS[0].id);
  const [selectedId, setSelectedId] = useState(INITIAL_SCANS[0].stars[0].source_id);
  const [quickFilter, setQuickFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [targetDetail, setTargetDetail] = useState(null);
  const [loadingTarget, setLoadingTarget] = useState(false);
  const [backendOnline, setBackendOnline] = useState(false);
  const [scanRunning, setScanRunning] = useState(false);
  const [exportingPng, setExportingPng] = useState(false);
  const [toast, setToast] = useState(null);

  const showToast = useCallback((msg) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 2500);
  }, []);

  const checkBackend = useCallback(async () => {
    try {
      await apiGet("/api/health");
      setBackendOnline(true);
    } catch {
      setBackendOnline(false);
    }
  }, []);

  useEffect(() => {
    checkBackend();
  }, [checkBackend]);

  const activeScan = useMemo(
    () => scans.find((s) => s.id === activeScanId) || scans[0],
    [scans, activeScanId]
  );

  const filteredStars = useMemo(() => {
    const list = activeScan?.stars || [];
    return list.filter((s) => {
      if (quickFilter === "tier_a" && !s.tier_a) return false;
      if (quickFilter === "unreviewed" && s.status !== "unreviewed") return false;
      if (quickFilter === "high_amp" && (s.amp == null || s.amp <= 0.3)) return false;
      if (quickFilter === "approved" && s.status !== "approved") return false;
      if (searchQuery.trim() && !s.source_id.toLowerCase().includes(searchQuery.trim().toLowerCase())) {
        return false;
      }
      return true;
    });
  }, [activeScan, quickFilter, searchQuery]);

  useEffect(() => {
    if (filteredStars.length === 0) {
      setSelectedId(null);
      return;
    }
    if (!filteredStars.some((s) => s.source_id === selectedId)) {
      setSelectedId(filteredStars[0].source_id);
    }
  }, [filteredStars, selectedId]);

  useEffect(() => {
    if (!selectedId || !activeScan) {
      setTargetDetail(null);
      return;
    }
    const starMeta = activeScan.stars.find((s) => s.source_id === selectedId);
    if (!starMeta) return;

    let cancelled = false;
    if (backendOnline && activeScan.isLiveBackend) {
      setLoadingTarget(true);
      apiGet(`/api/targets/${selectedId}`)
        .then((live) => {
          if (!cancelled) {
            setTargetDetail({
              ...live,
              status: starMeta.status,
              classification: starMeta.classification || live.classification,
            });
          }
        })
        .catch(() => {
          if (!cancelled) setTargetDetail(generateSyntheticDetail(starMeta));
        })
        .finally(() => {
          if (!cancelled) setLoadingTarget(false);
        });
    } else {
      setLoadingTarget(false);
      setTargetDetail(generateSyntheticDetail(starMeta));
    }

    return () => {
      cancelled = true;
    };
  }, [selectedId, activeScan, backendOnline]);

  const totalApproved = useMemo(
    () => scans.reduce((acc, s) => acc + s.stars.filter((st) => st.status === "approved").length, 0),
    [scans]
  );

  const moveSelection = useCallback(
    (delta) => {
      if (filteredStars.length === 0) return;
      const idx = filteredStars.findIndex((s) => s.source_id === selectedId);
      const nextIdx = idx < 0 ? 0 : Math.max(0, Math.min(filteredStars.length - 1, idx + delta));
      setSelectedId(filteredStars[nextIdx].source_id);
    },
    [filteredStars, selectedId]
  );

  const handleDecision = useCallback(
    async (newStatus) => {
      if (!selectedId || !activeScan) return;
      setScans((prev) =>
        prev.map((sc) =>
          sc.id !== activeScan.id
            ? sc
            : {
                ...sc,
                stars: sc.stars.map((st) =>
                  st.source_id === selectedId ? { ...st, status: newStatus } : st
                ),
              }
        )
      );
      setTargetDetail((prev) => (prev ? { ...prev, status: newStatus } : prev));
      showToast(`${selectedId} marked ${newStatus.toUpperCase()}`);

      if (backendOnline && activeScan.isLiveBackend) {
        apiPost(`/api/targets/${selectedId}/decision`, { status: newStatus }).catch(() => {});
      }
    },
    [selectedId, activeScan, backendOnline, showToast]
  );

  const handleClassificationChange = useCallback(
    async (cls) => {
      if (!selectedId || !activeScan) return;
      setScans((prev) =>
        prev.map((sc) =>
          sc.id !== activeScan.id
            ? sc
            : {
                ...sc,
                stars: sc.stars.map((st) =>
                  st.source_id === selectedId ? { ...st, classification: cls } : st
                ),
              }
        )
      );
      setTargetDetail((prev) => (prev ? { ...prev, classification: cls } : prev));
      showToast(`Classification set to ${cls}`);

      if (backendOnline && activeScan.isLiveBackend) {
        apiPost(`/api/targets/${selectedId}/decision`, { classification: cls }).catch(() => {});
      }
    },
    [selectedId, activeScan, backendOnline, showToast]
  );

  const handleExportPng = useCallback(async () => {
    if (!selectedId || !activeScan) return;
    if (backendOnline && activeScan.isLiveBackend) {
      setExportingPng(true);
      try {
        const res = await apiPost(`/api/targets/${selectedId}/export/vsx-png`, {});
        showToast(`Exported ${res.plot_path.split("/").pop()}`);
      } catch (err) {
        showToast(`Export error: ${err.message}`);
      } finally {
        setExportingPng(false);
      }
    } else {
      showToast(`Export PNG queued for ${selectedId}`);
    }
  }, [selectedId, activeScan, backendOnline, showToast]);

  const handleCreateScanSession = useCallback(
    ({ name, ra, dec, radius }) => {
      const nextNum = String(scans.length + 1).padStart(2, "0");
      const newScan = {
        id: `scan-${nextNum}-${Date.now()}`,
        name: `Scan #${nextNum} • ${name}`,
        ra,
        dec,
        radius,
        date: new Date().toISOString().slice(0, 10),
        totalTargets: 1840,
        totalObs: 2642880,
        flaggedCount: 218,
        tierACount: 3,
        isLiveBackend: false,
        stars: INITIAL_SCANS[1].stars.slice(0, 3).map((s, idx) => ({
          ...s,
          source_id: `${2070000000000000000 + Math.floor(ra * 1000) + idx * 137}`,
          ra: Number((ra + (idx - 1) * 0.04).toFixed(5)),
          dec: Number((dec + (idx - 1) * 0.03).toFixed(5)),
          status: "unreviewed",
        })),
      };
      setScans((prev) => [newScan, ...prev]);
      setActiveScanId(newScan.id);
      setActiveTab("vetting");
      showToast(`Created ${newScan.name}`);
    },
    [scans.length, showToast]
  );

  useEffect(() => {
    const onKeyDown = (e) => {
      if (activeTab !== "vetting") return;
      const tag = e.target?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select") return;

      if (e.key === "ArrowDown" || e.key === " ") {
        e.preventDefault();
        moveSelection(1);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        moveSelection(-1);
      } else if (e.key.toLowerCase() === "a") {
        e.preventDefault();
        handleDecision("approved");
      } else if (e.key.toLowerCase() === "b") {
        e.preventDefault();
        handleDecision("blend");
      } else if (e.key.toLowerCase() === "r") {
        e.preventDefault();
        handleDecision("rejected");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeTab, moveSelection, handleDecision]);

  return (
    <div className="h-screen w-screen flex flex-col space-canvas text-[#F8FAFC] overflow-hidden">
      <TopNavBar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        scans={scans}
        activeScan={activeScan}
        onSelectScan={(id) => {
          setActiveScanId(id);
          setQuickFilter("all");
          setSearchQuery("");
        }}
        approvedCount={totalApproved}
        backendOnline={backendOnline}
        scanRunning={scanRunning}
      />

      {activeTab === "new_scan" && (
        <NewScanScreen
          backendOnline={backendOnline}
          onCreateScanSession={handleCreateScanSession}
          onScanRunningChange={setScanRunning}
          onToast={showToast}
        />
      )}

      {activeTab === "vetting" && (
        <VettingWorkspace
          activeScan={activeScan}
          filteredStars={filteredStars}
          selectedId={selectedId}
          onSelectStar={setSelectedId}
          quickFilter={quickFilter}
          onChangeQuickFilter={setQuickFilter}
          searchQuery={searchQuery}
          onChangeSearchQuery={setSearchQuery}
          targetDetail={targetDetail}
          loadingTarget={loadingTarget}
          backendOnline={backendOnline}
          onDecision={handleDecision}
          onClassificationChange={handleClassificationChange}
          onNext={() => moveSelection(1)}
          onCopyRemarks={() => {
            if (!targetDetail) return;
            navigator.clipboard?.writeText(targetDetail.vsx_remarks || "");
            showToast("Copied VSX Remarks");
          }}
          onExportPng={handleExportPng}
          exportingPng={exportingPng}
        />
      )}

      {activeTab === "approved" && (
        <ApprovedCatalogScreen
          scans={scans}
          onOpenTarget={(scanId, sid) => {
            setActiveScanId(scanId);
            setSelectedId(sid);
            setActiveTab("vetting");
          }}
          onToast={showToast}
        />
      )}

      {activeTab === "settings" && (
        <SettingsScreen
          backendOnline={backendOnline}
          onCheckBackend={checkBackend}
          onToast={showToast}
        />
      )}

      {toast && (
        <div className="fixed bottom-5 left-1/2 -translate-x-1/2 px-4 py-2 rounded-xl bg-[#0B0D14]/95 backdrop-blur-md border border-white/[0.14] border-t-white/[0.24] text-xs font-mono-num text-white z-50">
          {toast}
        </div>
      )}
    </div>
  );
}
