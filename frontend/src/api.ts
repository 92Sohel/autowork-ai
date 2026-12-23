const API_BASE = (import.meta.env.VITE_API_URL as string | undefined) || "";

export function getToken(): string {
  return localStorage.getItem("aw_token") || "";
}

export function setToken(token: string) {
  if (token) localStorage.setItem("aw_token", token);
  else localStorage.removeItem("aw_token");
}

export async function apiRequest<T = any>(path: string, opts: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers as Record<string, string>) };
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === "string" && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const resp = await fetch(`${API_BASE}${path}`, { ...opts, headers });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(data.detail || `API Error (${resp.status})`);
  }
  return data as T;
}
