import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, Lock, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { isAbortError } from "../api/client";

export const LoginPage: React.FC = () => {
  const { login, enterDemoSession } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [demoEnabled, setDemoEnabled] = useState<boolean>(() => {
    const cached = sessionStorage.getItem("medrelay_demo_enabled");
    return cached === null ? true : cached === "true";
  });
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (sessionStorage.getItem("medrelay_demo_enabled") !== null) {
      return;
    }
    const controller = new AbortController();
    const base = import.meta.env.VITE_API_BASE_URL || "";
    fetch(`${base}/api/health`, { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!controller.signal.aborted && data && typeof data.demo_mode_enabled === "boolean") {
          sessionStorage.setItem("medrelay_demo_enabled", String(data.demo_mode_enabled));
          setDemoEnabled(data.demo_mode_enabled);
        }
      })
      .catch((err) => {
        if (!isAbortError(err)) {
          // Non-fatal health probe failure preserves default demo availability toggle
          setDemoEnabled(false);
        }
      });
    return () => {
      controller.abort();
    };
  }, []);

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

  const handleDemoEntry = async () => {
    setError(null);
    setSubmitting(true);
    try {
      await enterDemoSession();
      navigate("/command-centre");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to start demonstration session");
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
              <span>Offline-first intelligence • Optional cloud AI assistance</span>
            </div>
            <div className="flex items-center gap-2">
              <UserCheck className="w-4 h-4 text-teal-300 shrink-0" />
              <span>Synthetic demonstration environment • Isolated demo sandbox preserves shared state</span>
            </div>
          </div>
        </div>

        <div className="p-8">
          <h3 className="text-xl font-bold text-slate-900 dark:text-white">Sign in to Command Centre</h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 mb-5">
            Simulation Date: <span className="font-semibold text-slate-700 dark:text-slate-300">08/12/2026 IST</span>
          </p>

          {error && (
            <div role="alert" className="mb-4 p-3 rounded-lg bg-red-50 border border-red-200 text-xs font-medium text-red-700">{error}</div>
          )}

          {demoEnabled && (
            <div className="mb-5 p-4 rounded-xl bg-teal-50 dark:bg-teal-950/40 border border-teal-200 dark:border-teal-800 space-y-2.5">
              <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-teal-800 dark:text-teal-300">
                <Sparkles className="w-4 h-4" />
                <span>Interactive Product Demo</span>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
                Starts a short-lived (60m), session-isolated synthetic sandbox across all 5 core capabilities without exposing or granting admin privileges.
              </p>
              <button
                type="button"
                onClick={handleDemoEntry}
                disabled={submitting}
                className="w-full py-2.5 px-4 rounded-lg bg-teal-700 hover:bg-teal-800 text-white font-semibold text-sm flex items-center justify-center gap-2 transition disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-teal-500 focus:ring-offset-2"
              >
                <span>{submitting ? "Launching Demo..." : "Launch Interactive Demo"}</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          )}

          <div className="pt-4 border-t border-slate-200 dark:border-slate-800">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400 mb-3">
              Authorized Operator Sign-In
            </p>
            <form onSubmit={handleSubmit} className="space-y-3.5">
              <div>
                <label htmlFor="login-username" className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Username</label>
                <input
                  id="login-username"
                  type="text"
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="Enter operator username"
                  required
                  className="w-full px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>
              <div>
                <label htmlFor="login-password" className="block text-xs font-semibold text-slate-700 dark:text-slate-300 mb-1">Password</label>
                <input
                  id="login-password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter configured password"
                  required
                  className="w-full px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-sm focus:outline-none focus:ring-2 focus:ring-teal-500"
                />
              </div>
              <button
                type="submit"
                disabled={submitting}
                className="w-full py-2.5 px-4 rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-900 dark:bg-slate-800 hover:bg-slate-800 dark:hover:bg-slate-700 text-white font-semibold text-sm flex items-center justify-center gap-2 transition disabled:opacity-60"
              >
                <Lock className="w-4 h-4" />
                <span>{submitting ? "Authenticating..." : "Sign In"}</span>
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
};
