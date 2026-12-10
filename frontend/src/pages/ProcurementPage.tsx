import React, { useEffect, useState } from "react";
import { AlertTriangle, ShoppingCart } from "lucide-react";
import { apiFetch } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";
import { formatINR } from "../utils/format";
import type { ProcurementAdvancedResponse } from "../types";

export const ProcurementPage: React.FC = () => {
  const [data, setData] = useState<ProcurementAdvancedResponse | null>(null);
  const [medFilter, setMedFilter] = useState("M001");
  const [budget, setBudget] = useState(150000);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    const params = new URLSearchParams();
    params.set("budget_inr", String(budget));
    if (medFilter) params.set("medicine_id", medFilter);
    apiFetch<ProcurementAdvancedResponse>(`/api/procurement/advanced?${params.toString()}`)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [medFilter, budget]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Procurement & Supplier Intelligence"
        subtitle="Reliability scoring, delay prediction, budget-aware allocation, multi-facility pooling & single-supplier dependency risks (advisory only)"
        actions={
          <div className="flex flex-wrap gap-2 items-center">
            <label htmlFor="procurement-budget-input" className="text-xs font-semibold text-slate-600 dark:text-slate-300">Budget (₹):</label>
            <input
              id="procurement-budget-input"
              type="number"
              value={budget}
              onChange={(e) => setBudget(Number(e.target.value))}
              className="w-28 px-2.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-mono"
            />
            <select
              aria-label="Filter procurement recommendations by medicine"
              value={medFilter}
              onChange={(e) => setMedFilter(e.target.value)}
              className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
            >
              <option value="">All 30 Medicines</option>
              <option value="M001">M001 — Oral Rehydration Salts (Demo)</option>
            </select>
          </div>
        }
      />

      {error && <ErrorPanel message={error} />}
      {loading && <LoadingPanel label="Evaluating suppliers, budgets & collaborative pools..." />}

      {data && !loading && (
        <>
          {/* Supplier Reliability (F033) */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <h2 className="text-sm font-bold">Supplier Reliability &amp; Lead-Time Predictions (F033 &amp; F034)</h2>
              <span className="text-xs font-semibold text-teal-700 dark:text-teal-400">
                Chronological Delay MAE: {data.lead_time_evaluation.chronological_test_mae_days}d (vs nominal {data.lead_time_evaluation.nominal_baseline_mae_days}d)
              </span>
            </div>
            <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-3">
              {data.reliability_scores.map((s) => (
                <div key={s.supplier_id} className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 text-xs">
                  <div className="font-bold">{s.supplier_id}: {s.name}</div>
                  <div className="mt-1">Reliability: <b className="text-teal-700 dark:text-teal-400">{s.reliability_score}/100</b></div>
                  <div className="text-slate-600 dark:text-slate-400">Lead: {s.nominal_lead_days}d &rarr; <b>{s.predicted_lead_days}d</b></div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">On-time: {s.on_time_rate_pct}% • P90 delay: {s.p90_delay_days}d</div>
                </div>
              ))}
            </div>
          </div>

          {/* Budget Summary & Collaborative Pools */}
          <div className="grid sm:grid-cols-3 gap-4">
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 text-xs">
              <div className="text-slate-500 dark:text-slate-400 uppercase font-semibold">Budget Allocated</div>
              <div className="text-xl font-bold text-teal-700 dark:text-teal-400 mt-1">{formatINR(data.budget_allocated_inr)}</div>
              <div className="text-slate-500 dark:text-slate-400 mt-1">Cap: {formatINR(data.budget_inr)} • {data.within_budget_count} within / {data.deferred_over_budget_count} deferred</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 text-xs">
              <div className="text-slate-500 dark:text-slate-400 uppercase font-semibold">Collaborative Pools (F038)</div>
              <div className="text-xl font-bold mt-1">{data.collaborative_pools.length}</div>
              <div className="text-slate-500 dark:text-slate-400 mt-1">Multi-facility consolidated orders</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 text-xs">
              <div className="text-slate-500 dark:text-slate-400 uppercase font-semibold">Dependency Risks (F039)</div>
              <div className="text-xl font-bold text-amber-700 dark:text-amber-400 mt-1">{data.dependency_risks.length}</div>
              <div className="text-slate-500 dark:text-slate-400 mt-1">Medicines with ≤2 eligible suppliers</div>
            </div>
          </div>

          {/* Strategy Recommendations */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
            <div className="flex items-center gap-2 mb-4">
              <ShoppingCart className="w-4 h-4 text-teal-600" />
              <h2 className="text-base font-bold">Strategy Recommendations ({data.total_recommendations})</h2>
            </div>
            <div className="space-y-3">
              {data.recommendations.slice(0, 30).map((r, i) => (
                <div key={i} className="border border-slate-200 dark:border-slate-800 rounded-lg p-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
                    <span className="font-bold text-sm">{r.facility_id} ({r.facility_name}) — {r.medicine_id} ({r.medicine_name})</span>
                    <div className="flex items-center gap-2">
                      {!r.can_arrive_in_time && (
                        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-red-50 border border-red-200 text-red-700 text-[11px] font-semibold">
                          <AlertTriangle className="w-3 h-3" /> Cannot Arrive Before Stockout
                        </span>
                      )}
                      <span className="px-2.5 py-0.5 rounded-full bg-teal-50 dark:bg-teal-950 text-teal-800 dark:text-teal-300 font-bold uppercase text-[11px]">
                        {r.recommended_strategy}
                      </span>
                    </div>
                  </div>
                  <p className="text-slate-600 dark:text-slate-400 mb-2">{r.explanation}</p>
                  <div className="grid sm:grid-cols-3 gap-2 bg-slate-50 dark:bg-slate-800 p-2.5 rounded text-[11px]">
                    <div><b>Proc Only:</b> {r.strategy_comparison.procurement_only.order_qty} u ({formatINR(r.strategy_comparison.procurement_only.estimated_cost_inr)})</div>
                    <div><b>Transfer Only:</b> {r.strategy_comparison.transfer_only.transfer_qty} u ({formatINR(r.strategy_comparison.transfer_only.estimated_cost_inr)})</div>
                    <div><b>Combined:</b> {r.strategy_comparison.combined.transfer_qty} trf + {r.strategy_comparison.combined.order_qty} PO ({formatINR(r.strategy_comparison.combined.estimated_cost_inr)})</div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
