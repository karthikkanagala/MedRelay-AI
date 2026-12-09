import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Lock, ShieldCheck, UserCheck } from "lucide-react";
import { useAuth } from "../context/AuthContext";

const DEMO_ACCOUNTS = [
  { label: "Dr. Ananya Reddy — Regional Admin", username: "admin", password: "MedRelayAdmin!2026", desc: "Full optimization, approvals, retrain & reset" },
  { label: "Ravi Kumar — Pharmacist (Godavari PHC)", username: "pharmacist", password: "MedRelayPharm!2026", desc: "SmartImport, recalls, offline sync & approvals" },
  { label: "Meera Iyer — Supply Auditor", username: "auditor", password: "MedRelayAudit!2026", desc: "Read-only inspection & audit trail" },
  { label: "Dr. Priya Sharma — District Medical Officer", username: "dmo", password: "MedRelayDmo!2026", desc: "Regional admin governance & Plan B review" },
  { label: "Kiran Varma — Procurement Manager", username: "procurement", password: "MedRelayProc!2026", desc: "Supplier reliability, pooling & approvals" },
];

export const LoginPage: React.FC = () => {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("MedRelayAdmin!2026");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(username, password);
      navigate("/command-centre");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-navy-900 flex items-center justify-center p-4">
      <div className="max-w-4xl w-full grid md:grid-cols-2 bg-white dark:bg-slate-900 rounded-2xl shadow-2xl overflow-hidden border border-slate-200 dark:border-slate-800">
        <div className="bg-gradient-to-br from-navy-900 via-navy-800 to-teal-900 text-white p-8 flex flex-col justify-between">
          <div>
            <Link to="/" className="flex items-center gap-3 mb-6">
              <svg viewBox="0 0 36 36" className="w-10 h-10" aria-hidden="true">
                <rect width="36" height="36" rx="10" fill="#0D9488" />
                <path d="M7 19h5l3-7 4 13 3-8 2 2h5" fill="none" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <div>
                <h1 className="text-xl font-bold tracking-tight">MedRelay AI</h1>
                <p className="text-xs text-teal-300 font-medium">Predict. Redistribute. Prevent.</p>
              </div>
            </Link>
            <h2 className="text-2xl font-bold leading-snug mb-3">Andhra Pradesh / Godavari Healthcare Supply Network</h2>
            <p className="text-sm text-slate-300 leading-relaxed">
              Prevent medicine shortages, rescue expiring batches, and validate safe cross-facility transfers using
              XGBoost forecasting, OR-Tools EquityAI, and CrisisTwin simulation.
            </p>
          </div>
          <div className="mt-8 space-y-2.5 text-xs text-slate-300 border-t border-white/15 pt-5">
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-teal-300 shrink-0" />
              <span>100% offline-capable intelligence • ₹0 operational cost</span>
            </div>
            <div className="flex items-center gap-2">
              <UserCheck className="w-4 h-4 text-teal-300 shrink-0" />
              <span>All records, Indian facilities &amp; operations are fictional simulations</span>
            </div>
          </div>
        </div>

        <div className="p-8">
          <h3 className="text-xl font-bold text-slate-900 dark:text-white">Sign in to Command Centre</h3>
          <p className="text-xs text-slate-500 mt-1 mb-5">
            Simulation Date: <span className="font-semibold text-slate-700 dark:text-slate-300">08/12/2026 IST</span>
          </p>

          {error && (
            <div className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-xs font-medium text-red-700">{error}</div>
          )}

          <form onSubmit={handleSubmit} className="space-y-3.5">
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Username</label>
              <input
                type="text"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                required
                className="w-full px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Password</label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="w-full px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 px-4 rounded-lg bg-teal-600 hover:bg-teal-700 text-white font-semibold text-sm flex items-center justify-center gap-2 transition disabled:opacity-60"
            >
              <Lock className="w-4 h-4" />
              <span>{submitting ? "Authenticating..." : "Sign In"}</span>
            </button>
          </form>

          <div className="mt-5 pt-4 border-t border-slate-200 dark:border-slate-800">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-2">
              Fictional Local Demo Accounts (Click to Fill)
            </p>
            <div className="space-y-1.5 max-h-48 overflow-y-auto">
              {DEMO_ACCOUNTS.map((acc) => (
                <button
                  key={acc.username}
                  type="button"
                  onClick={() => {
                    setUsername(acc.username);
                    setPassword(acc.password);
                  }}
                  className="w-full text-left px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-teal-400 hover:bg-teal-50/40 dark:hover:bg-teal-950/30 transition flex items-center justify-between"
                >
                  <div>
                    <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">{acc.label}</div>
                    <div className="text-[10px] text-slate-500">{acc.desc}</div>
                  </div>
                  <span className="text-[11px] font-mono text-teal-700 dark:text-teal-400 font-semibold">{acc.username}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
