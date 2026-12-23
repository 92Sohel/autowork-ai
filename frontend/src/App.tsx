import React, { useEffect, useState } from "react";
import { apiRequest, getToken, setToken } from "./api";

type PageKey =
  | "overview" | "resumes" | "profile" | "jobs" | "freelance" | "matching"
  | "tracker" | "generator" | "platforms" | "ollama" | "automation"
  | "logs" | "notifications" | "cloud";

const NAV_ITEMS: [PageKey, string][] = [
  ["overview", "Overview"],
  ["resumes", "Resume Management"],
  ["profile", "Candidate Profile"],
  ["jobs", "Job Discovery"],
  ["freelance", "Freelance Projects"],
  ["matching", "AI Job Matching"],
  ["tracker", "Application Tracker"],
  ["generator", "Cover Letter & Proposals"],
  ["platforms", "Website Integrations"],
  ["ollama", "Ollama Configuration"],
  ["automation", "Automation Settings"],
  ["logs", "Activity Logs"],
  ["notifications", "Notifications"],
  ["cloud", "Cloud Server Status"],
];

export default function App() {
  const [token, setAuthToken] = useState<string>(getToken());
  const [email, setEmail] = useState("admin@autowork.local");
  const [password, setPassword] = useState("ChangeMe123!");
  const [authErr, setAuthErr] = useState("");
  const [page, setPage] = useState<PageKey>("overview");
  const [overview, setOverview] = useState<any>(null);
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");

  async function refreshOverview() {
    if (!token) return;
    try {
      const ov = await apiRequest("/api/overview");
      setOverview(ov);
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function loadPage(p: PageKey) {
    setPage(p);
    setError("");
    const endpoints: Record<PageKey, string> = {
      overview: "/api/overview",
      resumes: "/api/resumes/intelligence",
      profile: "/api/profile/master",
      jobs: "/api/jobs?page_size=30",
      freelance: "/api/jobs?is_freelance=true&page_size=30",
      matching: "/api/jobs?sort=score_desc&page_size=30",
      tracker: "/api/applications?page_size=40",
      generator: "/api/resumes",
      platforms: "/api/platforms",
      ollama: "/api/ollama/status",
      automation: "/api/automation/settings",
      logs: "/api/logs?limit=50",
      notifications: "/api/notifications",
      cloud: "/api/system/status",
    };
    try {
      const res = await apiRequest(endpoints[p]);
      setData(res);
    } catch (e: any) {
      setError(e.message);
    }
  }

  useEffect(() => {
    if (token) {
      refreshOverview();
      loadPage(page);
    }
  }, [token]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setAuthErr("");
    try {
      const res = await apiRequest("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setToken(res.access_token);
      setAuthToken(res.access_token);
    } catch (err: any) {
      setAuthErr(err.message);
    }
  }

  async function handleEmergencyStop() {
    const next = !(overview?.automation?.emergency_stop);
    await apiRequest("/api/automation/emergency-stop", {
      method: "POST",
      body: JSON.stringify({ stop: next }),
    });
    await refreshOverview();
  }

  if (!token) {
    return (
      <div className="auth-overlay">
        <div className="auth-card">
          <div className="brand-lockup">
            <div className="brand-mark">AW</div>
            <div>
              <h1>AutoWork AI</h1>
              <p>React + TypeScript Cloud Dashboard</p>
            </div>
          </div>
          {authErr && <div className="alert alert-error">{authErr}</div>}
          <form onSubmit={handleLogin}>
            <label>Email<input value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
            <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
            <button type="submit" className="btn btn-primary btn-block">Sign In</button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark">AW</div>
          <div>
            <div className="brand-name">AutoWork AI</div>
            <div className="brand-sub">Remote-Only · India</div>
          </div>
        </div>
        <nav className="nav-menu">
          {NAV_ITEMS.map(([k, lbl]) => (
            <button key={k} className={`nav-item ${page === k ? "active" : ""}`} onClick={() => loadPage(k)}>
              {lbl}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <button className="btn btn-ghost btn-block" onClick={() => { setToken(""); setAuthToken(""); }}>Sign Out</button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div>
            <h2>{NAV_ITEMS.find(([k]) => k === page)?.[1]}</h2>
            <p className="muted">Decoupled React + TypeScript Frontend connected to FastAPI</p>
          </div>
          <div className="topbar-actions">
            <span className={`status-chip ${overview?.ollama?.connected ? "chip-ok" : "chip-danger"}`}>
              Ollama: {overview?.ollama?.connected ? (overview.ollama.configured_model || "Connected") : "Disconnected"}
            </span>
            <button
              className={`btn ${overview?.automation?.emergency_stop ? "btn-success" : "btn-danger"}`}
              onClick={handleEmergencyStop}
            >
              {overview?.automation?.emergency_stop ? "RESUME AGENT" : "EMERGENCY STOP"}
            </button>
          </div>
        </header>

        <main className="content-area">
          {error && <div className="alert alert-error">{error}</div>}
          {page === "overview" && overview && (
            <div className="grid grid-4">
              <div className="card stat-card"><div className="stat-label">Resumes</div><div className="stat-value">{overview.metrics.total_resumes}</div></div>
              <div className="card stat-card"><div className="stat-label">Opportunities</div><div className="stat-value">{overview.metrics.total_opportunities}</div></div>
              <div className="card stat-card"><div className="stat-label">Eligible</div><div className="stat-value">{overview.metrics.eligible_opportunities}</div></div>
              <div className="card stat-card"><div className="stat-label">Submitted</div><div className="stat-value">{overview.metrics.applications_submitted}</div></div>
            </div>
          )}
          {page !== "overview" && (
            <div className="card">
              <div className="card-header">
                <h3>Live API Data — {NAV_ITEMS.find(([k]) => k === page)?.[1]}</h3>
                <button className="btn btn-sm btn-primary" onClick={() => loadPage(page)}>Refresh</button>
              </div>
              <pre className="pre-box">{JSON.stringify(data, null, 2)}</pre>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
