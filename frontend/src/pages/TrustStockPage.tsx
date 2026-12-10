import React, { useCallback, useEffect, useRef, useState } from "react";
import { ShieldAlert, ShieldCheck } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, LoadingPanel, PageHeader, StatusBadge } from "../components/Badges";
import { OfflineSyncCard, QrDecoderCard, SmartImportCard } from "../components/truststock/TrustStockPanels";
import { clearOfflineRecords, listOfflineRecords, OfflineRecord, queueOfflineRecord } from "../utils/offlineStore";
import type { OfflineSyncResponse, QrDecodeResponse, SmartImportPreviewResponse } from "../types";

interface BatchSnapshot {
  batch_id: string;
  facility_id: string;
  quantity: number;
  revision: number;
}

interface TrustPayload {
  as_of_date: string;
  disclaimer: string;
  network_average_trust_score: number;
  scoring_weights: Record<string, string>;
  facility_scores: Array<{
    facility_id: string;
    facility_name: string;
    trust_score: number;
    band: string;
    last_verified_date: string;
    stale_days: number;
    reconciled: boolean;
    unusual_movements: number;
    recommendation_warning: boolean;
  }>;
  unusual_movements: Array<{
    tx_id: number;
    tx_date: string;
    facility_id: string;
    batch_id: string;
    tx_type: string;
    quantity_delta: number;
    note: string;
  }>;
}

