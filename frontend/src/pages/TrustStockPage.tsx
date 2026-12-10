import React, { useCallback, useEffect, useRef, useState } from "react";
import { QrCode, RefreshCw, ShieldAlert, ShieldCheck, Upload, WifiOff } from "lucide-react";
import { apiFetch } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, LoadingPanel, PageHeader, StatusBadge } from "../components/Badges";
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

  // SmartImport state
  const [ocrMode, setOcrMode] = useState<"auto" | "tesseract" | "gemini">("auto");
  const [importPreview, setImportPreview] = useState<SmartImportPreviewResponse | null>(null);
  const [importMsg, setImportMsg] = useState<string | null>(null);

  // QR Decode state
  const [qrInput, setQrInput] = useState("MEDRELAY|B-NEW-QR-01|F001|M001|40|2027-09-15|usable");
  const [qrResult, setQrResult] = useState<QrDecodeResponse | null>(null);

  // IndexedDB Offline Queue state
  const [offlineQueue, setOfflineQueue] = useState<OfflineRecord[]>([]);
  const [offBatchId, setOffBatchId] = useState("B-F001-M001-1");
  const [offQty, setOffQty] = useState(30);
  const snapshotKey = "medrelay_counts_" + user?.username;
  const [snapshots, setSnapshots] = useState<Record<string, BatchSnapshot>>(() => {
    try { return JSON.parse(localStorage.getItem(snapshotKey) || "{}"); } catch { return {}; }
  });
  const syncInProgress = useRef(false);
  const [countError, setCountError] = useState("");
  const [syncResult, setSyncResult] = useState<OfflineSyncResponse | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    setError(null);
    apiFetch<BatchSnapshot[]>("/api/inventory/batches").then(rows => {
      const next = Object.fromEntries(rows.map(({batch_id, facility_id, quantity, revision}) =>
        [batch_id, {batch_id, facility_id, quantity, revision}]));
      setSnapshots(next);
      localStorage.setItem(snapshotKey, JSON.stringify(next));
    }).catch(() => {});
    apiFetch<TrustPayload>("/api/truststock")
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [snapshotKey]);

  const refreshQueue = useCallback(() => {
    listOfflineRecords().then(rows => setOfflineQueue(rows.filter(r => !r.recorded_by || r.recorded_by === user?.username))).catch(() => {});
  }, [user?.username]);

  useEffect(() => {
    load();
    refreshQueue();
  }, [load, refreshQueue]);

  const handleSmartUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImportMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch<SmartImportPreviewResponse>(`/api/inventory/smart-import/preview?ocr_mode=${encodeURIComponent(ocrMode)}`, { method: "POST", body: fd });
      setImportPreview(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "SmartImport failed");
    } finally {
      e.target.value = "";
    }
  };

  const handleConfirmSmartImport = async () => {
    if (!importPreview?.preview_id) return;
    const res = await apiFetch<{ inserted_batches: number }>("/api/inventory/upload/confirm", {
      method: "POST",
      body: JSON.stringify({ preview_id: importPreview.preview_id, confirm: true }),
    });
    setImportMsg(`Verified & committed ${res.inserted_batches} batch(es).`);
    setImportPreview(null);
    load();
  };

  const handleQrDecode = async () => {
    const res = await apiFetch<QrDecodeResponse>("/api/inventory/qr-decode", {
      method: "POST",
      body: JSON.stringify({ payload_text: qrInput }),
    });
    setQrResult(res);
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
      if (canEdit) handleSyncOffline().catch(e => setCountError(e.message));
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

      {error && <ErrorPanel message={error} onRetry={load} />}
      {/* Top KPI + SmartImport + QR + Offline Grid */}
      <div className="grid lg:grid-cols-3 gap-5">
        {/* SmartImport */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
          <div className="flex items-center gap-2 font-bold text-sm">
            <Upload className="w-4 h-4 text-teal-600" />
            <span>SmartImport (CSV / XLSX / PDF / Register Photo)</span>
          </div>
          <p className="text-xs text-slate-500">
            Uploaded files are treated as untrusted input (≤5 MB) and require manual verification before saving.
          </p>
          {canEdit && (
            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="OCR extraction mode"
                value={ocrMode}
                onChange={(e) => setOcrMode(e.target.value as "auto" | "tesseract" | "gemini")}
                className="px-2.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium"
              >
                <option value="auto">Auto (Local OCR + Gemini fallback)</option>
                <option value="tesseract">Local Tesseract Only</option>
                <option value="gemini">Gemini Multimodal Only</option>
              </select>
              <label className="cursor-pointer inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold">
                <Upload className="w-3.5 h-3.5" />
                <span>Select Document to Extract</span>
                <input type="file" accept=".csv,.xlsx,.pdf,.png,.jpg,.jpeg,.webp" className="hidden" onChange={handleSmartUpload} />
              </label>
            </div>
          )}
          {importMsg && <div className="text-xs font-semibold text-emerald-700">{importMsg}</div>}
          {importPreview && (
            <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 border border-teal-400 text-xs space-y-1.5">
              <div className="font-bold">{importPreview.filename} ({importPreview.extraction_method || "tabular"})</div>
              <div>
                Valid: {importPreview.valid_count} • Restricted: {importPreview.restricted_count || 0} • Review: {importPreview.review_count || 0} • Errors: {importPreview.error_count}
              </div>
              {importPreview.diagnostics?.blur_detected && (
                <div className="text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                  Blur warning detected (variance {importPreview.diagnostics.blur_variance}) — verify extracted fields carefully.
                </div>
              )}
              <div className="text-[11px] text-slate-500">{importPreview.note}</div>
              {importPreview.valid_rows?.length > 0 && (
                <ul className="max-h-48 overflow-auto divide-y" aria-label="Extracted inventory rows">
                  {importPreview.valid_rows.map((row: {batch_id: string; facility_id: string; medicine_id: string; quantity: number; expiry_date: string; quality_status: string; transferable_safe?: boolean}) =>
                    <li key={row.batch_id} className="py-1 break-words">
                      {row.facility_id} · {row.medicine_id} · {row.batch_id} · {row.quantity} units · {row.expiry_date} · {row.quality_status}
                      {row.transferable_safe === false && " (NON-TRANSFERABLE)"}
                    </li>)}
                </ul>
              )}
              {importPreview.errors?.length > 0 && (
                <ul className="max-h-36 overflow-auto divide-y text-red-700 dark:text-red-300 text-[11px]" aria-label="Import validation flags">
                  {importPreview.errors.slice(0, 10).map((err: {row: number; batch_id: string; disposition?: string; errors: string[]}, i: number) => (
                    <li key={`${err.row}-${i}`} className="py-1 break-words">
                      Row {err.row} ({err.batch_id || "NO-BATCH"}): {err.errors.join("; ")}
                    </li>
                  ))}
                </ul>
              )}
              {importPreview.can_commit && canCommitImport && (
                <button onClick={handleConfirmSmartImport} className="px-3 py-1 rounded bg-teal-700 hover:bg-teal-800 text-white font-semibold">
                  Verify &amp; Commit
                </button>
              )}
              {importPreview.can_commit && !canCommitImport && (
                <div className="text-[11px] font-medium text-amber-700 dark:text-amber-300">
                  Preview only in Demo Sandbox — saving new batches requires an authorized Pharmacist or Admin account.
                </div>
              )}
            </div>
          )}
        </div>

        {/* QR / Barcode Scanner Fallback */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
          <div className="flex items-center gap-2 font-bold text-sm">
            <QrCode className="w-4 h-4 text-teal-600" />
            <span>QR / Batch Identifier Decoder</span>
          </div>
          <input
            aria-label="QR or batch identifier payload"
            value={qrInput}
            onChange={(e) => setQrInput(e.target.value)}
            className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-mono"
          />
          <button
            onClick={handleQrDecode}
            className="px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            Decode Batch Tag
          </button>
          {qrResult && (
            <div className="p-2.5 rounded bg-slate-50 dark:bg-slate-800 text-[11px] font-mono">
              {qrResult.decoded ? `${qrResult.format}: ${qrResult.batch_id} • ${qrResult.medicine_identity} (${qrResult.quantity} u)` : qrResult.note}
            </div>
          )}
        </div>

        {/* Offline IndexedDB Recording */}
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 font-bold text-sm">
              <WifiOff className="w-4 h-4 text-amber-600" />
              <span>Offline Cycle-Count (IndexedDB)</span>
            </span>
            <span className="px-2 py-0.5 rounded-full bg-amber-50 dark:bg-amber-950 text-amber-800 dark:text-amber-300 text-[11px] font-bold">
              {offlineQueue.length} queued
            </span>
          </div>
          <div className="flex gap-2">
            <input
              aria-label="Offline cycle count batch ID"
              value={offBatchId}
              onChange={(e) => setOffBatchId(e.target.value)}
              className="flex-1 px-2.5 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-mono"
            />
            <input
              aria-label="Offline cycle count quantity"
              type="number"
              value={offQty}
              onChange={(e) => setOffQty(Number(e.target.value))}
              className="w-20 px-2.5 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-mono"
            />
          </div>
          <div className="flex gap-2">
            <button disabled={!canEdit} onClick={() => handleQueueOffline().catch(e => setCountError(e.message))} className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold">
              Save Offline
            </button>
            {canEdit && (
              <button
                onClick={() => handleSyncOffline().catch(e => setCountError(e.message))}
                disabled={offlineQueue.length === 0}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold disabled:opacity-50"
              >
                <RefreshCw className="w-3 h-3" />
                <span>Sync to Server</span>
              </button>
            )}
          </div>
          {countError && <p role="alert">{countError}</p>}
          {syncResult?.conflicts?.map((c: {tx_id: string; batch_id: string; reason: string}) => (
            <div key={c.tx_id} className="text-xs">{c.batch_id} · {c.reason}
              <button onClick={async () => {
                await clearOfflineRecords([c.tx_id]);
                setSyncResult(null);
                refreshQueue();
                load();
              }} className="ml-2 underline">Discard this count and recount</button>
            </div>
          ))}
          {syncResult && (
            <div className="text-[11px] text-emerald-700 font-semibold">
              Synced: {syncResult.synced_count} • Conflicts: {syncResult.conflict_count}
            </div>
          )}
        </div>
      </div>

      {data && <>
      {/* TrustStock Scores */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-teal-600" />
            <h2 className="text-base font-bold">Facility TrustStock Scores (Network Avg: {data.network_average_trust_score}/100)</h2>
          </div>
          <span className="text-[11px] text-slate-500">{data.disclaimer}</span>
        </div>
        <div tabIndex={0} role="region" aria-label="Facility TrustStock reliability table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500 rounded-lg">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 uppercase">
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
            <ShieldAlert className="w-4 h-4" />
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
      </>}
    </div>
  );
};
