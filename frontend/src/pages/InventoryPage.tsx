import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, FileSpreadsheet, ShieldX, Upload } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, LoadingPanel, PageHeader, StatusBadge } from "../components/Badges";
import { useFacilitiesAndMedicines } from "../hooks/useAbortableAsync";
import { formatDateIN } from "../utils/format";

interface BatchRow {
  batch_id: string;
  facility_id: string;
  facility_name: string;
  medicine_id: string;
  medicine_name: string;
  formulation: string;
  unit: string;
  quantity: number;
  reserved_quantity: number;
  available_quantity: number;
  received_date: string;
  expiry_date: string;
  days_to_expiry: number;
  quality_status: string;
  last_verified_date: string;
  is_stale: boolean;
  cold_chain_required: boolean;
}

interface ReconData {
  reconciliation_status: string;
  total_batches_checked: number;
  reconciliation_mismatch_count: number;
  stale_batch_count: number;
  stale_threshold_days: number;
  stale_policy: string;
}

interface UploadPreview {
  preview_id: string;
  filename: string;
  total_rows: number;
  valid_count: number;
  error_count: number;
  duplicate_count: number;
  can_commit: boolean;
  valid_rows: Array<Record<string, unknown>>;
  errors: Array<{ row: number; batch_id: string; errors: string[] }>;
  note: string;
}

