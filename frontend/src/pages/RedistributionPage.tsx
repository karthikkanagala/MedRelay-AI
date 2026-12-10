import React, { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Activity, CheckCircle2, Play, ShieldAlert, ShieldCheck, XCircle } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";
import { useFacilitiesAndMedicines } from "../hooks/useAbortableAsync";
import { formatINR } from "../utils/format";
import type {
  PlanBResponse,
  ProactiveRepositioningResponse,
  RedistributionOptimizeResponse,
} from "../types";

export const RedistributionPage: React.FC = () => {
  const { user } = useAuth();
  const canPersist = user?.role === "admin" || user?.role === "pharmacist" || user?.role === "demo_reviewer";

  const { medicines } = useFacilitiesAndMedicines(false);
  const [params] = useSearchParams();
  const [medId, setMedId] = useState(params.get("medicine_id") || "M001");
  const [result, setResult] = useState<RedistributionOptimizeResponse | null>(null);
  const [proactive, setProactive] = useState<ProactiveRepositioningResponse | null>(null);
  const [planB, setPlanB] = useState<PlanBResponse | null>(null);
  const [closedRoute, setClosedRoute] = useState("R-F003-F001");
  const [declinedDonor, setDeclinedDonor] = useState("");
  const [loading, setLoading] = useState(false);
  const [persistedMsg, setPersistedMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<ProactiveRepositioningResponse>("/api/redistribution/proactive?horizon_days=10", { signal: controller.signal })
      .then((res) => {
        if (!controller.signal.aborted) setProactive(res);
      })
      .catch((e) => {
        if (!isAbortError(e)) setError((prev) => prev || getErrorMessage(e, "Failed to load proactive repositioning"));
      });
    return () => controller.abort();
  }, []);

  const runOptimizer = useCallback(async (persist: boolean, signal?: AbortSignal) => {
    setLoading(true);
    setError(null);
    setPersistedMsg(null);
    try {
      const res = await apiFetch<RedistributionOptimizeResponse>("/api/redistribution/optimize", {
        method: "POST",
        body: JSON.stringify({ medicine_id: medId, horizon_days: 14, persist_proposals: persist }),
        signal,
      });
      if (!signal?.aborted) {
        setResult(res);
        if (persist) {
          const suffix = user?.role === "demo_reviewer" ? " (Isolated Demo Sandbox — shared server inventory untouched)" : "";
          setPersistedMsg(`Saved ${res.proposals_created ?? 0} transfer proposal(s) to Approvals & Safety queue.${suffix}`);
        }
      }
    } catch (e) {
      if (!isAbortError(e)) setError(getErrorMessage(e, "Optimization failed"));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [medId, user?.role]);

  const runPlanB = async () => {
    setError(null);
    try {
      const res = await apiFetch<PlanBResponse>("/api/redistribution/plan-b", {
        method: "POST",
        body: JSON.stringify({
          medicine_id: medId,
          policy: "equity_first",
          closed_routes: closedRoute ? [closedRoute] : [],
          declined_donors: declinedDonor ? [declinedDonor] : [],
        }),
      });
      setPlanB(res);
    } catch (e) {
      setError(getErrorMessage(e, "Plan B re-optimization failed"));
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    void runOptimizer(false, controller.signal);
    setPlanB(null);
    return () => controller.abort();
  }, [runOptimizer]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="RippleGuard Redistribution & Plan B Engine"
        subtitle="OR-Tools CP-SAT donor-safe optimization, rejected-donor transparency, and alternative recovery plans when routes close or donors decline"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {params.get("facility_id") && <span className="text-xs">Alert at {params.get("facility_id")}</span>}
            <select
              aria-label="Select medicine for redistribution"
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
            <button onClick={() => runOptimizer(false)} className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs font-semibold">
              <Play className="w-3.5 h-3.5" aria-hidden="true" />
              <span>Preview Optimization</span>
            </button>
            {canPersist && (
              <button onClick={() => runOptimizer(true)} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold">
                <Activity className="w-3.5 h-3.5" />
                <span>Create Proposals for Approval</span>
              </button>
            )}
          </div>
        }
      />

      {persistedMsg && (
        <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 flex items-center justify-between text-xs font-semibold text-emerald-800">
          <span>{persistedMsg}</span>
          <Link to="/approvals" className="underline">Go to Approvals &amp; Safety &rarr;</Link>
        </div>
      )}

      {error && <ErrorPanel message={error} />}
      {loading && <LoadingPanel label="Solving OR-Tools CP-SAT redistribution model..." />}

      {result && !loading && (
        <>
          <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-4">
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
              <div className="text-[11px] uppercase text-slate-500 dark:text-slate-400 font-semibold">OR-Tools Status</div>
              <div className="text-lg font-bold text-teal-700 dark:text-teal-400 mt-1">{result.solver_status}</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
              <div className="text-[11px] uppercase text-slate-500 dark:text-slate-400 font-semibold">Allocated / Need</div>
              <div className="text-lg font-bold mt-1">{result.total_allocated_units} / {result.total_need_units} u</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
              <div className="text-[11px] uppercase text-slate-500 dark:text-slate-400 font-semibold">Remaining Unmet</div>
              <div className="text-lg font-bold text-amber-700 dark:text-amber-400 mt-1">{result.remaining_unmet_units} u</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
              <div className="text-[11px] uppercase text-slate-500 dark:text-slate-400 font-semibold">Expiry Rescued</div>
              <div className="text-lg font-bold text-emerald-700 dark:text-emerald-400 mt-1">{result.total_expiry_rescued_units} u</div>
            </div>
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-4">
              <div className="text-[11px] uppercase text-slate-500 dark:text-slate-400 font-semibold">Transport Cost</div>
              <div className="text-lg font-bold mt-1">{formatINR(result.total_transport_cost_inr)}</div>
            </div>
          </div>

          <div className="space-y-4">
            <h2 className="text-base font-bold">Recommended Safe Transfers ({result.transfers.length})</h2>
            {result.transfers.map((tr) => (
              <div key={tr.proposal_id} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                  <div>
                    <div className="text-sm font-bold">{tr.from_facility_id} ({tr.from_facility_name}) &rarr; {tr.to_facility_id} ({tr.to_facility_name})</div>
                    <div className="text-xs text-slate-500 dark:text-slate-400 font-mono">{tr.proposal_id} • {tr.route_id} ({tr.travel_hours}h, {formatINR(tr.transfer_cost_inr)})</div>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="px-3 py-1 rounded-full bg-teal-50 dark:bg-teal-950 border border-teal-200 dark:border-teal-800 text-teal-800 dark:text-teal-300 text-xs font-bold">{tr.quantity} units</span>
                    {tr.safety_report.passed ? (
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400"><ShieldCheck className="w-4 h-4" /> Safety Verified</span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-red-700 dark:text-red-400"><XCircle className="w-4 h-4" /> Violation</span>
                    )}
                  </div>
                </div>
                <div className="grid md:grid-cols-2 gap-4 text-xs bg-slate-50 dark:bg-slate-800 rounded-lg p-3.5">
                  <div className="space-y-1">
                    <div><b>Recipient Deficit:</b> {tr.explanation.why_recipient_needs}</div>
                    <div><b>Donor Safety:</b> {tr.explanation.why_donor_selected}</div>
                    <div><b>ExpiryShield:</b> {tr.explanation.expiry_rescue_note}</div>
                  </div>
                  <div>
                    <div className="font-semibold mb-1">Batch Allocations (FEFO):</div>
                    {tr.items.map((it) => (
                      <div key={it.batch_id} className="font-mono text-[11px] flex justify-between">
                        <span>{it.batch_id} (exp {it.expiry_date})</span>
                        <span className="font-bold">{it.quantity} u</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>

          {/* Plan B Engine (F020) */}
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-sm font-bold flex items-center gap-2">
                  <ShieldAlert className="w-4 h-4 text-amber-600" />
                  Plan B Alternative Recovery Engine (F020)
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">Simulate route closure or donor decline; revised proposals require new human authorization.</p>
              </div>
              <button onClick={runPlanB} className="px-4 py-2 rounded-lg bg-navy-900 text-white text-xs font-semibold hover:bg-navy-800">
                Compute Plan B
              </button>
            </div>
            <div className="grid sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label htmlFor="planb-closed-route" className="block text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">Closed Route ID (e.g. R-F003-F001)</label>
                <input id="planb-closed-route" value={closedRoute} onChange={(e) => setClosedRoute(e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
              </div>
              <div>
                <label htmlFor="planb-declined-donor" className="block text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">Declined Donor Facility (optional, e.g. F003)</label>
                <input id="planb-declined-donor" value={declinedDonor} onChange={(e) => setDeclinedDonor(e.target.value)} className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 font-mono" />
              </div>
            </div>
            {planB && (
              <div className="grid md:grid-cols-2 gap-4 text-xs">
                <div className="p-3.5 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700">
                  <div className="font-bold mb-1">Plan A ({planB.plan_a.solver_status})</div>
                  <div>Allocated: {planB.plan_a.total_allocated_units} u • Cost: {formatINR(planB.plan_a.total_transport_cost_inr)}</div>
                </div>
                <div className="p-3.5 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800">
                  <div className="font-bold mb-1">Plan B ({planB.plan_b.solver_status}) — Requires New Approval</div>
                  <div>Allocated: {planB.plan_b.total_allocated_units} u • Cost: {formatINR(planB.plan_b.total_transport_cost_inr)} • Unmet: {planB.plan_b.remaining_unmet_units} u</div>
                </div>
              </div>
            )}
          </div>

          {proactive && proactive.candidates && proactive.candidates.length > 0 && (
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-bold">Proactive Pre-Stockout Repositioning (F019 — {proactive.horizon_days}d Window)</h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Facilities holding remaining stock (&gt; 0 u) predicted to enter shortage soon. Advisory only — human approval required; inventory untouched.
                  </p>
                </div>
              </div>
              <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
                {proactive.candidates.slice(0, 6).map((c) => (
                  <div key={`${c.facility_id}-${c.medicine_id}`} className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold">{c.facility_id} · {c.medicine_id}</span>
                      <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-amber-100 dark:bg-amber-950 text-amber-800 dark:text-amber-300 font-semibold">
                        {c.usable_stock} u ({c.days_remaining}d)
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate">{c.facility_name} — {c.medicine_name}</div>
                    <div className="text-[11px]">
                      {c.proactive_transfers && c.proactive_transfers.length > 0 ? (
                        <span className="text-emerald-700 dark:text-emerald-400 font-semibold">
                          Suggested donor: {c.proactive_transfers[0].from_facility_id} (+{c.proactive_transfers[0].quantity} u)
                        </span>
                      ) : (
                        <span className="text-slate-500 dark:text-slate-400">{c.no_eligible_donor_reason || "No safe donor available"}</span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={() => setMedId(c.medicine_id)}
                      className="text-[11px] font-semibold text-teal-700 dark:text-teal-400 hover:underline"
                    >
                      Inspect {c.medicine_id} in RippleGuard &rarr;
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {result.rejected_donors.length > 0 && (
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
              <h2 className="text-sm font-bold mb-3">Rejected or Capped Candidate Donors (F056)</h2>
              <div className="space-y-2 text-xs">
                {result.rejected_donors.slice(0, 8).map((rej, idx) => (
                  <div key={idx} className="flex items-start gap-2 p-2.5 rounded-lg bg-slate-50 dark:bg-slate-800">
                    <CheckCircle2 className="w-4 h-4 text-slate-400 shrink-0 mt-0.5" />
                    <div>
                      <span className="font-mono font-semibold">{rej.facility_id}{rej.target_facility_id ? ` -> ${rej.target_facility_id}` : ""}</span>: {rej.reason}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
