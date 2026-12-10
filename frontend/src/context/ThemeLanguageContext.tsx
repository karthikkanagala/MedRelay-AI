import React, { createContext, useContext, useEffect, useState } from "react";

export type Language = "en" | "te" | "hi";
export type ThemeMode = "light" | "dark";

const DICT: Record<Language, Record<string, string>> = {
  en: {
    commandCentre: "Command Centre",
    healthcareNetwork: "Healthcare Network",
    inventory: "Medicine Inventory",
    predictive: "Predictive Intelligence",
    expiryShield: "ExpiryShield",
    redistribution: "RippleGuard Redistribution",
    equityAi: "EquityAI Policy Compare",
    procurement: "Procurement & Suppliers",
    crisisTwin: "CrisisTwin War Room",
    copilot: "Supply Copilot",
    trustStock: "TrustStock & SmartImport",
    impact: "ImpactProof",
    atlas: "Shortage Atlas",
    approvals: "Approvals & Safety",
    audit: "Audit History",
    settings: "Guided Demo & Settings",
    simClock: "Sim Clock: 08/12/2026 IST",
    syntheticBanner: "Synthetic Demonstration Environment (AP / Godavari) — Runtime changes reset on server restart",
  },
  te: {
    commandCentre: "కమాండ్ సెంటర్ (Command Centre)",
    healthcareNetwork: "ఆసుపత్రి నెట్‌వర్క్ (Network)",
    inventory: "మందుల నిల్వలు (Inventory)",
    predictive: "కొరత అంచనా (Predictive)",
    expiryShield: "గడువు రక్షణ (ExpiryShield)",
    redistribution: "సరఫరా పునఃపంపిణీ (RippleGuard)",
    equityAi: "సమానత్వ విధానం (EquityAI)",
    procurement: "కొనుగోలు ప్రణాళిక (Procurement)",
    crisisTwin: "సంక్షోభ అనుకరణ (CrisisTwin)",
    copilot: "సహాయక Copilot",
    trustStock: "డేటా నమ్మకం (TrustStock)",
    impact: "ప్రభావ నివేదిక (ImpactProof)",
    atlas: "కొరత అట్లాస్ (Atlas)",
    approvals: "ఆమోదాలు & భద్రత (Approvals)",
    audit: "ఆడిట్ చరిత్ర (Audit)",
    settings: "డెమో & సెట్టింగ్స్",
    simClock: "సిమ్యులేషన్ తేదీ: 08/12/2026 IST",
    syntheticBanner: "కల్పిత ఆంధ్రప్రదేశ్ / గోదావరి ఆరోగ్య నెట్‌వర్క్ (Simulated Data)",
  },
  hi: {
    commandCentre: "कमांड सेंटर (Command Centre)",
    healthcareNetwork: "स्वास्थ्य नेटवर्क (Network)",
    inventory: "दवा इन्वेंटरी (Inventory)",
    predictive: "कमी पूर्वानुमान (Predictive)",
    expiryShield: "एक्सपायरी शील्ड (ExpiryShield)",
    redistribution: "पुनर्वितरण (RippleGuard)",
    equityAi: "समानता नीति (EquityAI)",
    procurement: "खरीद और आपूर्तिकर्ता (Procurement)",
    crisisTwin: "आपातकालीन वॉर रूम (CrisisTwin)",
    copilot: "सप्लाई कोपायलट (Copilot)",
    trustStock: "ट्रस्टस्टॉक (TrustStock)",
    impact: "प्रभाव विश्लेषण (ImpactProof)",
    atlas: "कमी एटलस (Atlas)",
    approvals: "अनुमोदन और सुरक्षा (Approvals)",
    audit: "ऑडिट इतिहास (Audit)",
    settings: "गाइडेड डेमो और सेटिंग्स",
    simClock: "सिमुलेशन दिनांक: 08/12/2026 IST",
    syntheticBanner: "काल्पनिक आंध्र प्रदेश / गोदावरी स्वास्थ्य नेटवर्क (Simulated Data)",
  },
};

interface ThemeLangValue {
  theme: ThemeMode;
  toggleTheme: () => void;
  language: Language;
  setLanguage: (l: Language) => void;
  t: (key: string) => string;
}

const ThemeLangContext = createContext<ThemeLangValue | null>(null);

export const ThemeLangProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [theme, setTheme] = useState<ThemeMode>(() => (localStorage.getItem("medrelay_theme") as ThemeMode) || "light");
  const [language, setLanguageState] = useState<Language>(() => (localStorage.getItem("medrelay_lang") as Language) || "en");

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") root.classList.add("dark");
    else root.classList.remove("dark");
    localStorage.setItem("medrelay_theme", theme);
  }, [theme]);

  const toggleTheme = () => setTheme((prev) => (prev === "light" ? "dark" : "light"));
  const setLanguage = (l: Language) => {
    setLanguageState(l);
    localStorage.setItem("medrelay_lang", l);
  };
  const t = (key: string) => DICT[language]?.[key] || DICT.en[key] || key;

  return (
    <ThemeLangContext.Provider value={{ theme, toggleTheme, language, setLanguage, t }}>
      {children}
    </ThemeLangContext.Provider>
  );
};

export function useThemeLang(): ThemeLangValue {
  const ctx = useContext(ThemeLangContext);
  if (!ctx) throw new Error("useThemeLang must be inside ThemeLangProvider");
  return ctx;
}
