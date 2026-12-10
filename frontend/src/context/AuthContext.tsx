import React, { createContext, useContext, useEffect, useState } from "react";
import { apiFetch, getStoredToken, setStoredToken } from "../api/client";
import type { AuthUser, TokenResponse } from "../types";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  enterDemoSession: () => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(() => {
    const raw = localStorage.getItem("medrelay_user");
    return raw ? (JSON.parse(raw) as AuthUser) : null;
  });
  const [loading, setLoading] = useState<boolean>(!!getStoredToken());

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setLoading(false);
      return;
    }
    apiFetch<AuthUser>("/api/auth/me")
      .then((u) => {
        setUser(u);
        localStorage.setItem("medrelay_user", JSON.stringify(u));
      })
      .catch((error) => {
        if (error instanceof TypeError && getStoredToken()) return;
        setUser(null);
        setStoredToken(null);
        localStorage.removeItem("medrelay_user");
      })
      .finally(() => setLoading(false));
  }, []);

  const login = async (username: string, password: string) => {
    const res = await apiFetch<TokenResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    setStoredToken(res.access_token);
    const u: AuthUser = {
      username: res.username,
      full_name: res.full_name,
      role: res.role,
      facility_id: res.facility_id,
    };
    setUser(u);
    localStorage.setItem("medrelay_user", JSON.stringify(u));
  };

  const enterDemoSession = async () => {
    const res = await apiFetch<TokenResponse>("/api/auth/demo-session", {
      method: "POST",
      body: JSON.stringify({ persona: "judge_reviewer" }),
    });
    setStoredToken(res.access_token);
    const u: AuthUser = {
      username: res.username,
      full_name: res.full_name,
      role: res.role,
      facility_id: res.facility_id,
    };
    setUser(u);
    localStorage.setItem("medrelay_user", JSON.stringify(u));
  };

  const logout = () => {
    setStoredToken(null);
    localStorage.removeItem("medrelay_user");
    setUser(null);
  };

  return <AuthContext.Provider value={{ user, loading, login, enterDemoSession, logout }}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
