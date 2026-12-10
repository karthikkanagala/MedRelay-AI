import React, { useEffect, useState } from "react";
import { apiFetch } from "../api/client";
import { ErrorPanel, LoadingPanel, PageHeader } from "../components/Badges";

interface AuditEntry {
  id: number;
  timestamp: string;
  actor: string;
  role: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
}

export const AuditPage: React.FC = () => {
  const [logs, setLogs] = useState<AuditEntry[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<AuditEntry[]>("/api/audit-logs?limit=200")
      .then(setLogs)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const filtered = logs.filter(
    (l) =>
      !search ||
      l.action.toLowerCase().includes(search.toLowerCase()) ||
      l.actor.toLowerCase().includes(search.toLowerCase()) ||
      l.entity_id.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div>
      <PageHeader
        title="Audit History"
        subtitle="Immutable governance trail of dataset imports, optimizations, approvals, reservations, recalls, and simulations"
        actions={
          <input
            aria-label="Filter audit logs by actor, action, or entity ID"
            type="text"
            placeholder="Filter by actor, action, or ID..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="px-3.5 py-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-xs w-64"
          />
        }
      />

      {error && <ErrorPanel message={error} />}
      {loading && <LoadingPanel label="Loading audit log..." />}

      {!loading && (
        <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-xl shadow-sm overflow-hidden">
          <div tabIndex={0} role="region" aria-label="Audit history table" className="overflow-x-auto focus:outline-none focus:ring-2 focus:ring-teal-500">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 dark:bg-slate-800 border-b border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 uppercase">
                <tr>
                  <th className="py-3 px-4">ID</th>
                  <th className="py-3 px-3">Timestamp (UTC)</th>
                  <th className="py-3 px-3">Actor / Role</th>
                  <th className="py-3 px-3">Action</th>
                  <th className="py-3 px-3">Entity</th>
                  <th className="py-3 px-4">Details</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {filtered.map((l) => (
                  <tr key={l.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/60">
                    <td className="py-2.5 px-4 font-mono text-slate-500 dark:text-slate-400">#{l.id}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-600 dark:text-slate-400">{l.timestamp.slice(0, 19).replace("T", " ")}</td>
                    <td className="py-2.5 px-3">
                      <span className="font-semibold text-slate-900 dark:text-white">{l.actor}</span>{" "}
                      <span className="text-[11px] uppercase text-teal-700 dark:text-teal-400">({l.role})</span>
                    </td>
                    <td className="py-2.5 px-3 font-mono font-semibold text-slate-800 dark:text-slate-200">{l.action}</td>
                    <td className="py-2.5 px-3 font-mono">
                      {l.entity_type}: {l.entity_id}
                    </td>
                    <td className="py-2.5 px-4 font-mono text-[11px] text-slate-500 dark:text-slate-400 max-w-md truncate">
                      {JSON.stringify(l.details)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
