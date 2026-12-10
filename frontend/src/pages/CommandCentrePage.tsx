import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Boxes,
  CheckCircle2,
  Clock,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import { apiFetch } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader, SeverityBadge } from "../components/Badges";
import { formatDateIN, formatINR, formatNumberIN } from "../utils/format";

interface CommandCentreData {
  as_of_date: string;
  kpis: {
    total_facilities: number;
    total_medicines: number;
    total_usable_units: number;
    total_reserved_units: number;
    critical_stockout_alerts: number;
    high_stockout_alerts: number;
    demand_anomalies: number;
    expiring_within_14d_units: number;
    predicted_expiry_wastage_units: number;
    predicted_expiry_wastage_inr: number;
    quarantined_or_recalled_units: number;
    stale_batch_count: number;
    open_transfer_proposals: number;
  };
  priority_actions: Array<{
    priority: string;
    category: string;
    facility_id: string;
    facility_name: string;
    medicine_id: string;
    medicine_name: string;
    metric_label: string;
    recommended_action: string;
    target_route: string;
  }>;
  top_alerts: Array<{
    facility_id: string;
    facility_name: string;
    medicine_id: string;
    medicine_name: string;
    usable_stock: number;
    reserve_qty: number;
    daily_demand: number;
    days_remaining: number;
    stockout_probability_14d: number;
    expected_shortage_date: string | null;
    estimated_shortage_qty_14d: number;
    severity: string;
    anomaly_flag: boolean;
  }>;
}

