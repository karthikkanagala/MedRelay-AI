import React, { useEffect, useRef, useState } from "react";
import { Search } from "lucide-react";
import { apiFetch, getErrorMessage, isAbortError } from "../api/client";

export interface SearchHit {
  id: string;
  label: string;
  sub: string;
  route: string;
}

export interface SearchResults {
  facilities: SearchHit[];
  medicines: SearchHit[];
  batches: SearchHit[];
}

interface CommandPaletteModalProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (route: string) => void;
  restoreFocusTo: React.RefObject<HTMLButtonElement | null>;
}

const QUICK_ROUTES = [
  { label: "M001 ORS Redistribution", to: "/redistribution" },
  { label: "EquityAI Policy Compare", to: "/equity" },
  { label: "CrisisTwin War Room", to: "/crisistwin" },
  { label: "Ask Supply Copilot", to: "/copilot" },
  { label: "TrustStock & SmartImport", to: "/truststock" },
  { label: "Guided Product Tour", to: "/settings" },
];

export const CommandPaletteModal: React.FC<CommandPaletteModalProps> = ({
  open,
  onClose,
  onNavigate,
  restoreFocusTo,
}) => {
  const [searchTerm, setSearchTerm] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResults | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open]);

  useEffect(() => {
    if (!open || !searchTerm.trim()) {
      setSearchResults(null);
      setSearchError(null);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      apiFetch<SearchResults>(`/api/search?q=${encodeURIComponent(searchTerm)}`, { signal: controller.signal })
        .then((res) => {
          setSearchResults(res);
          setSearchError(null);
        })
        .catch((err) => {
          if (!isAbortError(err)) {
            setSearchError(getErrorMessage(err, "Search unavailable"));
          }
        });
    }, 180);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [open, searchTerm]);

  if (!open) return null;

  const closeAndRestore = () => {
    onClose();
    requestAnimationFrame(() => restoreFocusTo.current?.focus());
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      closeAndRestore();
      return;
    }
    if (e.key !== "Tab" || !dialogRef.current) return;
    const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])'
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-start justify-center pt-20 p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) closeAndRestore();
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="command-palette-title"
        onKeyDown={handleKeyDown}
        className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl max-w-xl w-full p-4 shadow-2xl"
      >
        <h2 id="command-palette-title" className="sr-only">Command Palette Search</h2>
        <div className="flex items-center gap-2 border-b border-slate-200 dark:border-slate-800 pb-3">
          <Search className="w-4 h-4 text-slate-400" aria-hidden="true" />
          <input
            ref={inputRef}
            autoFocus
            aria-label="Search facilities, medicines, or batches"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Search facilities (Godavari, F001), medicines (ORS, M001), or batches..."
            className="flex-1 bg-transparent text-sm focus:outline-none"
          />
          <button
            type="button"
            onClick={closeAndRestore}
            aria-label="ESC Close command palette"
            className="px-1.5 py-0.5 text-xs text-slate-600 dark:text-slate-300 rounded hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            ESC
          </button>
        </div>
        <div className="mt-3 max-h-72 overflow-y-auto space-y-2 text-xs">
          {searchError && (
            <div role="alert" className="p-2 rounded bg-red-50 dark:bg-red-950/30 text-red-700 dark:text-red-300">
              {searchError}
            </div>
          )}
          {!searchTerm && (
            <div className="grid grid-cols-2 gap-2">
              {QUICK_ROUTES.map((q) => (
                <button
                  type="button"
                  key={q.to}
                  onClick={() => {
                    onClose();
                    onNavigate(q.to);
                  }}
                  className="text-left p-2.5 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-teal-500 font-semibold"
                >
                  {q.label}
                </button>
              ))}
            </div>
          )}
          {searchResults &&
            [...searchResults.facilities, ...searchResults.medicines, ...searchResults.batches].map((hit) => (
              <button
                type="button"
                key={hit.id}
                onClick={() => {
                  onClose();
                  onNavigate(hit.route);
                }}
                className="w-full text-left p-2.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 flex justify-between"
              >
                <span className="font-semibold">{hit.id} — {hit.label}</span>
                <span className="text-slate-500 dark:text-slate-400">{hit.sub}</span>
              </button>
            ))}
        </div>
      </div>
    </div>
  );
};
