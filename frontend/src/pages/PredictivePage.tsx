import React, { useEffect, useState } from "react";
import {
  Area,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  CartesianGrid,
  BarChart,
  Bar,
} from "recharts";
import { apiFetch } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, LoadingPanel, PageHeader, SeverityBadge } from "../components/Badges";
import { formatDateIN } from "../utils/format";
import type {
  CensoredEstimationResponse,
  Facility,
  ForecastExplainResponse,
  ForecastSeriesResponse,
  Medicine,
  ModelEvaluationResponse,
  ModelMonitoringResponse,
  RiskHeatmapResponse,
  SafeRetrainResponse,
  SeasonalAnalysisResponse,
} from "../types";

type PredictiveTab = "forecast" | "heatmap" | "seasonal" | "censored" | "monitoring";

export const PredictivePage: React.FC = () => {
  const { user } = useAuth();
  const [tab, setTab] = useState<PredictiveTab>("forecast");
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [fid, setFid] = useState("F001");
  const [mid, setMid] = useState("M001");
  const [evalData, setEvalData] = useState<ModelEvaluationResponse | null>(null);
  const [seriesData, setSeriesData] = useState<ForecastSeriesResponse | null>(null);
  const [explainData, setExplainData] = useState<ForecastExplainResponse | null>(null);
  const [heatmapData, setHeatmapData] = useState<RiskHeatmapResponse | null>(null);
  const [seasonalData, setSeasonalData] = useState<SeasonalAnalysisResponse | null>(null);
  const [censoredData, setCensoredData] = useState<CensoredEstimationResponse | null>(null);
  const [monitorData, setMonitorData] = useState<ModelMonitoringResponse | null>(null);
  const [retrainMsg, setRetrainMsg] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      apiFetch<Facility[]>("/api/facilities"),
      apiFetch<Medicine[]>("/api/medicines"),
      apiFetch<ModelEvaluationResponse>("/api/forecasts/model-evaluation"),
    ])
      .then(([f, m, ev]) => {
        setFacilities(f);
        setMedicines(m);
        setEvalData(ev);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    setLoading(true);
    setError(null);
    if (tab === "forecast") {
      Promise.all([
        apiFetch<ForecastSeriesResponse>(`/api/forecasts/series?facility_id=${fid}&medicine_id=${mid}&days_back=45`),
        apiFetch<ForecastExplainResponse>(`/api/forecasts/explain?facility_id=${fid}&medicine_id=${mid}`),
      ])
        .then(([s, ex]) => {
          setSeriesData(s);
          setExplainData(ex);
        })
        .catch((e) => setError(e.message))
        .finally(() => setLoading(false));
    } else if (tab === "heatmap") {
      apiFetch<RiskHeatmapResponse>("/api/forecasts/heatmap").then(setHeatmapData).catch((e) => setError(e.message)).finally(() => setLoading(false));
    } else if (tab === "seasonal") {
      apiFetch<SeasonalAnalysisResponse>(`/api/forecasts/seasonal?medicine_id=${mid}`).then(setSeasonalData).catch((e) => setError(e.message)).finally(() => setLoading(false));
    } else if (tab === "censored") {
      apiFetch<CensoredEstimationResponse>("/api/forecasts/censored-estimation?limit=45").then(setCensoredData).catch((e) => setError(e.message)).finally(() => setLoading(false));
    } else {
      apiFetch<ModelMonitoringResponse>("/api/models/monitoring").then(setMonitorData).catch((e) => setError(e.message)).finally(() => setLoading(false));
    }
  }, [tab, fid, mid]);

  const handleSafeRetrain = async () => {
    setRetrainMsg(null);
    const res = await apiFetch<SafeRetrainResponse>("/api/models/safe-retrain", { method: "POST" });
    setRetrainMsg(`${res.accepted ? "Accepted" : "Kept Existing"}: ${res.reason} (Val MAE: ${res.candidate_val_mae})`);
    apiFetch<ModelMonitoringResponse>("/api/models/monitoring").then(setMonitorData).catch(() => {});
  };

  return (
    <div>
      <PageHeader
        title="Predictive Intelligence, Heatmaps & Monitoring"
        subtitle="Chronological forecasting, feature attribution, 15x30 risk heatmap, seasonal diagnostics, censored demand estimation & safe retrain gate"
        actions={
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Select facility for forecast"
              value={fid}
              onChange={(e) => setFid(e.target.value)}
              className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
            >
              {facilities.map((f) => (
                <option key={f.facility_id} value={f.facility_id}>
                  {f.facility_id} — {f.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Select medicine for forecast"
              value={mid}
              onChange={(e) => setMid(e.target.value)}
              className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
            >
              {medicines.map((m) => (
                <option key={m.medicine_id} value={m.medicine_id}>
                  {m.medicine_id} — {m.generic_name} {m.strength}
                </option>
              ))}
            </select>
          </div>
        }
      />

      <div className="flex flex-wrap gap-2 mb-5">
        {([
          { id: "forecast", label: "Forecast & Feature Attribution" },
          { id: "heatmap", label: "Risk Heatmap (15×30)" },
          { id: "seasonal", label: "Seasonal Demand (F006)" },
          { id: "censored", label: "Censored Demand (F008)" },
          { id: "monitoring", label: "Model Monitoring (F080)" },
        ] as Array<{ id: PredictiveTab; label: string }>).map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold border transition ${
              tab === t.id
                ? "bg-teal-700 text-white border-teal-700"
                : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-teal-600"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {error && <ErrorPanel message={error} />}
      {loading && <LoadingPanel label="Computing predictive analytics..." />}

      {!loading && tab === "forecast" && seriesData && (
        <div className="space-y-6">
          {seriesData.alert && (
            <div className="grid lg:grid-cols-3 gap-5">
              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
                <div className="flex items-center justify-between mb-3">
                  <span className="text-xs font-bold uppercase text-slate-500">Stockout Risk</span>
                  <SeverityBadge severity={seriesData.alert.severity} />
                </div>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div>
                    <div className="text-slate-500">14d Probability</div>
                    <div className="text-xl font-bold">{Math.round(seriesData.alert.stockout_probability_14d * 100)}%</div>
                  </div>
                  <div>
                    <div className="text-slate-500">Countdown</div>
                    <div className="text-xl font-bold">{seriesData.alert.days_remaining.toFixed(1)}d</div>
                  </div>
                  <div>
                    <div className="text-slate-500">Usable / Reserve</div>
                    <div className="font-mono font-semibold">{seriesData.alert.usable_stock} / {seriesData.alert.reserve_qty}</div>
                  </div>
                  <div>
                    <div className="text-slate-500">Shortage Date</div>
                    <div className="font-mono font-semibold">{formatDateIN(seriesData.alert.expected_shortage_date)}</div>
                  </div>
                </div>
              </div>

              <div className="lg:col-span-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
                <h2 className="text-sm font-bold mb-2">RootLens Contributing Factors</h2>
                <ul className="list-disc pl-5 text-xs space-y-1 text-slate-700 dark:text-slate-300">
                  {seriesData.alert.root_lens.contributing_factors.map((f: string, i: number) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
                <p className="text-[11px] text-slate-500 mt-3">{seriesData.alert.root_lens.note}</p>
              </div>
            </div>
          )}

          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
            <h2 className="text-sm font-bold mb-4">Historical Requested Demand vs 14-Day Forecast ({fid} / {mid})</h2>
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={seriesData.series}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="date" tick={{ fontSize: 10 }} minTickGap={24} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Area type="monotone" dataKey="forecast_high" stroke="none" fill="#CCFBF1" name="Upper 90% CI" />
                  <Line type="monotone" dataKey="requested_qty" stroke="#0B192C" strokeWidth={2} dot={false} name="Actual Demand" />
                  <Line type="monotone" dataKey="forecast_mean" stroke="#0D9488" strokeWidth={2.5} dot={false} name="Forecast Mean" />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>

          {explainData && (
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
              <h2 className="text-sm font-bold mb-2">XGBoost Feature Attribution &amp; Sensitivity (F055)</h2>
              <p className="text-[11px] text-amber-700 dark:text-amber-400 mb-3">{explainData.causality_disclaimer}</p>
              <div className="grid sm:grid-cols-4 gap-3 text-xs">
                {explainData.top_global_features.map((g) => (
                  <div key={g.feature} className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700">
                    <div className="font-mono font-bold text-teal-700 dark:text-teal-400">{g.feature}</div>
                    <div className="mt-1">Importance: {(g.global_importance * 100).toFixed(1)}%</div>
                    <div className="text-slate-500">Current: {g.current_value}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {evalData && (
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 overflow-x-auto">
              <h2 className="text-sm font-bold mb-3">Chronological Model Validation (255d Train / 55d Val / 55d Test)</h2>
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 pr-3">Model</th>
                    <th className="py-2 px-3">Val MAE</th>
                    <th className="py-2 px-3">Val WAPE</th>
                    <th className="py-2 px-3">Test MAE</th>
                    <th className="py-2 pl-3">Test WAPE</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {Object.entries(evalData.metrics).map(([name, m]) => (
                    <tr key={name} className={name === evalData.best_model_name ? "bg-teal-50/40 dark:bg-teal-950/30 font-semibold" : ""}>
                      <td className="py-2 pr-3 font-mono">{name}</td>
                      <td className="py-2 px-3 font-mono">{m.val_mae}</td>
                      <td className="py-2 px-3 font-mono">{(m.val_wape * 100).toFixed(2)}%</td>
                      <td className="py-2 px-3 font-mono">{m.test_mae}</td>
                      <td className="py-2 pl-3 font-mono">{(m.test_wape * 100).toFixed(2)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {!loading && tab === "heatmap" && heatmapData && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 overflow-x-auto">
          <h2 className="text-sm font-bold mb-3">15 Facilities × 30 Medicines Predictive Shortage Risk Heatmap (F009)</h2>
          <table className="text-[10px] border-collapse">
            <thead>
              <tr>
                <th className="p-1.5 text-left sticky left-0 bg-white dark:bg-slate-900">Facility</th>
                {heatmapData.medicines.map((m) => (
                  <th key={m.medicine_id} className="p-1 font-mono" title={`${m.generic_name} ${m.strength}`}>
                    {m.medicine_id}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {heatmapData.facilities.map((f) => (
                <tr key={f.facility_id}>
                  <td className="p-1.5 font-mono font-bold sticky left-0 bg-white dark:bg-slate-900" title={f.name}>
                    {f.facility_id}
                  </td>
                  {heatmapData.medicines.map((m) => {
                    const cell = heatmapData.cells.find((c) => c.facility_id === f.facility_id && c.medicine_id === m.medicine_id);
                    const sev = cell?.severity || "LOW";
                    const cls =
                      sev === "CRITICAL"
                        ? "bg-red-600 text-white"
                        : sev === "HIGH"
                        ? "bg-amber-400 text-slate-900"
                        : sev === "MEDIUM"
                        ? "bg-yellow-200 text-slate-900"
                        : "bg-emerald-100 text-emerald-900";
                    return (
                      <td
                        key={m.medicine_id}
                        title={`${f.facility_id} / ${m.medicine_id}: ${sev} (${Math.round((cell?.stockout_probability_14d || 0) * 100)}%)`}
                        onClick={() => {
                          setFid(f.facility_id);
                          setMid(m.medicine_id);
                          setTab("forecast");
                        }}
                        className={`p-1 text-center font-mono border border-white dark:border-slate-900 cursor-pointer ${cls}`}
                      >
                        {Math.round((cell?.stockout_probability_14d || 0) * 100)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!loading && tab === "seasonal" && seasonalData && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4">
          <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 text-xs font-medium text-amber-900 dark:text-amber-200">
            {seasonalData.limitation_warning}
          </div>
          <div className="grid sm:grid-cols-3 gap-4 text-xs">
            <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800">
              <div className="text-slate-500">Weekday vs Weekend</div>
              <div className="text-lg font-bold">{seasonalData.weekday_vs_weekend.weekday_mean} vs {seasonalData.weekday_vs_weekend.weekend_mean}/d</div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800">
              <div className="text-slate-500">Monsoon (Jun–Sep) Shift</div>
              <div className="text-lg font-bold">{seasonalData.monsoon_vs_non_monsoon.monsoon_shift_pct}%</div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800">
              <div className="text-slate-500">Observed Days</div>
              <div className="text-lg font-bold">{seasonalData.observed_days}</div>
            </div>
          </div>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={seasonalData.monthly_profile}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="month_name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="mean_daily_demand" fill="#0D9488" name="Mean Daily Demand" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {!loading && tab === "censored" && censoredData && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4">
          <div className="text-xs text-slate-600 dark:text-slate-300">
            Censored Rows: <b>{censoredData.total_censored_rows}</b> • Observed Rows: <b>{censoredData.total_observed_rows}</b> •
            Masked Stockout Validation MAE: <b>{censoredData.masked_stockout_validation_mae}</b> — {censoredData.policy}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 uppercase">
                <tr>
                  <th className="py-2 pr-3">Date</th>
                  <th className="py-2 px-3">Facility / Medicine</th>
                  <th className="py-2 px-3">Dispensed</th>
                  <th className="py-2 px-3">Imputed Demand</th>
                  <th className="py-2 pl-3">Data Origin</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {censoredData.records.map((r, idx) => (
                  <tr key={idx}>
                    <td className="py-2 pr-3 font-mono">{formatDateIN(r.date)}</td>
                    <td className="py-2 px-3">{r.facility_id} ({r.medicine_id})</td>
                    <td className="py-2 px-3 font-mono">{r.observed_dispensed_qty}</td>
                    <td className="py-2 px-3 font-mono font-bold text-teal-700">{r.imputed_requested_estimate}</td>
                    <td className="py-2 pl-3 font-mono text-amber-700">{r.data_origin}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {!loading && tab === "monitoring" && monitorData && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-sm font-bold">Active Model: {monitorData.active_model_name}</div>
              <div className="text-slate-500">Drift Status: {monitorData.drift_status} • Anomalies: {monitorData.recent_demand_anomalies}</div>
            </div>
            {user?.role === "admin" && (
              <button onClick={handleSafeRetrain} className="px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white font-semibold">
                Run Safe Retrain &amp; Validate
              </button>
            )}
          </div>
          {retrainMsg && <div className="p-3 rounded bg-teal-50 text-teal-900 font-semibold">{retrainMsg}</div>}
          <div className="text-slate-500">{monitorData.retrain_gate_policy}</div>
        </div>
      )}
    </div>
  );
};
