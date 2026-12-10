import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bot, Send, ShieldCheck, Wrench } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";
import { PageHeader } from "../components/Badges";
import { useThemeLang } from "../context/ThemeLanguageContext";

interface CopilotStatus {
  gemini_configured: boolean;
  gemini_model: string;
  active_mode: string;
  supported_languages: string[];
  authorized_tools_count: number;
  gemini_budget?: {
    total_requests_used: number;
    max_total_requests: number;
    remaining_requests: number;
  };
}

interface ChatTurn {
  role: "user" | "assistant";
  text: string;
  mode?: string;
  tools?: string[];
  evidence?: Record<string, unknown>;
  recommendations?: Array<{ label: string; route: string }>;
}

const SUGGESTED_QUESTIONS = [
  "Which rural hospitals may face medicine shortages next week?",
  "Why can't West Godavari District Hospital (F002) donate more medicines?",
  "What happens if medicine demand in Godavari Rural PHC (F001) increases by 60 percent?",
  "Which medicines can be rescued before expiry?",
  "Compare cost-first and equity-first allocations for M001.",
  "What happens if a cyclone blocks transportation route R-F003-F001?",
  "Generate a regional medicine supply impact report for M001.",
];

export const CopilotPage: React.FC = () => {
  const { language } = useThemeLang();
  const [status, setStatus] = useState<CopilotStatus | null>(null);
  const [query, setQuery] = useState("");
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<CopilotStatus>("/api/copilot/status", { signal: controller.signal })
      .then((res) => {
        if (!controller.signal.aborted) setStatus(res);
      })
      .catch((e) => {
        if (!isAbortError(e)) setError((prev) => prev || getErrorMessage(e, "Unable to fetch Copilot status"));
      });
    return () => controller.abort();
  }, []);

  const ask = async (qText: string) => {
    const clean = qText.trim();
    if (!clean || loading) return;
    setError(null);
    setTurns((prev) => [...prev, { role: "user", text: clean }]);
    setQuery("");
    setLoading(true);
    try {
      const res = await apiFetch<{
        mode: string;
        tools_executed: string[];
        answer: string;
        evidence: Record<string, unknown>;
        recommendations: Array<{ label: string; route: string }>;
      }>("/api/copilot/ask", {
        method: "POST",
        body: JSON.stringify({ query: clean, language }),
      });
      setTurns((prev) => [
        ...prev,
        {
          role: "assistant",
          text: res.answer,
          mode: res.mode,
          tools: res.tools_executed,
          evidence: res.evidence,
          recommendations: res.recommendations,
        },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Copilot query failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <PageHeader
        title="Supply Intelligence Copilot"
        subtitle="Controlled tool-grounded assistant with Gemini free-tier support and deterministic offline fallback"
        actions={
          status && (
            <span className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-teal-200 dark:border-teal-800 bg-teal-50 dark:bg-teal-950 text-xs font-semibold text-teal-800 dark:text-teal-300">
              <ShieldCheck className="w-3.5 h-3.5" />
              {status.gemini_configured
                ? `Gemini (${status.gemini_model} · ${status.gemini_budget?.remaining_requests ?? 0}/${status.gemini_budget?.max_total_requests ?? 25} left)`
                : "Offline Deterministic Mode"}{" "}
              • {status.authorized_tools_count} Validated Tools
            </span>
          )
        }
      />

      <div className="grid lg:grid-cols-3 gap-6">
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 space-y-3 h-fit">
          <h2 className="text-sm font-bold">Suggested Questions</h2>
          <div className="space-y-2">
            {SUGGESTED_QUESTIONS.map((q) => (
              <button
                key={q}
                onClick={() => ask(q)}
                className="w-full text-left p-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-teal-500 text-xs transition"
              >
                {q}
              </button>
            ))}
          </div>
          <div className="pt-3 border-t border-slate-200 dark:border-slate-800 text-[11px] text-slate-500 dark:text-slate-400">
            Security policy: Copilot cannot approve transfers, modify inventory, place POs, or bypass safety checks.
          </div>
        </div>

        <div className="lg:col-span-2 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl p-5 flex flex-col min-h-[540px]">
          <div className="flex-1 space-y-4 overflow-y-auto mb-4">
            {turns.length === 0 && (
              <div className="text-center py-16 text-slate-500 dark:text-slate-400 text-sm">
                <Bot className="w-10 h-10 mx-auto mb-3 text-teal-600" />
                Ask a supply question or click a prompt on the left. Every answer executes real backend tools.
              </div>
            )}
            {turns.map((turn, idx) => (
              <div
                key={idx}
                className={`p-4 rounded-xl text-xs ${
                  turn.role === "user"
                    ? "bg-navy-900 text-white ml-12"
                    : "bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 mr-6"
                }`}
              >
                {turn.role === "assistant" && turn.tools && (
                  <div className="flex flex-wrap items-center gap-1.5 mb-2">
                    <span className="text-[10px] uppercase font-bold text-teal-700 dark:text-teal-300">
                      [{turn.mode}]
                    </span>
                    {turn.tools.map((tool) => (
                      <span
                        key={tool}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 font-mono text-[10px]"
                      >
                        <Wrench className="w-2.5 h-2.5 text-teal-600" />
                        {tool}
                      </span>
                    ))}
                  </div>
                )}
                <div className="whitespace-pre-line leading-relaxed">{turn.text}</div>
                {turn.recommendations && turn.recommendations.length > 0 && (
                  <div className="flex flex-wrap gap-2 mt-3">
                    {turn.recommendations.map((r) => (
                      <Link
                        key={r.route}
                        to={r.route}
                        className="px-2.5 py-1 rounded-lg bg-teal-700 text-white text-[11px] font-semibold hover:bg-teal-800"
                      >
                        {r.label} &rarr;
                      </Link>
                    ))}
                  </div>
                )}
              </div>
            ))}
            {loading && <div className="text-xs text-teal-700 dark:text-teal-400 font-semibold">Executing validated backend tools...</div>}
            {error && <div className="text-xs text-red-600 dark:text-red-400 font-semibold">{error}</div>}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              ask(query);
            }}
            className="flex gap-2 pt-3 border-t border-slate-200 dark:border-slate-800"
          >
            <input
              aria-label="Ask Supply Intelligence Copilot"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask about shortages, donor limits, cyclone disruption, or equity vs cost..."
              className="flex-1 px-3.5 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs focus:outline-none focus:ring-2 focus:ring-teal-500"
            />
            <button
              type="submit"
              disabled={loading}
              className="px-4 py-2.5 rounded-lg bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold inline-flex items-center gap-1.5"
            >
              <Send className="w-3.5 h-3.5" />
              <span>Ask</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};
