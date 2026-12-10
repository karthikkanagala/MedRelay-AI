import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { apiFetch } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";

interface AtlasData {
  history_window: string;
  by_facility: Array<{
    facility_id: string;
    facility_name: string;
    facility_type: string;
    area_type: string;
    access_difficulty_score: number;
    stockout_events: number;
    known_unmet_units: number;
    censored_events: number;
    total_dispensed_units: number;
  }>;
  by_medicine: Array<{
    medicine_id: string;
    medicine_name: string;
    stockout_events: number;
    known_unmet_units: number;
  }>;
}

interface OutcomeData {
  medicine_id: string;
  predicted_14d_unmet_baseline: number;
  simulated_14d_no_action_unmet: number;
  simulated_14d_combined_unmet: number;
  calibration_note: string;
}

export const AtlasPage: React.FC = () => {
  const [atlas, setAtlas] = useState<AtlasData | null>(null);
  const [outcome, setOutcome] = useState<OutcomeData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [outcomeError, setOutcomeError] = useState("");
  const loadAtlas = () => {
    setLoading(true);
    setError(null);
    apiFetch<AtlasData>("/api/atlas/shortages").then(setAtlas)
      .catch(e => setError(e.message)).finally(() => setLoading(false));
  };
  const loadOutcome = () => {
    setOutcomeError("");
    apiFetch<OutcomeData>("/api/impact/outcome-learning?medicine_id=M001").then(setOutcome)
      .catch(e => setOutcomeError(e.message));
  };
  useEffect(() => { loadAtlas(); loadOutcome(); }, []);

  if (loading) return <LoadingPanel label="Aggregating 365-day shortage atlas..." />;
  if (error || !atlas) return <ErrorPanel message={error || "Failed to load Atlas"} onRetry={loadAtlas} />;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Regional Shortage Atlas & Outcome Learning"
        subtitle={`Historical regional shortage frequency (${atlas.history_window}) and forecast-vs-outcome calibration`}
      />

      {outcomeError && <ErrorPanel message={outcomeError} onRetry={loadOutcome} />}
      {outcome && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 grid sm:grid-cols-3 gap-4">
          <div>
            <div className="text-xs text-slate-500 dark:text-slate-400">Monte Carlo Baseline Unmet (M001, 14d)</div>
            <div className="text-xl font-bold">{outcome.predicted_14d_unmet_baseline} u</div>
          </div>
          <div>
            <div className="text-xs text-slate-500 dark:text-slate-400">Simulated No-Action Unmet (14d)</div>
            <div className="text-xl font-bold text-red-600 dark:text-red-400">{outcome.simulated_14d_no_action_unmet} u</div>
          </div>
          <div>
            <div className="text-xs text-slate-500 dark:text-slate-400">Simulated Combined Unmet (14d)</div>
            <div className="text-xl font-bold text-emerald-700 dark:text-emerald-400">{outcome.simulated_14d_combined_unmet} u</div>
          </div>
          <div className="sm:col-span-3 text-xs text-slate-500 dark:text-slate-400">{outcome.calibration_note}</div>
        </div>
      )}

      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
        <h2 className="text-sm font-bold mb-4">Historical Stockout Events by Facility</h2>
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={atlas.by_facility}>
              <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
              <XAxis dataKey="facility_id" tick={{ fontSize: 11 }} />
              <YAxis tick={{ fontSize: 11 }} />
              <Tooltip />
              <Bar dataKey="stockout_events" fill="#0D9488" name="Stockout Events" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div tabIndex={0} role="region" aria-label="Facility shortage history table" className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500">
        <h2 className="text-sm font-bold mb-3">Facility Shortage History &amp; Rural Access</h2>
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase">
            <tr>
              <th className="py-2 pr-3">Facility</th>
              <th className="py-2 px-3">Area / Access</th>
              <th className="py-2 px-3">Stockout Days</th>
              <th className="py-2 px-3">Known Unmet</th>
              <th className="py-2 pl-3">Censored Days</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
            {atlas.by_facility.map((f) => (
              <tr key={f.facility_id}>
                <td className="py-2 pr-3 font-semibold">{f.facility_id} — {f.facility_name}</td>
                <td className="py-2 px-3">{f.area_type} ({f.access_difficulty_score}/100)</td>
                <td className="py-2 px-3 font-mono">{f.stockout_events}</td>
                <td className="py-2 px-3 font-mono">{f.known_unmet_units} u</td>
                <td className="py-2 pl-3 font-mono text-amber-700 dark:text-amber-400">{f.censored_events}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};
