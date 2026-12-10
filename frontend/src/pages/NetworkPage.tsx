import React, { useEffect, useState } from "react";
import { Background, Controls, Edge, MarkerType, Node, ReactFlow } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader, SeverityBadge } from "../components/Badges";
import { useFacilitiesAndMedicines } from "../hooks/useAbortableAsync";
import type {
  FacilityHealthResponse,
  NetworkGraphResponse,
  NetworkNodeData,
} from "../types";

export const NetworkPage: React.FC = () => {
  const { medicines } = useFacilitiesAndMedicines(false);
  const [selectedMed, setSelectedMed] = useState<string>("M001");
  const [retry, setRetry] = useState(0);
  const [network, setNetwork] = useState<NetworkGraphResponse | null>(null);
  const [healthData, setHealthData] = useState<FacilityHealthResponse | null>(null);
  const [selectedNode, setSelectedNode] = useState<NetworkNodeData | null>(null);
  const [compareA, setCompareA] = useState("F001");
  const [compareB, setCompareB] = useState("F003");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    const q = selectedMed ? `?medicine_id=${selectedMed}` : "";
    Promise.all([
      apiFetch<NetworkGraphResponse>(`/api/network${q}`, { signal: controller.signal }),
      apiFetch<FacilityHealthResponse>("/api/network/facility-health", { signal: controller.signal }),
    ])
      .then(([net, hlth]) => {
        if (!controller.signal.aborted) {
          setNetwork(net);
          setHealthData(hlth);
          setSelectedNode(net.nodes[0] || null);
        }
      })
      .catch((e) => {
        if (!isAbortError(e)) setError(getErrorMessage(e, "Failed to load healthcare network"));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [selectedMed, retry]);

  const rfNodes: Node[] = (network?.nodes || []).map((n) => {
    const border = n.severity === "CRITICAL" ? "#DC2626" : n.severity === "HIGH" ? "#D97706" : n.severity === "MEDIUM" ? "#CA8A04" : "#0D9488";
    const bg = n.severity === "CRITICAL" ? "#FEF2F2" : n.severity === "HIGH" ? "#FFFBEB" : "#FFFFFF";
    const hObj = (healthData?.facilities || []).find((x) => x.facility_id === n.facility_id);
    return {
      id: n.id,
      position: n.position,
      data: {
        label: (
          <div className="text-left">
            <div className="flex items-center justify-between gap-2">
              <span className="font-bold text-xs text-slate-900 dark:text-white">{n.facility_id}</span>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold">{n.usable_stock} u</span>
            </div>
            <div className="text-[11px] font-medium text-slate-700 dark:text-slate-200 truncate max-w-[140px] mt-0.5">{n.name}</div>
            <div className="text-[10px] text-slate-500 dark:text-slate-400 mt-0.5">
              {n.facility_type} • Health {hObj?.supply_health_score ?? "—"}
            </div>
          </div>
        ),
      },
      style: { background: "var(--network-node-bg, " + bg + ")", border: `2px solid ${border}`, borderRadius: "10px", padding: "8px 10px", width: 180 },
    };
  });

  const rfEdges: Edge[] = (network?.edges || []).map((e) => {
    const active = e.active_transfer_qty > 0;
    const closed = !e.available || !e.authorized;
    return {
      id: e.id,
      source: e.source,
      target: e.target,
      animated: active,
      label: active ? `${e.active_transfer_qty} u` : closed ? "Blocked" : undefined,
      markerEnd: { type: MarkerType.ArrowClosed, color: active ? "#0D9488" : closed ? "#DC2626" : "#94A3B8" },
      style: { stroke: active ? "#0D9488" : closed ? "#EF4444" : "#CBD5E1", strokeWidth: active ? 2.8 : 1.4, strokeDasharray: closed ? "5 4" : undefined },
    };
  });

  const facA = (healthData?.facilities || []).find((f) => f.facility_id === compareA);
  const facB = (healthData?.facilities || []).find((f) => f.facility_id === compareB);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Healthcare Network, Health Scores & Propagation"
        subtitle="Multi-level Andhra Pradesh topology (Warehouses -> Hospitals -> CHCs -> PHCs), animated active transfers & facility comparisons"
        actions={
          <select
            aria-label="Filter network by medicine"
            value={selectedMed}
            onChange={(e) => setSelectedMed(e.target.value)}
            className="px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold"
          >
            <option value="">All Medicines (Network Total)</option>
            {medicines.map((m) => (
              <option key={m.medicine_id} value={m.medicine_id}>{m.medicine_id}: {m.generic_name}</option>
            ))}
          </select>
        }
      />

      {loading && <LoadingPanel label="Computing NetworkX topology & health scores..." />}
      {error && <ErrorPanel message={error} onRetry={() => setRetry(r => r + 1)} />}

      {network && !loading && (
        <>
          <div className="grid lg:grid-cols-4 gap-5">
            <div className="lg:col-span-3 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden h-[540px]">
              <ReactFlow
                nodes={rfNodes}
                edges={rfEdges}
                fitView
                onNodeClick={(_evt, node) => {
                  setSelectedNode(network.nodes.find((x) => x.id === node.id) || null);
                }}
              >
                <Background color="#E2E8F0" gap={20} />
                <Controls />
              </ReactFlow>
            </div>

            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4">
              <div className="text-sm font-bold">Network Summary</div>
              <div className="text-xs text-slate-500 dark:text-slate-400 space-y-1">
                <div>Facilities: <b className="text-slate-900 dark:text-white">{network.node_count}</b></div>
                <div>Routes: <b className="text-slate-900 dark:text-white">{network.total_routes_in_db}</b></div>
                <div>Weakly Connected: <b className="text-emerald-700 dark:text-emerald-400">{network.graph_connected ? "Yes" : "No"}</b></div>
              </div>
              {selectedNode && (
                <div className="pt-4 border-t border-slate-200 dark:border-slate-800 space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-bold">{selectedNode.facility_id}</span>
                    <SeverityBadge severity={selectedNode.severity} />
                  </div>
                  <div className="font-semibold">{selectedNode.name}</div>
                  <div>Usable Stock: <b className="font-mono">{selectedNode.usable_stock} u</b></div>
                  <div>Access Score: <b className="font-mono">{selectedNode.access_difficulty_score}/100</b></div>
                  <div>Centrality: <b className="font-mono">{selectedNode.centrality}</b></div>
                </div>
              )}
            </div>
          </div>

          {healthData && (
            <div className="grid lg:grid-cols-2 gap-6">
              {/* Propagation Timeline (F085) */}
              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
                <h2 className="text-sm font-bold mb-3">Regional Shortage Propagation Timeline (14d, F085)</h2>
                <div className="h-56">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={healthData.propagation_timeline}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis dataKey="date" tick={{ fontSize: 10 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Area type="monotone" dataKey="facilities_at_risk" stroke="#DC2626" fill="#FEE2E2" name="Cumulative At-Risk Pairs" />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Facility Comparison Intelligence (F089) */}
              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3 text-xs">
                <h2 className="text-sm font-bold">Side-by-Side Facility Comparison (F089)</h2>
                <div className="grid grid-cols-2 gap-2">
                  <select aria-label="Compare facility A" value={compareA} onChange={(e) => setCompareA(e.target.value)} className="px-2.5 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800">
                    {healthData.facilities.map((f) => <option key={f.facility_id} value={f.facility_id}>{f.facility_id} — {f.name}</option>)}
                  </select>
                  <select aria-label="Compare facility B" value={compareB} onChange={(e) => setCompareB(e.target.value)} className="px-2.5 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800">
                    {healthData.facilities.map((f) => <option key={f.facility_id} value={f.facility_id}>{f.facility_id} — {f.name}</option>)}
                  </select>
                </div>
                {facA && facB && (
                  <table className="w-full text-left">
                    <thead className="border-b border-slate-200 dark:border-slate-800 text-slate-500 dark:text-slate-400">
                      <tr><th className="py-1.5">Metric</th><th className="py-1.5">{facA.facility_id}</th><th className="py-1.5">{facB.facility_id}</th></tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      <tr><td className="py-1.5">Supply Health Score</td><td className="font-bold">{facA.supply_health_score}/100</td><td className="font-bold">{facB.supply_health_score}/100</td></tr>
                      <tr><td className="py-1.5">Usable Stock</td><td className="font-mono">{facA.usable_stock} u</td><td className="font-mono">{facB.usable_stock} u</td></tr>
                      <tr><td className="py-1.5">Critical Alerts</td><td className="font-mono text-red-600 dark:text-red-400">{facA.critical_alerts}</td><td className="font-mono text-red-600 dark:text-red-400">{facB.critical_alerts}</td></tr>
                      <tr><td className="py-1.5">Expiring 14d</td><td className="font-mono text-amber-700 dark:text-amber-400">{facA.expiring_14d_units} u</td><td className="font-mono text-amber-700 dark:text-amber-400">{facB.expiring_14d_units} u</td></tr>
                      <tr><td className="py-1.5">Access Difficulty</td><td className="font-mono">{facA.access_difficulty_score}/100</td><td className="font-mono">{facB.access_difficulty_score}/100</td></tr>
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
