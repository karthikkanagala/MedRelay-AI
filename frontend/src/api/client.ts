const API_BASE = import.meta.env.VITE_API_BASE_URL || "";

export function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

export function getErrorMessage(err: unknown, fallback = "Unexpected request failure"): string {
  if (err instanceof Error && err.message.trim()) return err.message;
  return fallback;
}

export function getStoredToken(): string | null {
  return localStorage.getItem("medrelay_token");
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem("medrelay_token", token);
  } else {
    localStorage.removeItem("medrelay_token");
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers || {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (res.status === 401) {
    setStoredToken(null);
    localStorage.removeItem("medrelay_user");
    if (!window.location.pathname.startsWith("/login")) {
      window.location.href = "/login";
    }
    throw new Error("Session expired or unauthorized");
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (typeof err.detail === "string") msg = err.detail;
      else if (err.detail?.message) msg = `${err.detail.message}: ${(err.detail.violations || []).join("; ")}`;
    } catch {
      // ignore json parse error
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}
