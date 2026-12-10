import React, { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  BarChart3,
  Bell,
  Bot,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Compass,
  FlaskConical,
  GitBranch,
  History,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Package,
  Scale,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  ShoppingCart,
  Sun,
  TrendingUp,
  X,
} from "lucide-react";
import { apiFetch } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { Language, useThemeLang } from "../context/ThemeLanguageContext";

interface SearchResults {
  facilities: Array<{ id: string; label: string; sub: string; route: string }>;
  medicines: Array<{ id: string; label: string; sub: string; route: string }>;
  batches: Array<{ id: string; label: string; sub: string; route: string }>;
}

interface NotificationItem {
  level: string;
  title: string;
  detail: string;
  route: string;
}

export const Layout: React.FC = () => {
  const { user, logout } = useAuth();
  const { theme, toggleTheme, language, setLanguage, t } = useThemeLang();
  const navigate = useNavigate();
  const location = useLocation();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResults | null>(null);
  const [notifOpen, setNotifOpen] = useState(false);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const searchTriggerRef = useRef<HTMLButtonElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);

  const NAV_GROUPS = [
    {
      title: "OVERVIEW",
      items: [
        { to: "/command-centre", label: t("commandCentre"), icon: LayoutDashboard },
        { to: "/network", label: t("healthcareNetwork"), icon: GitBranch },
      ],
    },
    {
      title: "SUPPLY INTELLIGENCE",
      items: [
        { to: "/inventory", label: t("inventory"), icon: Package },
        { to: "/predictive", label: t("predictive"), icon: TrendingUp },
        { to: "/expiry-shield", label: t("expiryShield"), icon: ShieldAlert },
        { to: "/redistribution", label: t("redistribution"), icon: Activity },
        { to: "/equity", label: t("equityAi"), icon: Scale },
        { to: "/procurement", label: t("procurement"), icon: ShoppingCart },
      ],
    },
    {
      title: "ADVANCED AI",
      items: [
        { to: "/crisistwin", label: t("crisisTwin"), icon: FlaskConical },
        { to: "/copilot", label: t("copilot"), icon: Bot },
        { to: "/truststock", label: t("trustStock"), icon: ShieldCheck },
      ],
    },
    {
      title: "IMPACT AND GOVERNANCE",
      items: [
        { to: "/impact", label: t("impact"), icon: BarChart3 },
        { to: "/atlas", label: t("atlas"), icon: Compass },
        { to: "/approvals", label: t("approvals"), icon: CheckCircle2 },
        { to: "/audit", label: t("audit"), icon: History },
        { to: "/settings", label: t("settings"), icon: Settings },
      ],
    },
  ];

  useEffect(() => {
    if (!notifOpen && notifications.length > 0) return;
    let active = true;
    apiFetch<{ count: number; items: NotificationItem[] }>("/api/notifications")
      .then((res) => {
        if (active) setNotifications(res.items || []);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [notifOpen, notifications.length]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
      } else if (e.key === "Escape") {
        setSearchOpen((wasOpen) => {
          if (wasOpen) {
            requestAnimationFrame(() => searchTriggerRef.current?.focus());
          }
          return false;
        });
        setNotifOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    if (searchOpen) {
      requestAnimationFrame(() => searchInputRef.current?.focus());
    }
  }, [searchOpen]);

  useEffect(() => {
    if (!searchTerm.trim()) {
      setSearchResults(null);
      return;
    }
    const timer = setTimeout(() => {
      apiFetch<SearchResults>(`/api/search?q=${encodeURIComponent(searchTerm)}`)
        .then(setSearchResults)
        .catch(() => {});
    }, 180);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  const currentLabel =
    NAV_GROUPS.flatMap((g) => g.items).find((item) => location.pathname.startsWith(item.to))?.label || "MedRelay AI";

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  const sidebarContent = (
    <div className={`flex flex-col h-full bg-navy-900 text-slate-100 ${collapsed ? "w-16" : "w-64"} transition-all duration-200 select-none`}>
      <div className="px-4 py-4 border-b border-navy-700/70 flex items-center justify-between gap-2">
        <Link to="/" className="flex items-center gap-2.5 min-w-0">
          <svg viewBox="0 0 36 36" className="w-8 h-8 shrink-0" aria-hidden="true">
            <rect width="36" height="36" rx="10" fill="#0D9488" />
            <path d="M7 19h5l3-7 4 13 3-8 2 2h5" fill="none" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          {!collapsed && (
            <div className="truncate">
              <div className="font-bold text-sm tracking-tight text-white">MedRelay AI</div>
              <div className="text-[10px] text-teal-300 font-medium">Predict. Redistribute. Prevent.</div>
            </div>
          )}
        </Link>
        <button
          onClick={() => setCollapsed((c) => !c)}
          aria-label={collapsed ? "Expand sidebar navigation" : "Collapse sidebar navigation"}
          className="hidden lg:inline-flex p-1 rounded hover:bg-navy-800 text-slate-300 hover:text-white focus:outline-none focus:ring-2 focus:ring-teal-400"
          title="Toggle sidebar"
        >
          {collapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto py-3 px-2.5 space-y-4">
        {NAV_GROUPS.map((group) => (
          <div key={group.title}>
            {!collapsed && (
              <div className="px-2.5 mb-1.5 text-[10px] font-bold tracking-wider uppercase text-slate-400">
                {group.title}
              </div>
            )}
            <div className="space-y-0.5">
              {group.items.map(({ to, label, icon: Icon }) => (
                <NavLink
                  key={to}
                  to={to}
                  title={label}
                  onClick={() => setMobileOpen(false)}
                  className={({ isActive }) =>
                    `flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-xs font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-teal-400 ${
                      isActive ? "bg-teal-700 text-white shadow-sm" : "text-slate-200 hover:bg-navy-800 hover:text-white"
                    }`
                  }
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  {!collapsed && <span className="truncate">{label}</span>}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      {!collapsed && (
        <div className="p-3.5 border-t border-navy-700/70 bg-navy-950/70">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-teal-300">
            <Clock className="w-3.5 h-3.5 shrink-0" />
            <span>{t("simClock")}</span>
          </div>
          <div className="text-[10px] text-slate-400 mt-1">{t("syntheticBanner")}</div>
        </div>
      )}
    </div>
  );

  return (
    <div className="min-h-screen flex bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[60] focus:px-3 focus:py-2 focus:rounded-lg focus:bg-teal-700 focus:text-white focus:text-xs focus:font-bold focus:shadow-lg"
      >
        Skip to main content
      </a>
      <aside className="hidden lg:block shrink-0 sticky top-0 h-screen">{sidebarContent}</aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="relative z-10 h-full">{sidebarContent}</div>
          <div className="flex-1 bg-slate-900/60" onClick={() => setMobileOpen(false)} />
          <button
            onClick={() => setMobileOpen(false)}
            className="absolute top-4 right-4 z-20 p-2 rounded-lg bg-white text-slate-900"
            aria-label="Close navigation"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 bg-white dark:bg-slate-900 border-b border-slate-200 dark:border-slate-800 px-2.5 sm:px-6 flex items-center justify-between sticky top-0 z-30 gap-1.5 sm:gap-3">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <button
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200"
              aria-label="Open navigation"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="hidden sm:flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 truncate">
              <Link to="/" className="hover:text-teal-700 dark:hover:text-teal-300 font-medium">MedRelay</Link>
              <span>/</span>
              <span className="font-semibold text-slate-900 dark:text-white truncate">{currentLabel}</span>
            </div>
            <span className="hidden xl:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-teal-50 dark:bg-teal-950 border border-teal-200 dark:border-teal-800 text-[11px] font-semibold text-teal-800 dark:text-teal-300">
              Demo Mode • M001 ORS (AP/Godavari)
            </span>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2">
            {/* Global Search / Ctrl+K */}
            <button
              ref={searchTriggerRef}
              onClick={() => setSearchOpen(true)}
              className="inline-flex items-center gap-2 p-2 md:px-3 md:py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-xs text-slate-700 dark:text-slate-200 hover:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500"
            >
              <Search className="w-3.5 h-3.5" aria-hidden="true" />
              <span className="sr-only md:not-sr-only">Search</span>
              <span className="sr-only"> facilities, medicines, or batches</span>
              <kbd aria-hidden="true" className="hidden md:inline px-1.5 py-0.5 text-[10px] rounded bg-white dark:bg-slate-700 border border-slate-200 dark:border-slate-600">
                Ctrl+K
              </kbd>
            </button>

            {/* Notifications */}
            <div className="relative">
              <button
                onClick={() => setNotifOpen((v) => !v)}
                aria-expanded={notifOpen}
                className="relative p-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-teal-500"
              >
                <Bell className="w-4 h-4" aria-hidden="true" />
                <span className="sr-only">Notifications</span>
                {notifications.length > 0 && (
                  <span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-red-600 text-white text-[10px] font-bold flex items-center justify-center">
                    <span aria-hidden="true">{notifications.length}</span>
                    <span className="sr-only"> ({notifications.length} unread)</span>
                  </span>
                )}
              </button>
              {notifOpen && (
                <div className="absolute right-0 mt-2 w-80 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl shadow-xl p-3 z-50">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-xs font-bold">Notifications</span>
                    <button onClick={() => setNotifOpen(false)} className="text-xs text-slate-400">Close</button>
                  </div>
                  <div className="space-y-2 max-h-72 overflow-y-auto">
                    {notifications.map((n, i) => (
                      <Link
                        key={i}
                        to={n.route}
                        onClick={() => setNotifOpen(false)}
                        className="block p-2 rounded-lg border border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800 text-xs"
                      >
                        <div className="font-semibold text-slate-900 dark:text-white">{n.title}</div>
                        <div className="text-[11px] text-slate-500">{n.detail}</div>
                      </Link>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Language Selector */}
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value as Language)}
              aria-label="Select Language"
              className="max-w-[68px] sm:max-w-none px-1.5 sm:px-2 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 text-xs font-semibold"
            >
              <option value="en">EN</option>
              <option value="te">తెలుగు (TE)</option>
              <option value="hi">हिन्दी (HI)</option>
            </select>

            {/* Theme Toggle */}
            <button
              onClick={toggleTheme}
              className="p-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
              aria-label="Toggle color theme"
            >
              {theme === "dark" ? <Sun className="w-4 h-4 text-amber-400" /> : <Moon className="w-4 h-4" />}
            </button>

            {user && (
              <div className="hidden md:block text-right px-1">
                <div className="text-xs font-semibold truncate max-w-[160px]">{user.full_name.split("(")[0].trim()}</div>
                <div className="text-[10px] uppercase font-bold text-teal-700 dark:text-teal-300">
                  {user.role} {user.facility_id ? `• ${user.facility_id}` : ""}
                </div>
              </div>
            )}

            <button
              onClick={handleLogout}
              aria-label="Sign out"
              className="inline-flex items-center gap-1 p-2 sm:px-2.5 sm:py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-semibold hover:bg-slate-100 dark:hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-teal-500"
            >
              <LogOut className="w-3.5 h-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">Sign out</span>
            </button>
          </div>
        </header>

        <main id="main-content" tabIndex={-1} className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1440px] w-full mx-auto animate-fade-in focus:outline-none">
          <Outlet />
        </main>
      </div>

      {/* Command Palette Modal */}
      {searchOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/60 flex items-start justify-center pt-20 p-4"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setSearchOpen(false);
              searchTriggerRef.current?.focus();
            }
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="command-palette-title"
            className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl max-w-xl w-full p-4 shadow-2xl"
          >
            <h2 id="command-palette-title" className="sr-only">Command Palette Search</h2>
            <div className="flex items-center gap-2 border-b border-slate-200 dark:border-slate-800 pb-3">
              <Search className="w-4 h-4 text-slate-400" aria-hidden="true" />
              <input
                ref={searchInputRef}
                autoFocus
                aria-label="Search facilities, medicines, or batches"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search facilities (Godavari, F001), medicines (ORS, M001), or batches..."
                className="flex-1 bg-transparent text-sm focus:outline-none"
              />
              <button
                onClick={() => {
                  setSearchOpen(false);
                  searchTriggerRef.current?.focus();
                }}
                aria-label="ESC Close command palette"
                className="px-1.5 py-0.5 text-xs text-slate-600 dark:text-slate-300 rounded hover:bg-slate-100 dark:hover:bg-slate-800"
              >
                ESC
              </button>
            </div>
            <div className="mt-3 max-h-72 overflow-y-auto space-y-2 text-xs">
              {!searchTerm && (
                <div className="grid grid-cols-2 gap-2">
                  {[
                    { label: "M001 ORS Redistribution", to: "/redistribution" },
                    { label: "EquityAI Policy Compare", to: "/equity" },
                    { label: "CrisisTwin War Room", to: "/crisistwin" },
                    { label: "Ask Supply Copilot", to: "/copilot" },
                    { label: "TrustStock & SmartImport", to: "/truststock" },
                    { label: "Guided Product Tour", to: "/settings" },
                  ].map((q) => (
                    <button
                      key={q.to}
                      onClick={() => {
                        setSearchOpen(false);
                        navigate(q.to);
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
                    key={hit.id}
                    onClick={() => {
                      setSearchOpen(false);
                      navigate(hit.route);
                    }}
                    className="w-full text-left p-2.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 flex justify-between"
                  >
                    <span className="font-semibold">{hit.id} — {hit.label}</span>
                    <span className="text-slate-500">{hit.sub}</span>
                  </button>
                ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
