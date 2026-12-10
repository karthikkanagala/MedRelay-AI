import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Download } from "lucide-react";
import { apiFetch, getErrorMessage, getStoredToken, isAbortError } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";
import { formatINR } from "../utils/format";
import type { ImpactAnalyticsResponse } from "../types";

export const ImpactPage: React.FC = () => {
  const [scope, setScope] = useState<string>("M001");
  const [data, setData] = useState<ImpactAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    const q = scope ? `?medicine_id=${scope}` : "";
    apiFetch<ImpactAnalyticsResponse>(`/api/impact/analytics${q}`, { signal: controller.signal })
      .then((res) => {
        if (!controller.signal.aborted) setData(res);
      })
      .catch((e) => {
        if (!isAbortError(e)) setError(getErrorMessage(e, "Failed to load impact analytics"));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [scope]);

  const downloadReport = async (fmt: "pdf" | "csv") => {
    setError(null);
    try {
      const token = getStoredToken();
      const base = import.meta.env.VITE_API_BASE_URL || "";
      const q = scope ? `?medicine_id=${scope}` : "";
      const res = await fetch(`${base}/api/impact/export/${fmt}${q}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) {
        throw new Error(`Export failed (${res.status})`);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `medrelay-impact-${scope || "network"}.${fmt}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(getErrorMessage(e, `Unable to download ${fmt.toUpperCase()} report`));
    }
  };

  const costData = data
    ? Object.entries(data.strategies).map(([name, s]) => ({
        strategy: name.replace("_", " ").toUpperCase(),
        Procurement: s.procurement_cost_inr ?? 0,
        Transport: s.transportation_cost_inr ?? 0,
        ExpiryLoss: s.expiry_loss_inr ?? 0,
      }))
    : [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="ImpactProof & Financial Savings Analytics"
        subtitle="Before-and-after availability index, cost of inaction, resilience score, and verified PDF/CSV report downloads"
        actions={
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Select medicine scope for impact analytics"
              value={scope}
              onChange={(e) => setScope(e.target.value)}
              className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
            >
              <option value="M001">M001 — Oral Rehydration Salts (Demo)</option>
              <option value="">All 30 Medicines (Network-Wide)</option>
            </select>
            <button onClick={() => downloadReport("pdf")} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold">
              <Download className="w-3.5 h-3.5" />
              <span>Export PDF</span>
            </button>
            <button onClick={() => downloadReport("csv")} className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold">
              <Download className="w-3.5 h-3.5" />
              <span>Export CSV</span>
            </button>
          </div>
        }
      />

      {error && <ErrorPanel message={error} />}
      {loading && <LoadingPanel label="Computing ImpactProof & Cost of Inaction..." />}

      {data && !loading && (
        <>
          <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
              <div className="text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Availability Index</div>
              <div className="text-2xl font-bold text-teal-700 dark:text-teal-400 mt-1">
                {data.impact_summary.availability_index_before_pct}% &rarr; {data.impact_summary.availability_index_after_pct}%
              </div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{data.impact_summary.unmet_units_reduced} unmet units reduced</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
              <div className="text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Stockout Days Prevented</div>
              <div className="text-2xl font-bold mt-1">{data.impact_summary.stockout_days_prevented}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">Network resilience: {data.impact_summary.network_resilience_score}/100</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
              <div className="text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Expiry Rescued</div>
              <div className="text-2xl font-bold text-emerald-700 dark:text-emerald-400 mt-1">{data.impact_summary.medicine_units_rescued} u</div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">Inaction expiry loss: {formatINR(data.impact_summary.cost_of_inaction_expiry_inr)}</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
              <div className="text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Executed Transfers</div>
              <div className="text-2xl font-bold mt-1">{data.executed_units_transferred} u</div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">Donor safety violations: {data.impact_summary.donor_safety_violations}</div>
            </div>
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
            <h2 className="text-sm font-bold mb-4">Simulated Strategy Cost Breakdown (30-Day Horizon, ₹ INR)</h2>
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={costData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="strategy" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="Procurement" fill="#0B192C" />
                  <Bar dataKey="Transport" fill="#0D9488" />
                  <Bar dataKey="ExpiryLoss" fill="#D97706" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="bg-slate-100 dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 text-xs text-slate-600 dark:text-slate-400">
            {data.impact_summary.disclaimer} {data.impact_summary.resilience_disclaimer}
          </div>
        </>
      )}
    </div>
  );
};
