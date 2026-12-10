import React from "react";

export const SeverityBadge: React.FC<{ severity: string }> = ({ severity }) => {
  const s = severity.toUpperCase();
  const styles =
    s === "CRITICAL"
      ? "bg-red-50 text-red-700 border-red-200 dark:bg-red-950/60 dark:text-red-300 dark:border-red-800"
      : s === "HIGH"
      ? "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800"
      : s === "MEDIUM"
      ? "bg-yellow-50 text-yellow-700 border-yellow-200 dark:bg-yellow-950/60 dark:text-yellow-300 dark:border-yellow-800"
      : "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800";
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${styles}`}>
      {s}
    </span>
  );
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const s = status.toUpperCase();
  const styles =
    s === "RECEIVED" || s === "USABLE" || s === "RECONCILED" || s === "HIGH_TRUST"
      ? "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800"
      : s === "IN_TRANSIT" || s === "RESERVED" || s === "APPROVED"
      ? "bg-teal-50 text-teal-700 border-teal-200 dark:bg-teal-950/60 dark:text-teal-300 dark:border-teal-800"
      : s === "PROPOSED" || s === "QUARANTINED" || s === "MODERATE_TRUST"
      ? "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800"
      : "bg-red-50 text-red-700 border-red-200 dark:bg-red-950/60 dark:text-red-300 dark:border-red-800";
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold border ${styles}`}>
      {s}
    </span>
  );
};

export const PageHeader: React.FC<{
  title: string;
  subtitle: string;
  actions?: React.ReactNode;
}> = ({ title, subtitle, actions }) => (
  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 mb-6">
    <div>
      <h1 className="text-2xl font-bold text-slate-900 dark:text-white tracking-tight">{title}</h1>
      <p className="text-sm text-slate-500 dark:text-slate-400 mt-0.5">{subtitle}</p>
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
  </div>
);

export const LoadingPanel: React.FC<{ label?: string }> = ({ label = "Loading MedRelay intelligence..." }) => (
  <div role="status" aria-live="polite" className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-10 text-center">
    <div aria-hidden="true" className="inline-block w-7 h-7 border-2 border-teal-600 border-t-transparent rounded-full animate-spin mb-3" />
    <p className="text-sm text-slate-600 dark:text-slate-300 font-medium">{label}</p>
  </div>
);

export const ErrorPanel: React.FC<{ message: string; onRetry?: () => void }> = ({ message, onRetry }) => (
  <div role="alert" aria-live="assertive" className="bg-red-50 dark:bg-red-950/40 border border-red-200 dark:border-red-800 rounded-xl p-5 flex items-center justify-between gap-4">
    <div>
      <p className="text-sm font-semibold text-red-800 dark:text-red-300">Action Error</p>
      <p className="text-xs text-red-700 dark:text-red-400 mt-0.5">{message}</p>
    </div>
    {onRetry && (
      <button
        type="button"
        onClick={onRetry}
        className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-red-600 text-white hover:bg-red-700 transition"
      >
        Retry
      </button>
    )}
  </div>
);