export const CommandCentrePage: React.FC = () => {
  const [data, setData] = useState<CommandCentreData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    apiFetch<CommandCentreData>("/api/command-centre")
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <LoadingPanel label="Loading situational intelligence..." />;
  if (error || !data) return <ErrorPanel message={error || "Failed to load data"} onRetry={load} />;

  const k = data.kpis;
  const kpiCards = [
    {
      label: "Critical Shortage Alerts",
      value: k.critical_stockout_alerts,
      sub: `${k.high_stockout_alerts} high-risk pairs`,
      icon: AlertTriangle,
      tone: "text-red-600 bg-red-50 dark:bg-red-950/60 dark:text-red-300",
    },
    {
      label: "Predicted Expiry Wastage",
      value: `${formatNumberIN(k.predicted_expiry_wastage_units)} units`,
      sub: `${formatINR(k.predicted_expiry_wastage_inr)} at risk (30d)`,
      icon: ShieldAlert,
      tone: "text-amber-600 bg-amber-50 dark:bg-amber-950/60 dark:text-amber-300",
    },
    {
      label: "Usable Network Stock",
      value: formatNumberIN(k.total_usable_units),
      sub: `${formatNumberIN(k.total_reserved_units)} reserved • ${k.total_facilities} facilities`,
      icon: Boxes,
      tone: "text-teal-700 bg-teal-50 dark:bg-teal-950/60 dark:text-teal-300",
    },
    {
      label: "Active Demand Anomalies",
      value: k.demand_anomalies,
      sub: `${k.open_transfer_proposals} open transfer proposals`,
      icon: TrendingUp,
      tone: "text-navy-800 bg-slate-100 dark:bg-slate-800 dark:text-slate-200",
    },
  ];

  return (
    <div>
      <PageHeader
        title="Regional Command Centre"
        subtitle={`Operational situational awareness as of ${formatDateIN(data.as_of_date)} across ${k.total_facilities} simulated facilities and ${k.total_medicines} medicines`}
        actions={
          <Link
            to="/redistribution"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-sm font-semibold transition"
          >
            <span>Open M001 ORS Demo</span>
            <ArrowRight className="w-4 h-4" />
          </Link>
        }
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4 mb-6">
        {kpiCards.map((c) => {
          const Icon = c.icon;
          return (
            <div key={c.label} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">{c.label}</span>
                <span className={`p-2 rounded-lg ${c.tone}`}>
                  <Icon className="w-4 h-4" />
                </span>
              </div>
              <div className="text-2xl font-bold text-slate-900 dark:text-white">{c.value}</div>
              <div className="text-xs text-slate-500 dark:text-slate-400 mt-1">{c.sub}</div>
            </div>
          );
        })}
      </div>

      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4 mb-6 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
          <div className="text-xs text-slate-600 dark:text-slate-300">
            <span className="font-semibold text-slate-900 dark:text-white">Safety &amp; Quality Telemetry:</span>{" "}
            {formatNumberIN(k.quarantined_or_recalled_units)} units excluded as quarantined/recalled • {k.stale_batch_count} batches
            flagged past 3-day verification window.
          </div>
        </div>
        <Link to="/inventory" className="text-xs font-semibold text-teal-700 dark:text-teal-400 hover:underline">
          Inspect Batch Ledger &rarr;
        </Link>
      </div>

      <div className="grid lg:grid-cols-5 gap-6">
        <div className="lg:col-span-2 lg:relative lg:min-h-[480px]">
          <div className="lg:absolute lg:inset-0 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm flex flex-col">
            <div className="flex items-center justify-between mb-4 shrink-0">
              <h2 className="text-base font-bold text-slate-900 dark:text-white">Prioritized Action Centre</h2>
              <span className="text-xs font-medium text-slate-500 dark:text-slate-400">Top {data.priority_actions.length}</span>
            </div>
            <div className="space-y-3 overflow-y-auto pr-1 flex-1 min-h-0 max-h-[480px] lg:max-h-none">
              {data.priority_actions.map((act, idx) => (
                <Link
                  key={`${act.facility_id}-${act.medicine_id}-${idx}`}
                  to={act.target_route + "?" + new URLSearchParams({ medicine_id: act.medicine_id, facility_id: act.facility_id })}
                  className="block p-3.5 rounded-lg border border-slate-200 dark:border-slate-800 hover:border-teal-400 hover:bg-teal-50/20 dark:hover:bg-teal-950/30 transition"
                >
                  <div className="flex items-center justify-between gap-2 mb-1.5">
                    <SeverityBadge severity={act.priority} />
                    <span className="text-[11px] font-mono text-slate-500 dark:text-slate-400">
                      {act.facility_id} • {act.medicine_id}
                    </span>
                  </div>
                  <div className="text-sm font-semibold text-slate-900 dark:text-white">{act.medicine_name}</div>
                  <div className="text-xs text-slate-600 dark:text-slate-400 mt-0.5">{act.facility_name}</div>
                  <div className="text-xs font-medium text-slate-800 dark:text-slate-200 mt-1.5">{act.metric_label}</div>
                  <div className="text-[11px] text-teal-700 dark:text-teal-400 font-semibold mt-1">{act.recommended_action} &rarr;</div>
                </Link>
              ))}
            </div>
          </div>
        </div>

        <div className="lg:col-span-3 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm overflow-hidden">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-base font-bold text-slate-900 dark:text-white">Predictive Warning Notifications (14-Day Monte Carlo)</h2>
            <Link to="/predictive" className="text-xs font-semibold text-teal-700 dark:text-teal-400 hover:underline">
              Full Forecast Explorer &rarr;
            </Link>
          </div>
          <div tabIndex={0} role="region" aria-label="Predictive warning notifications table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500 rounded-lg">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400 uppercase tracking-wider">
                  <th className="py-2.5 pr-3">Facility / Medicine</th>
                  <th className="py-2.5 px-2">Usable</th>
                  <th className="py-2.5 px-2">Demand/d</th>
                  <th className="py-2.5 px-2">Countdown</th>
                  <th className="py-2.5 px-2">Stockout Prob</th>
                  <th className="py-2.5 pl-2">Severity</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {data.top_alerts.map((a) => (
                  <tr key={`${a.facility_id}-${a.medicine_id}`} className="hover:bg-slate-50 dark:hover:bg-slate-800/60">
                    <td className="py-2.5 pr-3">
                      <div className="font-semibold text-slate-900 dark:text-white">
                        {a.facility_id} — {a.medicine_name}
                      </div>
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        {a.facility_name}
                        {a.anomaly_flag && (
                          <span className="ml-1.5 text-amber-700 dark:text-amber-400 font-semibold">• Demand Anomaly</span>
                        )}
                      </div>
                    </td>
                    <td className="py-2.5 px-2 font-mono">{a.usable_stock}</td>
                    <td className="py-2.5 px-2 font-mono">{a.daily_demand.toFixed(1)}</td>
                    <td className="py-2.5 px-2 font-mono">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="w-3 h-3 text-slate-400" />
                        {a.days_remaining.toFixed(1)}d
                      </span>
                    </td>
                    <td className="py-2.5 px-2 font-semibold text-slate-900 dark:text-white">
                      {Math.round(a.stockout_probability_14d * 100)}%
                    </td>
                    <td className="py-2.5 pl-2">
                      <SeverityBadge severity={a.severity} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
};
