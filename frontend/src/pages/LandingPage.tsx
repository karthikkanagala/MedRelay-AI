import React from "react";
import { Link } from "react-router-dom";
import { Activity, ArrowRight, Bot, FlaskConical, Moon, ShieldAlert, ShieldCheck, ShoppingCart, Sun, TrendingUp } from "lucide-react";
import { useThemeLang } from "../context/ThemeLanguageContext";

export const LandingPage: React.FC = () => {
  const { theme, toggleTheme } = useThemeLang();
  const pillars = [
    { icon: TrendingUp, title: "Predictive Stockout Intelligence", desc: "Chronological CPU XGBoost & baselines, censored demand estimation, and seeded Monte Carlo countdowns." },
    { icon: ShieldAlert, title: "ExpiryShield Intelligence", desc: "FEFO batch consumption, rescue deadlines, root-cause diagnosis, and destination burn verification." },
    { icon: Activity, title: "RippleGuard & EquityAI", desc: "OR-Tools CP-SAT optimization enforcing donor emergency reserves, rural fairness, and Plan B recovery." },
    { icon: ShoppingCart, title: "Procurement & Suppliers", desc: "Delivery reliability scoring, lead-time delay prediction, collaborative pooling, and budget allocation." },
    { icon: Bot, title: "Decision Intelligence & Copilot", desc: "RootLens drivers, feature attribution, independent safety validation, and offline-capable Supply Copilot." },
    { icon: FlaskConical, title: "CrisisTwin War Room", desc: "Isolated Andhra Pradesh cyclone, monsoon flood, outbreak surge, and supplier failure stress-testing." },
  ];

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
      <header className="bg-navy-900 text-white border-b border-navy-700">
        <div className="max-w-6xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <svg viewBox="0 0 36 36" className="w-9 h-9" aria-hidden="true">
              <rect width="36" height="36" rx="10" fill="#0D9488" />
              <path d="M7 19h5l3-7 4 13 3-8 2 2h5" fill="none" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <div>
              <div className="font-bold text-base">MedRelay AI</div>
              <div className="text-[11px] text-teal-300">Predict. Redistribute. Prevent.</div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={toggleTheme}
              className="p-2 rounded-lg border border-navy-700 hover:bg-navy-800 text-slate-200"
              aria-label="Toggle color theme"
            >
              {theme === "dark" ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4" />}
            </button>
            <Link to="/login" className="px-4 py-2 rounded-lg text-xs font-semibold text-slate-200 hover:text-white">
              Sign In
            </Link>
            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-500 text-xs font-bold text-white transition"
            >
              <span>Launch Demo</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-6 py-12 space-y-14">
        <section className="grid lg:grid-cols-12 gap-8 items-center">
          <div className="lg:col-span-7 space-y-5">
            <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-teal-50 dark:bg-teal-950 border border-teal-200 dark:border-teal-800 text-xs font-semibold text-teal-800 dark:text-teal-300">
              Fictional Andhra Pradesh / Godavari Network • ₹0 Offline Intelligence
            </span>
            <h1 className="text-4xl font-extrabold tracking-tight text-slate-900 dark:text-white leading-tight">
              Prevent medicine shortages and expiry wastage across regional healthcare networks.
            </h1>
            <p className="text-base text-slate-600 dark:text-slate-300 leading-relaxed">
              MedRelay AI combines leak-free demand forecasting, FEFO expiry rescue, Google OR-Tools CP-SAT redistribution,
              and independent safety verification so primary health centres and district hospitals never run dry while nearby batches expire.
            </p>
            <div className="flex flex-wrap gap-3">
              <Link
                to="/login"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-teal-600 hover:bg-teal-700 text-white font-bold text-sm transition"
              >
                <span>Launch M001 ORS Interactive Demo</span>
                <ArrowRight className="w-4 h-4" />
              </Link>
              <Link
                to="/command-centre"
                className="inline-flex items-center gap-2 px-5 py-3 rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-sm font-semibold"
              >
                <span>Open Command Centre</span>
              </Link>
            </div>
          </div>

          <div className="lg:col-span-5 bg-navy-900 text-white rounded-2xl p-6 border border-navy-700 space-y-4 shadow-xl">
            <div className="text-xs font-bold uppercase tracking-wider text-teal-300">12-Stage Intelligence Pipeline</div>
            <ol className="space-y-2 text-xs text-slate-200">
              <li>1. Validate Inventory &amp; TrustStock Scores (0–100)</li>
              <li>2. Predict Shortages (XGBoost + 500 Monte Carlo Runs)</li>
              <li>3. Detect FEFO Expiry Risk &amp; Rescue Deadlines</li>
              <li>4. Identify Safe Donor Surplus (RippleGuard Buffer)</li>
              <li>5. Optimize Transfers (OR-Tools: Shortage / Cost / Equity)</li>
              <li>6. Evaluate Budget-Aware &amp; Pooled Procurement</li>
              <li>7. Verify Independent Safety Checks &amp; Queue Human Approval</li>
            </ol>
            <div className="pt-3 border-t border-navy-700 text-[11px] text-slate-400">
              Simulation Reference Clock: 08/12/2026 • 15 Simulated Facilities • 30 Essential Medicines
            </div>
          </div>
        </section>

        <section>
          <h2 className="text-xl font-bold mb-6">Five Core Pillars &amp; Signature Innovations</h2>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
            {pillars.map(({ icon: Icon, title, desc }) => (
              <div key={title} className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm">
                <div className="w-9 h-9 rounded-lg bg-teal-50 dark:bg-teal-950 text-teal-700 dark:text-teal-300 flex items-center justify-center mb-3">
                  <Icon className="w-5 h-5" />
                </div>
                <h3 className="text-sm font-bold mb-1.5">{title}</h3>
                <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">{desc}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="bg-amber-50 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-800 rounded-xl p-5 flex items-start gap-3 text-xs text-amber-900 dark:text-amber-200">
          <ShieldCheck className="w-5 h-5 shrink-0 mt-0.5" />
          <div>
            <span className="font-bold">Temporary Synthetic Demo &amp; Non-Clinical Disclaimer:</span> All healthcare facilities
            (e.g., Godavari Rural PHC, West Godavari District Hospital, Bhimavaram CHC), suppliers, stock levels, and transfers are fictional simulations.
            This hosted application is a temporary synthetic demonstration using shared ephemeral SQLite storage—runtime inventory or transfer changes are
            protected by atomic transactions against corruption, but may be lost and restored to the seed snapshot when the server restarts.
            MedRelay AI does not report real hospital shortages, does not claim lives saved, and is not a clinical or regulatory certificate.
          </div>
        </section>
      </main>
    </div>
  );
};
