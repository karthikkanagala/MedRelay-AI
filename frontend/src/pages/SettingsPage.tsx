import React, { useState } from "react";
import { Link } from "react-router-dom";
import { Play, RotateCcw, Sparkles } from "lucide-react";
import { apiFetch, getErrorMessage } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { ErrorPanel, PageHeader } from "../components/Badges";
import type { OrchestrationResponse } from "../types";

const DEMO_STEPS = [
  { step: 1, title: "Inspect Regional Command Centre & Godavari Rural PHC (F001) M001 ORS Alert", route: "/command-centre" },
  { step: 2, title: "Predictive Intelligence: F001 30u stock vs ~10/day & PO arriving in 12d", route: "/predictive" },
  { step: 3, title: "ExpiryShield: Bhimavaram CHC (F003) B-F003-M001-1 160u expiring 22/12/2026", route: "/expiry-shield" },
  { step: 4, title: "RippleGuard: Protect F002 20u reserve & rescue F003 into F001 + F004", route: "/redistribution" },
  { step: 5, title: "EquityAI: Compare Shortage-First, Cost-First & Equity-First policies", route: "/equity" },
  { step: 6, title: "Procurement: See why supplier lead times cannot arrive before Day 3 stockout", route: "/procurement" },
  { step: 7, title: "CrisisTwin War Room: Simulate Cyclone route closure & supplier delays", route: "/crisistwin" },
  { step: 8, title: "Supply Copilot: Ask natural-language questions backed by live tools", route: "/copilot" },
  { step: 9, title: "Approvals & Safety: Verify independent safety report & approve transfer", route: "/approvals" },
  { step: 10, title: "ImpactProof & Audit History: Inspect before/after impact & immutable trail", route: "/impact" },
];

export const SettingsPage: React.FC = () => {
  const { user } = useAuth();
  const [orchResult, setOrchResult] = useState<OrchestrationResponse | null>(null);
  const [resetMsg, setResetMsg] = useState<string | null>(null);
  const [resetErr, setResetErr] = useState<string | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [busy, setBusy] = useState(false);

  const runPipeline = async () => {
    setBusy(true);
    setResetErr(null);
    try {
      const res = await apiFetch<OrchestrationResponse>("/api/orchestrate", {
        method: "POST",
        body: JSON.stringify({ medicine_id: "M001", persist_proposals: false }),
      });
      setOrchResult(res);
    } catch (err) {
      setResetErr(getErrorMessage(err, "Unable to run end-to-end pipeline"));
    } finally {
      setBusy(false);
    }
  };

  const handleReset = async () => {
    if (!confirmReset) return;
    setBusy(true);
    setResetMsg(null);
    setResetErr(null);
    try {
      const res = await apiFetch<{ status: string }>("/api/admin/reset", {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      });
      setResetMsg(`Database & models reset cleanly (${res.status}).`);
      setConfirmReset(false);
    } catch (err) {
      setResetErr(err instanceof Error ? err.message : "Reset failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Guided Signature Demo & System Orchestration"
        subtitle="3–5 minute M001 Oral Rehydration Salts walkthrough, 12-stage intelligence pipeline, and explicit demo reset"
      />

      {resetErr && <ErrorPanel message={resetErr} />}

      {/* Pipeline Orchestrator */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-teal-600" />
              Automatic 12-Stage Intelligence Pipeline (F100)
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Automates validation, prediction, optimization, fairness, impact &amp; safety checks; never auto-approves transfers.
            </p>
          </div>
          <button
            onClick={runPipeline}
            disabled={busy}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold"
          >
            <Play className="w-3.5 h-3.5" />
            <span>Run Full Pipeline (M001)</span>
          </button>
        </div>
        {orchResult && (
          <div className="grid sm:grid-cols-3 gap-2 text-xs">
            {orchResult.stages.map((st) => (
              <div key={st.stage} className="p-3 rounded-lg bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700">
                <div className="font-bold text-teal-700 dark:text-teal-400">Stage {st.stage}: {st.name}</div>
                <div className="text-[11px] font-mono text-slate-600 dark:text-slate-300 mt-1">{JSON.stringify(st)}</div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Guided Demo Walkthrough */}
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5">
        <h2 className="text-base font-bold mb-3">Guided Demonstration Steps (M001 ORS)</h2>
        <div className="grid md:grid-cols-2 gap-3">
          {DEMO_STEPS.map((s) => (
            <Link
              key={s.step}
              to={s.route}
              className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-teal-500 flex items-center justify-between gap-3 text-xs"
            >
              <div>
                <span className="font-bold text-teal-700 dark:text-teal-400 mr-2">Step {s.step}.</span>
                <span className="font-medium">{s.title}</span>
              </div>
              <span className="text-teal-700 dark:text-teal-300 font-semibold shrink-0">Open &rarr;</span>
            </Link>
          ))}
        </div>
      </div>

      {/* Explicit Demo Reset */}
      {user?.role === "admin" && (
        <div className="bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-800 rounded-xl p-5 space-y-3">
          <h2 className="text-sm font-bold text-red-900 dark:text-red-300">Demo Snapshot Reset (Admin Only)</h2>
          <p className="text-xs text-red-800 dark:text-red-400">
            Restores the original synthetic 08/12/2026 Andhra Pradesh / Godavari snapshot cleanly. Requires explicit confirmation.
            In public hosted deployments with ephemeral storage, manual reset is locked by default and runtime changes reset automatically on container restarts.
          </p>
          <label className="flex items-center gap-2 text-xs font-semibold">
            <input type="checkbox" checked={confirmReset} onChange={(e) => setConfirmReset(e.target.checked)} />
            <span>I confirm resetting the local demo database back to the seed snapshot.</span>
          </label>
          <button
            onClick={handleReset}
            disabled={!confirmReset || busy}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-red-600 hover:bg-red-700 text-white text-xs font-semibold disabled:opacity-50"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Reset Demo Snapshot</span>
          </button>
          {resetMsg && <div className="text-xs font-bold text-emerald-700 dark:text-emerald-400">{resetMsg}</div>}
          {resetErr && <div className="text-xs font-bold text-red-700 dark:text-red-300">{resetErr}</div>}
        </div>
      )}
    </div>
  );
};
