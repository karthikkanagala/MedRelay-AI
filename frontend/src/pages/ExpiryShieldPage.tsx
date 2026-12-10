import React, { useEffect, useState } from "react";
import { Calendar, ShieldAlert } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { apiFetch } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";
import { formatDateIN, formatINR } from "../utils/format";
import type { ExpiryShieldResponse } from "../types";

export const ExpiryShieldPage: React.FC = () => {
  const [params, setParams] = useSearchParams();
  const medicine = params.get("medicine_id");
  const facility = params.get("facility_id");
  const [data, setData] = useState<ExpiryShieldResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<ExpiryShieldResponse>("/api/expiry-shield/advanced?horizon_days=30")
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingPanel label="Simulating FEFO wastage, rescue deadlines & root causes..." />;
  if (error || !data) return <ErrorPanel message={error || "Failed to load ExpiryShield"} />;

  const wpa: NonNullable<ExpiryShieldResponse["waste_prevention_analytics"]> =
    data.waste_prevention_analytics ?? {};

  return (
    <div className="space-y-6">
      <PageHeader
        title="ExpiryShield — Wastage Heatmap, Rescue Calendar & Root Causes"
        subtitle="Batch-level FEFO tracking, latest feasible rescue dates, root-cause diagnostics, and simulated wastage reduction"
      />

      {medicine && <button onClick={() => setParams({})}>Showing matches for {medicine} at {facility} · Clear filter</button>}
      <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
          <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase">Predicted Wastage (30d)</div>
          <div className="text-2xl font-bold text-amber-700 dark:text-amber-400 mt-1">{data.total_predicted_wastage_units.toLocaleString("en-IN")} u</div>
          <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{formatINR(data.total_predicted_wastage_inr)} at risk</div>
        </div>
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
          <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase">Projected rescuable units</div>
          <div className="text-2xl font-bold text-emerald-700 dark:text-emerald-400 mt-1">{(wpa.verified_rescuable_units || 0).toLocaleString("en-IN")} u</div>
          <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{formatINR(wpa.verified_rescuable_inr)} ({wpa.wastage_reduction_pct}% of predicted waste)</div>
        </div>
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
          <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase">At-Risk Batches</div>
          <div className="text-2xl font-bold mt-1">{data.total_at_risk_batches}</div>
          <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{data.ineligible_excluded_count} quarantined/recalled excluded</div>
        </div>
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
          <div className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase">Primary Root Cause</div>
          <div className="text-sm font-bold mt-1">Low Burn / Staggered Batches</div>
          <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Low burn: {data.root_cause_summary?.low_local_burn || 0} • Overstock: {data.root_cause_summary?.over_stocking_vs_demand || 0}
          </div>
        </div>
      </div>

      {/* Rescue Calendar (F028) */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
        <div className="flex items-center gap-2 mb-3">
          <Calendar className="w-4 h-4 text-teal-700 dark:text-teal-400" />
          <h2 className="text-base font-bold">Medicine Rescue Calendar &amp; Root-Cause Diagnosis (F028 &amp; F029)</h2>
        </div>
        <div tabIndex={0} role="region" aria-label="Medicine rescue calendar table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500 rounded-lg">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase">
              <tr>
                <th className="py-2 pr-3">Batch</th>
                <th className="py-2 px-3">Facility / Medicine</th>
                <th className="py-2 px-3">Expiry</th>
                <th className="py-2 px-3">Latest Rescue Date</th>
                <th className="py-2 px-3">Waste (u / ₹)</th>
                <th className="py-2 pl-3">Root Cause</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {(data.rescue_calendar || []).filter((c) => (!medicine || c.medicine_id === medicine) && (!facility || c.facility_id === facility)).slice(0, 20).map((c) => (
                <tr key={c.batch_id} className={c.batch_id === "B-F003-M001-1" ? "bg-amber-50/70 dark:bg-amber-950/30" : ""}>
                  <td className="py-2.5 pr-3 font-mono font-semibold">{c.batch_id}</td>
                  <td className="py-2.5 px-3">{c.facility_id} ({c.facility_name}) • {c.medicine_name}</td>
                  <td className="py-2.5 px-3 font-mono">{formatDateIN(c.expiry_date)}</td>
                  <td className="py-2.5 px-3 font-mono font-bold text-red-700 dark:text-red-400">
                    {formatDateIN(c.latest_feasible_rescue_date)} ({c.days_until_rescue_deadline}d)
                  </td>
                  <td className="py-2.5 px-3 font-mono">{c.predicted_wastage_units} u / {formatINR(c.predicted_wastage_cost_inr)}</td>
                  <td className="py-2.5 pl-3 text-slate-600 dark:text-slate-400">{c.likely_root_cause}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Rescue Matches */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
        <div className="flex items-center gap-2 mb-3">
          <ShieldAlert className="w-4 h-4 text-amber-600" />
          <h2 className="text-base font-bold">Destination-Verified Rescue Matches (F024 &amp; F027)</h2>
        </div>
        <div tabIndex={0} role="region" aria-label="Destination-verified rescue matches table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500 rounded-lg">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase">
              <tr>
                <th className="py-2 pr-3">Source Batch</th>
                <th className="py-2 px-3">Route</th>
                <th className="py-2 px-3">Medicine</th>
                <th className="py-2 px-3">Shelf Life on Arrival</th>
                <th className="py-2 px-3">Verified Rescuable</th>
                <th className="py-2 pl-3">Savings</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.rescue_matches.filter((m) => (!medicine || m.medicine_id === medicine) && (!facility || m.from_facility_id === facility)).slice(0, 20).map((m, i) => (
                <tr key={i}>
                  <td className="py-2 pr-3 font-mono font-semibold">{m.batch_id}</td>
                  <td className="py-2 px-3 font-semibold text-teal-700 dark:text-teal-400">{m.from_facility_id} &rarr; {m.to_facility_id}</td>
                  <td className="py-2 px-3">{m.medicine_name}</td>
                  <td className="py-2 px-3 font-mono">{m.remaining_shelf_life_on_arrival_days}d</td>
                  <td className="py-2 px-3 font-mono font-bold text-emerald-700 dark:text-emerald-400">{m.verified_rescuable_units} u</td>
                  <td className="py-2 pl-3 font-mono">{formatINR(m.potential_savings_inr)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
