import React, { useEffect, useState } from "react";
import { Scale } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";
import { useFacilitiesAndMedicines } from "../hooks/useAbortableAsync";
import { formatINR } from "../utils/format";

interface PolicyResult {
  policy: string;
  solver_status: string;
  total_need_units: number;
  total_allocated_units: number;
  remaining_unmet_units: number;
  total_transport_cost_inr: number;
  estimated_co2_kg: number;
  co2_disclaimer: string;
  worst_facility_fulfilment_pct: number;
  rural_mean_fulfilment_pct: number | null;
  fairness_score: number;
  per_recipient: Array<{
    facility_id: string;
    facility_name: string;
    area_type: string;
    access_difficulty_score: number;
    need_units: number;
    allocated_units: number;
    post_transfer_fulfilment_pct: number;
  }>;
  transfers: Array<{ from_facility_id: string; to_facility_id: string; quantity: number; transfer_cost_inr: number }>;
}

interface EquityResponse {
  as_of_date: string;
  medicine_id: string;
  policies: Record<string, PolicyResult>;
}

export const EquityPage: React.FC = () => {
  const { medicines, lookupError } = useFacilitiesAndMedicines(false);
  const [medId, setMedId] = useState("M001");
  const [data, setData] = useState<EquityResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    apiFetch<EquityResponse>(`/api/equity/compare?medicine_id=${medId}`, { signal: controller.signal })
      .then((res) => {
        if (!controller.signal.aborted) setData(res);
      })
      .catch((e) => {
        if (!isAbortError(e)) setError(getErrorMessage(e, "Failed to load equity comparison"));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [medId]);

  if (lookupError && !error) {
    setError(lookupError);
  }

  return (
    <div>
      <PageHeader
        title="EquityAI — Multi-Policy Allocation & Fairness Engine"
        subtitle="Side-by-side OR-Tools CP-SAT comparison of Shortage-First, Cost-First, and Equity-First policies under identical safety rules"
        actions={
          <select
            aria-label="Select medicine for equity policy comparison"
            value={medId}
            onChange={(e) => setMedId(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
          >
            {medicines.map((m) => (
              <option key={m.medicine_id} value={m.medicine_id}>
                {m.medicine_id} — {m.generic_name} ({m.strength})
              </option>
            ))}
          </select>
        }
      />

      {error && <ErrorPanel message={error} />}
      {loading && <LoadingPanel label="Solving 3 OR-Tools optimization policies..." />}

      {data && !loading && (
        <div className="space-y-6">
          <div className="grid md:grid-cols-3 gap-5">
            {["shortage_first", "cost_first", "equity_first"].map((key) => {
              const p = data.policies[key];
              if (!p) return null;
              return (
                <div key={key} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
                  <div className="flex items-center justify-between mb-3">
                    <span className="inline-flex items-center gap-1.5 text-sm font-bold uppercase text-teal-700 dark:text-teal-400">
                      <Scale className="w-4 h-4" />
                      {key.replace("_", " ")}
                    </span>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{p.solver_status}</span>
                  </div>
                  <dl className="space-y-2 text-xs">
                    <div className="flex justify-between">
                      <dt className="text-slate-500 dark:text-slate-400">Allocated / Need</dt>
                      <dd className="font-mono font-bold">{p.total_allocated_units} / {p.total_need_units} u</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-500 dark:text-slate-400">Transport Cost</dt>
                      <dd className="font-mono font-semibold">{formatINR(p.total_transport_cost_inr)}</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-500 dark:text-slate-400">Worst-Facility Fulfilment</dt>
                      <dd className="font-mono font-bold text-teal-700 dark:text-teal-400">{p.worst_facility_fulfilment_pct}%</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-500 dark:text-slate-400">Fairness Score</dt>
                      <dd className="font-mono font-bold">{p.fairness_score}%</dd>
                    </div>
                    <div className="flex justify-between">
                      <dt className="text-slate-500 dark:text-slate-400">Estimated Transport CO₂</dt>
                      <dd className="font-mono">{p.estimated_co2_kg} kg</dd>
                    </div>
                  </dl>
                  <div className="mt-4 pt-3 border-t border-slate-100 dark:border-slate-800 text-[11px] text-slate-500 dark:text-slate-400">
                    {p.transfers.length} route(s): {p.transfers.map((t) => `${t.from_facility_id}->${t.to_facility_id} (${t.quantity}u)`).join(", ") || "None"}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
            <h2 className="text-sm font-bold mb-3">Recipient Fairness &amp; Rural Accessibility Breakdown (Equity-First)</h2>
            <div tabIndex={0} role="region" aria-label="Equity fairness comparison table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500 rounded-lg">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase">
                  <tr>
                    <th className="py-2 pr-3">Facility</th>
                    <th className="py-2 px-3">Area</th>
                    <th className="py-2 px-3">Rural Access Score</th>
                    <th className="py-2 px-3">Need</th>
                    <th className="py-2 px-3">Allocated</th>
                    <th className="py-2 pl-3">Post-Transfer Fulfilment</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {(data.policies.equity_first?.per_recipient || []).map((r) => (
                    <tr key={r.facility_id}>
                      <td className="py-2.5 pr-3 font-semibold">{r.facility_id} — {r.facility_name}</td>
                      <td className="py-2.5 px-3 uppercase">{r.area_type}</td>
                      <td className="py-2.5 px-3 font-mono">{r.access_difficulty_score}/100</td>
                      <td className="py-2.5 px-3 font-mono">{r.need_units} u</td>
                      <td className="py-2.5 px-3 font-mono font-bold text-teal-700 dark:text-teal-400">{r.allocated_units} u</td>
                      <td className="py-2.5 pl-3 font-mono">{r.post_transfer_fulfilment_pct}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-3">{data.policies.equity_first?.co2_disclaimer}</p>
          </div>
        </div>
      )}
    </div>
  );
};