export const TrustStockPage: React.FC = () => {
  const { user } = useAuth();
  const canEdit = user?.role === "admin" || user?.role === "pharmacist" || user?.role === "demo_reviewer";
  const canCommitImport = user?.role === "admin" || user?.role === "pharmacist";

  const [data, setData] = useState<TrustPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [ocrMode, setOcrMode] = useState<"auto" | "tesseract" | "gemini">("auto");
  const [importPreview, setImportPreview] = useState<SmartImportPreviewResponse | null>(null);
  const [importMsg, setImportMsg] = useState<string | null>(null);

  const [qrInput, setQrInput] = useState("MEDRELAY|B-NEW-QR-01|F001|M001|40|2027-09-15|usable");
  const [qrResult, setQrResult] = useState<QrDecodeResponse | null>(null);

  const [offlineQueue, setOfflineQueue] = useState<OfflineRecord[]>([]);
  const [offBatchId, setOffBatchId] = useState("B-F001-M001-1");
  const [offQty, setOffQty] = useState(30);
  const snapshotKey = "medrelay_counts_" + user?.username;
  const [snapshots, setSnapshots] = useState<Record<string, BatchSnapshot>>(() => {
    try {
      return JSON.parse(localStorage.getItem(snapshotKey) || "{}");
    } catch {
      return {};
    }
  });
  const syncInProgress = useRef(false);
  const [countError, setCountError] = useState("");
  const [syncResult, setSyncResult] = useState<OfflineSyncResponse | null>(null);

  const load = useCallback(
    (signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      apiFetch<BatchSnapshot[]>("/api/inventory/batches", { signal })
        .then((rows) => {
          if (signal?.aborted) return;
          const next = Object.fromEntries(
            rows.map(({ batch_id, facility_id, quantity, revision }) => [batch_id, { batch_id, facility_id, quantity, revision }])
          );
          setSnapshots(next);
          localStorage.setItem(snapshotKey, JSON.stringify(next));
        })
        .catch((err) => {
          if (!isAbortError(err)) {
            setCountError((prev) => prev || getErrorMessage(err, "Unable to refresh offline batch snapshots"));
          }
        });
      apiFetch<TrustPayload>("/api/truststock", { signal })
        .then((res) => {
          if (!signal?.aborted) setData(res);
        })
        .catch((e) => {
          if (!isAbortError(e)) setError(getErrorMessage(e, "Unable to load TrustStock data"));
        })
        .finally(() => {
          if (!signal?.aborted) setLoading(false);
        });
    },
    [snapshotKey]
  );

  const refreshQueue = useCallback(() => {
    listOfflineRecords()
      .then((rows) => setOfflineQueue(rows.filter((r) => !r.recorded_by || r.recorded_by === user?.username)))
      .catch((err) => setCountError(getErrorMessage(err, "Unable to read local offline queue")));
  }, [user?.username]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    refreshQueue();
    return () => controller.abort();
  }, [load, refreshQueue]);

  const handleSmartUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImportMsg(null);
    setError(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch<SmartImportPreviewResponse>(
        `/api/inventory/smart-import/preview?ocr_mode=${encodeURIComponent(ocrMode)}`,
        { method: "POST", body: fd }
      );
      setImportPreview(res);
    } catch (err) {
      setError(getErrorMessage(err, "SmartImport failed"));
    } finally {
      e.target.value = "";
    }
  };

  const handleConfirmSmartImport = async () => {
    if (!importPreview?.preview_id) return;
    setError(null);
    try {
      const res = await apiFetch<{ inserted_batches: number }>("/api/inventory/upload/confirm", {
        method: "POST",
        body: JSON.stringify({ preview_id: importPreview.preview_id, confirm: true }),
      });
      setImportMsg(`Verified & committed ${res.inserted_batches} batch(es).`);
      setImportPreview(null);
      load();
    } catch (err) {
      setError(getErrorMessage(err, "Failed to commit imported batches"));
    }
  };

  const handleQrDecode = async () => {
    setError(null);
    try {
      const res = await apiFetch<QrDecodeResponse>("/api/inventory/qr-decode", {
        method: "POST",
        body: JSON.stringify({ payload_text: qrInput }),
      });
      setQrResult(res);
    } catch (err) {
      setError(getErrorMessage(err, "QR batch decode failed"));
    }
  };

  const handleQueueOffline = async () => {
    const snapshot = snapshots[offBatchId];
    if (!snapshot || !Number.isInteger(offQty) || offQty < 0) {
      setCountError("Choose a previously loaded batch and enter a nonnegative whole count.");
      return;
    }
    setCountError("");
    await queueOfflineRecord({
      tx_id: crypto.randomUUID(),
      batch_id: offBatchId,
      facility_id: snapshot.facility_id,
      observed_quantity: offQty,
      expected_version_qty: snapshot.quantity,
      expected_revision: snapshot.revision,
      recorded_by: user?.username,
      action_type: "CYCLE_COUNT",
      created_at: new Date().toISOString(),
    });
    refreshQueue();
  };

  const handleSyncOffline = useCallback(async () => {
    if (!offlineQueue.length || syncInProgress.current) return;
    syncInProgress.current = true;
    setCountError("");
    try {
      const res = await apiFetch<OfflineSyncResponse>("/api/inventory/offline-sync", {
        method: "POST",
        body: JSON.stringify({
          records: offlineQueue.map((r) => ({
            tx_id: r.tx_id,
            batch_id: r.batch_id,
            observed_quantity: r.observed_quantity,
            expected_version_qty: r.expected_version_qty,
            expected_revision: r.expected_revision,
            action_type: r.action_type,
          })),
        }),
      });
      setSyncResult(res);
      const doneIds = [...(res.synced || []), ...(res.skipped_idempotent || [])].map((x) => x.tx_id);
      await clearOfflineRecords(doneIds);
      refreshQueue();
      load();
    } finally {
      syncInProgress.current = false;
    }
  }, [offlineQueue, refreshQueue, load]);

  useEffect(() => {
    const reconnect = () => {
      if (canEdit) handleSyncOffline().catch((e) => setCountError(getErrorMessage(e, "Offline sync failed")));
    };
    window.addEventListener("online", reconnect);
    return () => window.removeEventListener("online", reconnect);
  }, [canEdit, handleSyncOffline]);

  if (loading) return <LoadingPanel label="Calculating TrustStock & inspecting audit movements..." />;

  return (
    <div className="space-y-6">
      <PageHeader
        title="TrustStock, SmartImport & Offline Sync"
        subtitle="Inventory reliability scoring (0–100), PDF/XLSX/CSV/QR intake with manual confirmation, and IndexedDB offline cycle-count sync"
      />

      {error && <ErrorPanel message={error} onRetry={() => load()} />}
      <div className="grid lg:grid-cols-3 gap-5">
        <SmartImportCard
          canEdit={canEdit}
          canCommitImport={canCommitImport}
          ocrMode={ocrMode}
          onOcrModeChange={setOcrMode}
          onSmartUpload={handleSmartUpload}
          onConfirmSmartImport={handleConfirmSmartImport}
          importMsg={importMsg}
          importPreview={importPreview}
        />
        <QrDecoderCard qrInput={qrInput} onQrInputChange={setQrInput} onDecode={handleQrDecode} qrResult={qrResult} />
        <OfflineSyncCard
          canEdit={canEdit}
          offlineQueue={offlineQueue}
          offBatchId={offBatchId}
          onOffBatchIdChange={setOffBatchId}
          offQty={offQty}
          onOffQtyChange={setOffQty}
          onQueueOffline={() => {
            handleQueueOffline().catch((e) => setCountError(getErrorMessage(e, "Failed to save offline count")));
          }}
          onSyncOffline={() => {
            handleSyncOffline().catch((e) => setCountError(getErrorMessage(e, "Offline sync failed")));
          }}
          onDiscardConflict={async (txId) => {
            await clearOfflineRecords([txId]);
            setSyncResult(null);
            refreshQueue();
            load();
          }}
          countError={countError}
          syncResult={syncResult}
        />
      </div>

      {data && (
        <>
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-teal-600" aria-hidden="true" />
                <h2 className="text-base font-bold">Facility TrustStock Scores (Network Avg: {data.network_average_trust_score}/100)</h2>
              </div>
              <span className="text-[11px] text-slate-500 dark:text-slate-400">{data.disclaimer}</span>
            </div>
            <div tabIndex={0} role="region" aria-label="Facility TrustStock reliability table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500 rounded-lg">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase">
                  <tr>
                    <th className="py-2 pr-3">Facility</th>
                    <th className="py-2 px-3">TrustScore</th>
                    <th className="py-2 px-3">Band</th>
                    <th className="py-2 px-3">Verified</th>
                    <th className="py-2 px-3">Reconciled</th>
                    <th className="py-2 pl-3">Unusual Movements</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.facility_scores.map((f) => (
                    <tr key={f.facility_id}>
                      <td className="py-2.5 pr-3 font-semibold">{f.facility_id} — {f.facility_name}</td>
                      <td className="py-2.5 px-3 font-mono font-bold">{f.trust_score}</td>
                      <td className="py-2.5 px-3"><StatusBadge status={f.band} /></td>
                      <td className="py-2.5 px-3 font-mono">{f.last_verified_date} ({f.stale_days}d ago)</td>
                      <td className="py-2.5 px-3">{f.reconciled ? "Yes" : "Mismatch"}</td>
                      <td className="py-2.5 pl-3 font-mono">{f.unusual_movements}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {data.unusual_movements.length > 0 && (
            <div className="bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 rounded-xl p-5">
              <div className="flex items-center gap-2 font-bold text-sm text-amber-900 dark:text-amber-300 mb-2">
                <ShieldAlert className="w-4 h-4" aria-hidden="true" />
                <span>Unusual Stock Movements Flagged for Audit Review (F079)</span>
              </div>
              <div className="space-y-1 text-xs">
                {data.unusual_movements.slice(0, 10).map((m) => (
                  <div key={m.tx_id} className="font-mono">
                    {m.tx_date} • {m.facility_id} • {m.batch_id} ({m.tx_type}: {m.quantity_delta}) — {m.note}
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
