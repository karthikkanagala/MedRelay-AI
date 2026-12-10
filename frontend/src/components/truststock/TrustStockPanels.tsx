import React from "react";
import { QrCode, RefreshCw, Upload, WifiOff } from "lucide-react";
import type { OfflineSyncResponse, QrDecodeResponse, SmartImportPreviewResponse } from "../../types";
import type { OfflineRecord } from "../../utils/offlineStore";

interface SmartImportCardProps {
  canEdit: boolean;
  canCommitImport: boolean;
  ocrMode: "auto" | "tesseract" | "gemini";
  onOcrModeChange: (mode: "auto" | "tesseract" | "gemini") => void;
  onSmartUpload: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onConfirmSmartImport: () => void;
  importMsg: string | null;
  importPreview: SmartImportPreviewResponse | null;
}

export const SmartImportCard: React.FC<SmartImportCardProps> = ({
  canEdit,
  canCommitImport,
  ocrMode,
  onOcrModeChange,
  onSmartUpload,
  onConfirmSmartImport,
  importMsg,
  importPreview,
}) => (
  <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
    <div className="flex items-center gap-2 font-bold text-sm">
      <Upload className="w-4 h-4 text-teal-600" aria-hidden="true" />
      <span>SmartImport (CSV / XLSX / PDF / Register Photo)</span>
    </div>
    <p className="text-xs text-slate-500 dark:text-slate-400">
      Uploaded files are treated as untrusted input (≤5 MB) and require manual verification before saving.
    </p>
    {canEdit && (
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="OCR extraction mode"
          value={ocrMode}
          onChange={(e) => onOcrModeChange(e.target.value as "auto" | "tesseract" | "gemini")}
          className="px-2.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-medium"
        >
          <option value="auto">Auto (Local OCR + Gemini fallback)</option>
          <option value="tesseract">Local Tesseract Only</option>
          <option value="gemini">Gemini Multimodal Only</option>
        </select>
        <label className="cursor-pointer inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold focus-within:ring-2 focus-within:ring-teal-500">
          <Upload className="w-3.5 h-3.5" aria-hidden="true" />
          <span>Select Document to Extract</span>
          <input type="file" accept=".csv,.xlsx,.pdf,.png,.jpg,.jpeg,.webp" className="sr-only" onChange={onSmartUpload} />
        </label>
      </div>
    )}
    {importMsg && <div role="status" className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">{importMsg}</div>}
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
        <div className="text-[11px] text-slate-500 dark:text-slate-400">{importPreview.note}</div>
        {importPreview.valid_rows?.length > 0 && (
          <ul className="max-h-48 overflow-auto divide-y" aria-label="Extracted inventory rows">
            {importPreview.valid_rows.map((row) => (
              <li key={row.batch_id} className="py-1 break-words">
                {row.facility_id} · {row.medicine_id} · {row.batch_id} · {row.quantity} units · {row.expiry_date} · {row.quality_status}
                {row.transferable_safe === false && " (NON-TRANSFERABLE)"}
              </li>
            ))}
          </ul>
        )}
        {importPreview.errors?.length > 0 && (
          <ul className="max-h-36 overflow-auto divide-y text-red-700 dark:text-red-300 text-[11px]" aria-label="Import validation flags">
            {importPreview.errors.slice(0, 10).map((err, i) => (
              <li key={`${err.row}-${i}`} className="py-1 break-words">
                Row {err.row} ({err.batch_id || "NO-BATCH"}): {err.errors.join("; ")}
              </li>
            ))}
          </ul>
        )}
        {importPreview.can_commit && canCommitImport && (
          <button type="button" onClick={onConfirmSmartImport} className="px-3 py-1 rounded bg-teal-700 hover:bg-teal-800 text-white font-semibold">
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
);

interface QrDecoderCardProps {
  qrInput: string;
  onQrInputChange: (val: string) => void;
  onDecode: () => void;
  qrResult: QrDecodeResponse | null;
}

export const QrDecoderCard: React.FC<QrDecoderCardProps> = ({ qrInput, onQrInputChange, onDecode, qrResult }) => (
  <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
    <div className="flex items-center gap-2 font-bold text-sm">
      <QrCode className="w-4 h-4 text-teal-600" aria-hidden="true" />
      <span>QR / Batch Identifier Decoder</span>
    </div>
    <input
      aria-label="QR or batch identifier payload"
      value={qrInput}
      onChange={(e) => onQrInputChange(e.target.value)}
      className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-mono"
    />
    <button
      type="button"
      onClick={onDecode}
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
);

interface OfflineSyncCardProps {
  canEdit: boolean;
  offlineQueue: OfflineRecord[];
  offBatchId: string;
  onOffBatchIdChange: (v: string) => void;
  offQty: number;
  onOffQtyChange: (v: number) => void;
  onQueueOffline: () => void;
  onSyncOffline: () => void;
  onDiscardConflict: (txId: string) => void;
  countError: string;
  syncResult: OfflineSyncResponse | null;
}

export const OfflineSyncCard: React.FC<OfflineSyncCardProps> = ({
  canEdit,
  offlineQueue,
  offBatchId,
  onOffBatchIdChange,
  offQty,
  onOffQtyChange,
  onQueueOffline,
  onSyncOffline,
  onDiscardConflict,
  countError,
  syncResult,
}) => (
  <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
    <div className="flex items-center justify-between">
      <span className="flex items-center gap-2 font-bold text-sm">
        <WifiOff className="w-4 h-4 text-amber-600" aria-hidden="true" />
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
        onChange={(e) => onOffBatchIdChange(e.target.value)}
        className="flex-1 px-2.5 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-mono"
      />
      <input
        aria-label="Offline cycle count quantity"
        type="number"
        value={offQty}
        onChange={(e) => onOffQtyChange(Number(e.target.value))}
        className="w-20 px-2.5 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-mono"
      />
    </div>
    <div className="flex gap-2">
      <button type="button" disabled={!canEdit} onClick={onQueueOffline} className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold disabled:opacity-50">
        Save Offline
      </button>
      {canEdit && (
        <button
          type="button"
          onClick={onSyncOffline}
          disabled={offlineQueue.length === 0}
          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold disabled:opacity-50"
        >
          <RefreshCw className="w-3 h-3" aria-hidden="true" />
          <span>Sync to Server</span>
        </button>
      )}
    </div>
    {countError && (
      <p role="alert" className="text-xs font-semibold text-red-700 dark:text-red-300">
        {countError}
      </p>
    )}
    {syncResult?.conflicts?.map((c) => (
      <div key={c.tx_id} className="text-xs text-red-700 dark:text-red-300">
        {c.batch_id} · {c.reason}
        <button type="button" onClick={() => onDiscardConflict(c.tx_id)} className="ml-2 underline font-semibold">
          Discard this count and recount
        </button>
      </div>
    ))}
    {syncResult && (
      <div role="status" className="text-[11px] text-emerald-700 dark:text-emerald-300 font-semibold">
        Synced: {syncResult.synced_count} • Conflicts: {syncResult.conflict_count}
      </div>
    )}
  </div>
);
