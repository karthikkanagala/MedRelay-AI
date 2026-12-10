import React, { useCallback, useEffect, useState } from "react";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Legend } from "recharts";
import { FlaskConical, Play, ShieldCheck } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";
import { useFacilitiesAndMedicines } from "../hooks/useAbortableAsync";
import { formatINR } from "../utils/format";
import type { CrisisSimulationResponse, ScenarioPreset } from "../types";

export const CrisisTwinPage: React.FC = () => {
  const [scenarios, setScenarios] = useState<ScenarioPreset[]>([]);
  const { medicines } = useFacilitiesAndMedicines(false);
  const [scenarioId, setScenarioId] = useState<string>("SC02");
  const [medId, setMedId] = useState<string>("M001");
  const [delayDays, setDelayDays] = useState<number>(5);
  const [demandSurge, setDemandSurge] = useState<number>(0);
  const [closedRoute, setClosedRoute] = useState<string>("");
  const [recalledBatch, setRecalledBatch] = useState<string>("");
  const [horizon, setHorizon] = useState<number>(30);
  const [sim, setSim] = useState<CrisisSimulationResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<ScenarioPreset[]>("/api/scenarios", { signal: controller.signal })
      .then((s) => {
        if (!controller.signal.aborted) setScenarios(s);
      })
      .catch((e) => {
        if (!isAbortError(e)) setError((prev) => prev || getErrorMessage(e, "Failed to load scenario presets"));
      });
    return () => controller.abort();
  }, []);

  const executeSimulation = useCallback(
    async (opts: {
      scenarioId: string;
      medId: string;
      horizon: number;
      delayDays: number;
      demandSurge: number;
      closedRoute: string;
      recalledBatch: string;
    }) => {
      setLoading(true);
      setError(null);
      try {
        const res = await apiFetch<CrisisSimulationResponse>("/api/simulations/run", {
          method: "POST",
          body: JSON.stringify({
            scenario_id: opts.scenarioId || null,
            medicine_id: opts.medId || null,
            horizon_days: opts.horizon,
            supplier_delay_days: opts.delayDays,
            demand_increase_pct: opts.demandSurge,
            closed_route_id: opts.closedRoute || null,
            recalled_batch_id: opts.recalledBatch || null,
            seed: 20261208,
          }),
        });
        setSim(res);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Simulation failed");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  const runSim = () =>
    executeSimulation({
      scenarioId,
      medId,
      horizon,
      delayDays,
      demandSurge,
      closedRoute,
      recalledBatch,
    });

  useEffect(() => {
    void executeSimulation({
      scenarioId: "SC02",
      medId: "M001",
      horizon: 30,
      delayDays: 5,
      demandSurge: 0,
      closedRoute: "",
      recalledBatch: "",
    });
  }, [executeSimulation]);

  const chartData = sim
    ? sim.strategies.no_action.daily_timeline.map((pt, idx) => ({
        date: pt.date,
        no_action_unmet: pt.unmet_units,
        nearest_unmet: sim.strategies.nearest_donor?.daily_timeline[idx]?.unmet_units ?? 0,
        combined_unmet: sim.strategies.combined.daily_timeline[idx]?.unmet_units ?? 0,
      }))
    : [];

  return (
    <div className="space-y-6">
      <PageHeader
        title="CrisisTwin Emergency War Room"
        subtitle="Two-panel isolated Andhra Pradesh disaster simulator comparing 6 strategies (including Nearest-Donor & Equity-Combined) with identical random seeds"
      />

      <div className="grid lg:grid-cols-12 gap-6">
        {/* Left Panel: Scenario Controls */}
        <div className="lg:col-span-4 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 flex flex-col">
          <h2 className="text-sm font-bold mb-4">Emergency Scenario Controls</h2>
          <div className="space-y-3 text-xs flex-1 flex flex-col">
            <div>
              <label htmlFor="ct-scenario" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Preset Scenario</label>
              <select
                id="ct-scenario"
                value={scenarioId}
                onChange={(e) => {
                  const sid = e.target.value;
                  setScenarioId(sid);
                  const found = scenarios.find((x) => x.scenario_id === sid);
                  if (found) {
                    setDelayDays(found.supplier_delay_days);
                    setDemandSurge(found.demand_increase_pct);
                    setClosedRoute(found.scenario_type === "route_closure" || found.scenario_type === "combined" ? found.affected_entity_id || "" : "");
                    setRecalledBatch(found.scenario_type === "batch_recall" ? found.affected_entity_id || "" : "");
                  }
                }}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-semibold"
              >
                <option value="">Custom Multi-Shock</option>
                {scenarios.map((s) => (
                  <option key={s.scenario_id} value={s.scenario_id}>{s.scenario_id}: {s.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="ct-medicine" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Medicine Scope</label>
              <select id="ct-medicine" value={medId} onChange={(e) => setMedId(e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-semibold">
                <option value="">All 30 Medicines</option>
                {medicines.map((m) => (
                  <option key={m.medicine_id} value={m.medicine_id}>{m.medicine_id} — {m.generic_name}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor="ct-delay" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Delay (Days)</label>
                <input id="ct-delay" type="number" min={0} max={30} value={delayDays} onChange={(e) => setDelayDays(Number(e.target.value))} className="w-full px-2.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
              </div>
              <div>
                <label htmlFor="ct-surge" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Demand Surge (%)</label>
                <input id="ct-surge" type="number" min={0} max={200} value={demandSurge} onChange={(e) => setDemandSurge(Number(e.target.value))} className="w-full px-2.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
              </div>
            </div>
            <div>
              <label htmlFor="ct-closed-route" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Closed Route ID (Flood / Cyclone)</label>
              <input id="ct-closed-route" value={closedRoute} placeholder="e.g. R-F003-F001" onChange={(e) => setClosedRoute(e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
            </div>
            <div>
              <label htmlFor="ct-recalled-batch" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Recalled Batch ID</label>
              <input id="ct-recalled-batch" value={recalledBatch} placeholder="e.g. B-F003-M001-1" onChange={(e) => setRecalledBatch(e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
            </div>
            <div>
              <label htmlFor="ct-horizon" className="block font-semibold text-slate-600 dark:text-slate-300 mb-1">Simulation Horizon (Days)</label>
              <input id="ct-horizon" type="number" min={7} max={90} value={horizon} onChange={(e) => setHorizon(Number(e.target.value))} className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
            </div>
            <div className="pt-1 mt-auto">
              <button onClick={runSim} disabled={loading} className="w-full py-2.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white font-semibold inline-flex items-center justify-center gap-2">
                <Play className="w-4 h-4" />
                <span>{loading ? "Simulating..." : "Run Isolated Stress Test"}</span>
              </button>
            </div>
          </div>
        </div>

        {/* Right Panel: Strategy & Resilience Outcomes */}
        <div className="lg:col-span-8 flex flex-col gap-5">
          {error && <ErrorPanel message={error} />}
          {loading && <LoadingPanel label="Running 6-strategy CrisisTwin comparison..." />}

          {sim && !loading && (
            <>
              <div className="grid sm:grid-cols-3 gap-4">
                <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-500 dark:text-slate-400 font-semibold">Network Resilience Score (F049)</div>
                  <div className="text-2xl font-bold text-teal-700 dark:text-teal-400 mt-1">{sim.impact_summary.network_resilience_score}/100</div>
                  <div className="text-[10px] text-slate-500 dark:text-slate-400 mt-1">Not an externally validated clinical rating</div>
                </div>
                <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-500 dark:text-slate-400 font-semibold">Availability Improvement</div>
                  <div className="text-2xl font-bold mt-1">{sim.impact_summary.availability_index_before_pct}% &rarr; {sim.impact_summary.availability_index_after_pct}%</div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1">{sim.impact_summary.unmet_units_reduced} unmet units prevented</div>
                </div>
                <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-500 dark:text-slate-400 font-semibold">Isolation &amp; Donor Safety</div>
                  <div className="text-lg font-bold text-emerald-700 dark:text-emerald-400 mt-1 flex items-center gap-1.5">
                    <ShieldCheck className="w-5 h-5" />
                    <span>{sim.impact_summary.donor_safety_violations} violations</span>
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400 mt-1 font-mono">{sim.run_id} • seed {sim.seed}</div>
                </div>
              </div>

              <div tabIndex={0} role="region" aria-label="CrisisTwin strategy comparison table" className="flex-1 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500">
                <h2 className="text-sm font-bold mb-3 flex items-center gap-2">
                  <FlaskConical className="w-4 h-4 text-teal-600" />
                  6-Strategy Baseline &amp; Intervention Matrix
                </h2>
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase">
                    <tr>
                      <th className="py-2 pr-3">Strategy</th>
                      <th className="py-2 px-2">Fulfilment</th>
                      <th className="py-2 px-2">Unmet</th>
                      <th className="py-2 px-2">Stockout d</th>
                      <th className="py-2 px-2">Expired</th>
                      <th className="py-2 px-2">Rescued</th>
                      <th className="py-2 pl-2">Total Cost</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {Object.values(sim.strategies).map((st) => (
                      <tr key={st.strategy} className={st.strategy === "combined" || st.strategy === "equity_combined" ? "bg-emerald-50/40 dark:bg-emerald-950/20 font-semibold" : ""}>
                        <td className="py-2 pr-3 uppercase font-bold">{st.strategy.replace("_", " ")}</td>
                        <td className="py-2 px-2 font-mono">{st.demand_fulfilment_rate_pct}%</td>
                        <td className="py-2 px-2 font-mono text-red-600 dark:text-red-400">{st.unmet_medicine_units}</td>
                        <td className="py-2 px-2 font-mono">{st.stockout_facility_medicine_days}</td>
                        <td className="py-2 px-2 font-mono">{st.expired_medicine_units}</td>
                        <td className="py-2 px-2 font-mono text-emerald-700 dark:text-emerald-400">{st.medicine_units_rescued}</td>
                        <td className="py-2 pl-2 font-mono">{formatINR(st.total_cost_inr)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      </div>

      {sim && !loading && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
          <h2 className="text-sm font-bold mb-3">Daily Unmet Demand Comparison</h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="date" tick={{ fontSize: 10 }} minTickGap={16} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Line type="monotone" dataKey="no_action_unmet" stroke="#DC2626" strokeWidth={2} name="No Action" />
                <Line type="monotone" dataKey="nearest_unmet" stroke="#D97706" strokeWidth={1.8} name="Nearest Donor" />
                <Line type="monotone" dataKey="combined_unmet" stroke="#0D9488" strokeWidth={2.5} name="Combined" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
};
