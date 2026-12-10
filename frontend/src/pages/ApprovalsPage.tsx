import React, { useEffect, useState } from "react";
import { CheckCircle2, FileCheck2, ShieldCheck, XCircle } from "lucide-react";
import { apiFetch } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, LoadingPanel, PageHeader, StatusBadge } from "../components/Badges";
import { formatINR } from "../utils/format";

interface Proposal {
  proposal_id: string;
  from_facility_id: string;
  from_facility_name: string;
  to_facility_id: string;
  to_facility_name: string;
  medicine_id: string;
  medicine_name: string;
  route_id: string;
  quantity: number;
  status: string;
  transfer_cost_inr: number;
  expiry_rescue_units: number;
  solver_status: string;
  safety_verified: boolean;
  safety_report: {
    passed: boolean;
    disclaimer: string;
    checks: Array<{ check: string; passed: boolean; detail: string; severity: string }>;
  };
  created_by: string;
  approved_by: string | null;
  items: Array<{ batch_id: string; quantity: number; expiry_date: string }>;
}

const NEXT_STEP: Record<string, { label: string; target: string }> = {
  PROPOSED: { label: "Approve Transfer", target: "APPROVED" },
  APPROVED: { label: "Reserve Stock", target: "RESERVED" },
  RESERVED: { label: "Dispatch (In Transit)", target: "IN_TRANSIT" },
  IN_TRANSIT: { label: "Confirm Receipt", target: "RECEIVED" },
};

export const ApprovalsPage: React.FC = () => {
  const { user } = useAuth();
  const canAct = user?.role === "admin" || user?.role === "pharmacist" || user?.role === "demo_reviewer";
  const isDemoSandbox = user?.role === "demo_reviewer";

  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [expandedReport, setExpandedReport] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoading(true);
    setError(null);
    apiFetch<Proposal[]>("/api/redistribution/proposals")
      .then(setProposals)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, []);

  const handleTransition = async (proposalId: string, targetStatus: string) => {
    setError(null);
    try {
      await apiFetch(`/api/transfers/${proposalId}/transition`, {
        method: "POST",
        body: JSON.stringify({ target_status: targetStatus }),
      });
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "State transition failed");
    }
  };

  return (
    <div>
      <PageHeader
        title="Approvals & Independent Safety Verification"
        subtitle="Human-in-the-loop governance: PROPOSED -> APPROVED -> RESERVED -> IN_TRANSIT -> RECEIVED"
      />

      {isDemoSandbox && (
        <div className="mb-4 p-3 rounded-lg bg-teal-50 dark:bg-teal-950/40 border border-teal-200 dark:border-teal-800 text-xs font-medium text-teal-800 dark:text-teal-300">
          Interactive Demo Sandbox active: transfer approvals and receipt transitions run inside your isolated session with real safety checks without mutating shared inventory.
        </div>
      )}

      {!canAct && (
        <div className="mb-4 p-3 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-xs font-medium text-amber-800 dark:text-amber-300">
          Auditor role active: approvals and stock transitions are restricted to Admin or Pharmacist roles.
        </div>
      )}

      {error && <ErrorPanel message={error} onRetry={load} />}
      {loading && <LoadingPanel label="Loading transfer proposals..." />}

      {!loading && proposals.length === 0 && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-10 text-center text-sm text-slate-500 dark:text-slate-400">
          No transfer proposals queued yet. Run optimization in{" "}
          <span className="font-semibold text-teal-700 dark:text-teal-400">RippleGuard Redistribution</span> and click{" "}
          <span className="font-semibold">Create Proposals for Approval</span>.
        </div>
      )}

      <div className="space-y-4">
        {proposals.map((p) => {
          const next = NEXT_STEP[p.status];
          const isOpen = expandedReport === p.proposal_id;
          return (
            <div key={p.proposal_id} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2.5">
                    <span className="font-mono text-sm font-bold text-slate-900 dark:text-white">{p.proposal_id}</span>
                    <StatusBadge status={p.status} />
                    {p.safety_verified && (
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                        <ShieldCheck className="w-4 h-4" /> Safety Passed
                      </span>
                    )}
                  </div>
                  <div className="text-xs text-slate-600 dark:text-slate-400 mt-1">
                    {p.from_facility_id} ({p.from_facility_name}) &rarr; {p.to_facility_id} ({p.to_facility_name}) •{" "}
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {p.quantity} units of {p.medicine_id} ({p.medicine_name})
                    </span>{" "}
                    • {formatINR(p.transfer_cost_inr)}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    onClick={() => setExpandedReport(isOpen ? null : p.proposal_id)}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-700 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800"
                  >
                    <FileCheck2 className="w-3.5 h-3.5" />
                    <span>{isOpen ? "Hide Safety Report" : "Safety Report"}</span>
                  </button>

                  {canAct && next && (
                    <button
                      onClick={() => handleTransition(p.proposal_id, next.target)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      <span>{next.label}</span>
                    </button>
                  )}

                  {canAct && p.status !== "RECEIVED" && p.status !== "REJECTED" && p.status !== "CANCELLED" && (
                    <button
                      onClick={() => handleTransition(p.proposal_id, p.status === "PROPOSED" ? "REJECTED" : "CANCELLED")}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40 text-xs font-semibold"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      <span>{p.status === "PROPOSED" ? "Reject" : "Cancel"}</span>
                    </button>
                  )}
                </div>
              </div>

              {isOpen && (
                <div className="mt-4 pt-4 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800 rounded-lg p-4 text-xs">
                  <div className="font-bold text-slate-900 dark:text-white mb-1">Internal Transfer Safety Verification Report</div>
                  <div className="text-[11px] text-amber-800 dark:text-amber-300 font-medium mb-3">{p.safety_report.disclaimer}</div>
                  <div className="grid sm:grid-cols-2 gap-2">
                    {(p.safety_report.checks || []).map((c, idx) => (
                      <div key={idx} className="flex items-start gap-2 bg-white dark:bg-slate-900 p-2 rounded border border-slate-200 dark:border-slate-700">
                        <span className={`font-bold ${c.passed ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400"}`}>
                          {c.passed ? "PASS" : "FAIL"}
                        </span>
                        <div>
                          <div className="font-mono font-semibold text-slate-800 dark:text-slate-200">{c.check}</div>
                          <div className="text-slate-600 dark:text-slate-400">{c.detail}</div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