export const InventoryPage: React.FC = () => {
  const { user } = useAuth();
  const canEdit = user?.role === "admin" || user?.role === "pharmacist";

  const [batches, setBatches] = useState<BatchRow[]>([]);
  const [recon, setRecon] = useState<ReconData | null>(null);
  const [facFilter, setFacFilter] = useState("");
  const [medFilter, setMedFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [preview, setPreview] = useState<UploadPreview | null>(null);
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);
  const [recallTarget, setRecallTarget] = useState<string | null>(null);
  const [recallReason, setRecallReason] = useState("Quality inspection hold");

  const load = useCallback(
    (signal?: AbortSignal) => {
      setLoading(true);
      setError(null);
      const params = new URLSearchParams();
      if (facFilter) params.set("facility_id", facFilter);
      if (medFilter) params.set("medicine_id", medFilter);
      if (statusFilter) params.set("quality_status", statusFilter);

      Promise.all([
        apiFetch<BatchRow[]>(`/api/inventory/batches?${params.toString()}`, { signal }),
        apiFetch<ReconData>("/api/inventory/reconciliation", { signal }),
      ])
        .then(([b, r]) => {
          if (!signal?.aborted) {
            setBatches(b);
            setRecon(r);
          }
        })
        .catch((e) => {
          if (!isAbortError(e)) setError(getErrorMessage(e, "Failed to load inventory ledger"));
        })
        .finally(() => {
          if (!signal?.aborted) setLoading(false);
        });
    },
    [facFilter, medFilter, statusFilter]
  );

  const { facilities, medicines, lookupError } = useFacilitiesAndMedicines(true);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  useEffect(() => {
    if (!recallTarget) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setRecallTarget(null);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [recallTarget]);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadMsg(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch<UploadPreview>("/api/inventory/upload/preview", {
        method: "POST",
        body: fd,
      });
      setPreview(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      e.target.value = "";
    }
  };

  const handleConfirmUpload = async () => {
    if (!preview) return;
    try {
      const res = await apiFetch<{ inserted_batches: number }>("/api/inventory/upload/confirm", {
        method: "POST",
        body: JSON.stringify({ preview_id: preview.preview_id, confirm: true }),
      });
      setUploadMsg(`Committed ${res.inserted_batches} validated batches to ledger.`);
      setPreview(null);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Confirm failed");
    }
  };

  const handleRecall = async () => {
    if (!recallTarget) return;
    try {
      await apiFetch(`/api/inventory/batches/${recallTarget}/recall`, {
        method: "POST",
        body: JSON.stringify({ reason: recallReason }),
      });
      setRecallTarget(null);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Recall failed");
    }
  };

  return (
    <div>
      <PageHeader
        title="Medicine Inventory & Data Quality"
        subtitle="Batch-level FEFO ledger, transaction reconciliation, staleness detection, and validated CSV/Excel import"
        actions={
          canEdit && (
            <label className="cursor-pointer inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-sm font-semibold transition">
              <Upload className="w-4 h-4" />
              <span>Upload CSV / Excel</span>
              <input type="file" accept=".csv,.xlsx" className="hidden" onChange={handleFileUpload} />
            </label>
          )
        }
      />

      {recon && (
        <div className="grid sm:grid-cols-3 gap-4 mb-5">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 flex items-center gap-3">
            <CheckCircle2 className="w-5 h-5 text-emerald-600" />
            <div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Ledger Reconciliation</div>
              <div className="text-sm font-bold text-slate-900 dark:text-white">
                {recon.reconciliation_status} ({recon.total_batches_checked} batches)
              </div>
            </div>
          </div>
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 flex items-center gap-3">
            <AlertCircle className="w-5 h-5 text-amber-600" />
            <div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Stale Verification (&gt;{recon.stale_threshold_days}d)</div>
              <div className="text-sm font-bold text-slate-900 dark:text-white">
                {recon.stale_batch_count} batches ({recon.stale_policy} policy)
              </div>
            </div>
          </div>
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 flex items-center gap-3">
            <FileSpreadsheet className="w-5 h-5 text-teal-700 dark:text-teal-400" />
            <div>
              <div className="text-xs text-slate-500 dark:text-slate-400">Showing Filtered Batches</div>
              <div className="text-sm font-bold text-slate-900 dark:text-white">{batches.length} batches</div>
            </div>
          </div>
        </div>
      )}

      {uploadMsg && (
        <div className="mb-4 p-3 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-xs font-semibold text-emerald-800 dark:text-emerald-300">
          {uploadMsg}
        </div>
      )}

      {preview && (
        <div className="bg-white dark:bg-slate-900 border-2 border-teal-500 rounded-xl p-5 mb-6 shadow-md">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
            <div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">Import Preview: {preview.filename}</h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">{preview.note}</p>
            </div>
            <div className="flex gap-2">
              <button
                onClick={() => setPreview(null)}
                className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold"
              >
                Discard
              </button>
              {preview.can_commit && (
                <button
                  onClick={handleConfirmUpload}
                  className="px-3 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold"
                >
                  Confirm &amp; Commit ({preview.valid_count} rows)
                </button>
              )}
            </div>
          </div>
          <div className="flex gap-4 text-xs mb-3">
            <span className="font-semibold text-emerald-700 dark:text-emerald-400">Valid: {preview.valid_count}</span>
            <span className="font-semibold text-red-700 dark:text-red-400">Errors: {preview.error_count}</span>
            <span className="font-semibold text-amber-700 dark:text-amber-400">Duplicates Rejected: {preview.duplicate_count}</span>
          </div>
          {preview.errors.length > 0 && (
            <div className="max-h-36 overflow-y-auto bg-red-50 dark:bg-red-950/40 rounded-lg p-3 text-xs text-red-800 dark:text-red-300 space-y-1">
              {preview.errors.map((err, i) => (
                <div key={i}>
                  Row {err.row} ({err.batch_id || "no-id"}): {err.errors.join("; ")}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 mb-5 flex flex-wrap gap-3">
        <select
          aria-label="Filter batches by facility"
          value={facFilter}
          onChange={(e) => setFacFilter(e.target.value)}
          className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium"
        >
          <option value="">All Facilities</option>
          {facilities.map((f) => (
            <option key={f.facility_id} value={f.facility_id}>
              {f.facility_id} — {f.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter batches by medicine"
          value={medFilter}
          onChange={(e) => setMedFilter(e.target.value)}
          className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium"
        >
          <option value="">All Medicines</option>
          {medicines.map((m) => (
            <option key={m.medicine_id} value={m.medicine_id}>
              {m.medicine_id} — {m.generic_name} {m.strength}
            </option>
          ))}
        </select>
        <select
          aria-label="Filter batches by quality status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium"
        >
          <option value="">All Quality Statuses</option>
          <option value="usable">Usable</option>
          <option value="quarantined">Quarantined</option>
          <option value="recalled">Recalled</option>
        </select>
      </div>

      {error && <ErrorPanel message={error} onRetry={load} />}
      {loading && <LoadingPanel label="Loading inventory batches..." />}

      {!loading && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl shadow-sm overflow-hidden">
          <div tabIndex={0} role="region" aria-label="Inventory batches table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 uppercase tracking-wider">
                <tr>
                  <th className="py-3 px-4">Batch ID</th>
                  <th className="py-3 px-3">Facility</th>
                  <th className="py-3 px-3">Medicine Identity</th>
                  <th className="py-3 px-3">Qty / Avail</th>
                  <th className="py-3 px-3">Expiry</th>
                  <th className="py-3 px-3">Verified</th>
                  <th className="py-3 px-3">Status</th>
                  {canEdit && <th className="py-3 px-4 text-right">Governance</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {batches.slice(0, 150).map((b) => (
                  <tr key={b.batch_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/60">
                    <td className="py-2.5 px-4 font-mono font-semibold text-slate-900 dark:text-white">{b.batch_id}</td>
                    <td className="py-2.5 px-3">{b.facility_id}</td>
                    <td className="py-2.5 px-3">
                      <div className="font-semibold text-slate-800 dark:text-slate-200">{b.medicine_id}: {b.medicine_name}</div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        {b.formulation} • {b.unit} {b.cold_chain_required ? "• Cold Chain" : ""}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 font-mono">
                      {b.quantity} / <span className="font-bold text-teal-700 dark:text-teal-400">{b.available_quantity}</span>
                      {b.reserved_quantity > 0 && (
                        <span className="text-[11px] text-amber-700 dark:text-amber-400 ml-1">({b.reserved_quantity} res)</span>
                      )}
                    </td>
                    <td className="py-2.5 px-3 font-mono">
                      <span className={b.days_to_expiry <= 14 ? "text-red-700 dark:text-red-400 font-bold" : ""}>
                        {formatDateIN(b.expiry_date)} ({b.days_to_expiry}d)
                      </span>
                    </td>
                    <td className="py-2.5 px-3 font-mono">
                      {formatDateIN(b.last_verified_date)}
                      {b.is_stale && <span className="ml-1 text-amber-700 dark:text-amber-400 font-semibold">(Stale)</span>}
                    </td>
                    <td className="py-2.5 px-3">
                      <StatusBadge status={b.quality_status} />
                    </td>
                    {canEdit && (
                      <td className="py-2.5 px-4 text-right">
                        {b.quality_status === "usable" && (
                          <button
                            onClick={() => setRecallTarget(b.batch_id)}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 text-[11px] font-semibold"
                          >
                            <ShieldX className="w-3 h-3" />
                            <span>Recall</span>
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {(error || lookupError) && <ErrorPanel message={error || lookupError || ""} />}
      {recallTarget && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) setRecallTarget(null);
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="recall-dialog-title"
            className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl max-w-md w-full p-6 shadow-xl"
          >
            <h3 id="recall-dialog-title" className="text-base font-bold text-slate-900 dark:text-white">Recall Batch {recallTarget}</h3>
            <p className="text-xs text-slate-600 dark:text-slate-400 mt-1 mb-4">
              Recalling this batch immediately blocks allocation and cancels any open transfer proposals using it.
            </p>
            <input
              autoFocus
              type="text"
              aria-label="Batch recall reason"
              value={recallReason}
              onChange={(e) => setRecallReason(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm mb-4"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRecallTarget(null)}
                className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleRecall}
                className="px-4 py-2 rounded-lg bg-red-600 hover:bg-red-700 text-white text-xs font-semibold"
              >
                Confirm Recall
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
