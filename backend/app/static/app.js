/* AutoWork AI — Complete Live SaaS Dashboard (zero-build JS talking to FastAPI) */
const state = {
  token: localStorage.getItem("aw_token") || "",
  page: "overview",
  resumeTab: "list",
  emergencyStop: false,
  mode: "preparation",
  jobFilters: { q: "", category: "", india_only: false, hide_rejected: false, page: 1 },
  selectedCompare: [],
  cache: {},
};

const PAGE_META = {
  overview: ["Overview", "Real-time control center for remote employment & freelancing automation"],
  assistant: ["AI Assistant", "Ask anything about your live jobs, resumes, autonomous history, blockers & trigger actions"],
  resumes: ["Resume Management & Intelligence", "Multi-resume profiles, conflict detector, compatibility matrix & skills index"],
  profile: ["Candidate Master Profile", "Editable verified profile separate from individual uploaded resumes"],
  jobs: ["Job Discovery", "Remote-only opportunities checked for India/worldwide eligibility"],
  freelance: ["Freelance Projects", "Remote freelance contracts, AI tasks & proposal planning"],
  matching: ["AI Job Matching", "Compare every uploaded resume against every discovered opportunity"],
  tracker: ["Application Tracker", "Verified status tracking, duplicate prevention & Playwright review"],
  generator: ["Cover Letter & Proposal Generator", "Grounded, resume-isolated documents powered by Ollama"],
  platforms: ["Website Integrations", "Honest status for all 50+ job, remote, freelance & AI task platforms"],
  ollama: ["AI Providers & Models", "Google Gemini + 8 free-tier APIs + Ollama with automatic fallback"],
  automation: ["Automation Settings", "Autonomy modes, scoring weights, thresholds, schedule & guardrails"],
  logs: ["Activity Logs", "Auditable operational, security & automation events"],
  notifications: ["Notifications", "Alerts for high matches, approvals, failures & Ollama connectivity"],
  cloud: ["Cloud Server Status", "Database health, background queue, crash recovery & scheduler status"],
};

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function toast(msg, isErr = false) {
  const el = $("#toast-bar");
  el.textContent = msg;
  el.style.borderColor = isErr ? "var(--danger)" : "var(--success)";
  el.classList.remove("hidden");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.add("hidden"), 3800);
}

function openModal(title, html) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = html;
  $("#modal-backdrop").classList.remove("hidden");
}
$("#modal-close").addEventListener("click", () => $("#modal-backdrop").classList.add("hidden"));
$("#modal-backdrop").addEventListener("click", (e) => { if (e.target.id === "modal-backdrop") $("#modal-backdrop").classList.add("hidden"); });

async function api(path, opts = {}) {
  const headers = Object.assign({}, opts.headers || {});
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === "object") {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, Object.assign({}, opts, { headers }));
  if (resp.status === 401 && !path.includes("/auth/login")) {
    logout();
    throw new Error("Session expired. Please sign in again.");
  }
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.detail || `Request failed (${resp.status})`);
  return data;
}

function barClass(score) {
  return score >= 85 ? "bar-ok" : score >= 70 ? "" : score >= 55 ? "bar-warn" : "bar-bad";
}

function catBadge(cat) {
  const map = {
    excellent: ["badge-success", "Excellent"],
    strong: ["badge-info", "Strong"],
    manual_review: ["badge-warning", "Manual Review"],
    reject: ["badge-danger", "Reject"],
  };
  const [cls, lbl] = map[cat] || ["badge-muted", cat || "Unknown"];
  return `<span class="badge ${cls}">${esc(lbl)}</span>`;
}

function statusBadge(st) {
  const map = {
    working_api: "badge-success",
    working_rss: "badge-info",
    partial_browser: "badge-warning",
    manual_only: "badge-muted",
    submitted: "badge-success",
    offer: "badge-success",
    interview: "badge-info",
    prepared: "badge-info",
    awaiting_approval: "badge-warning",
    application_failed: "badge-danger",
    rejected: "badge-danger",
    rejected_by_employer: "badge-danger",
  };
  return `<span class="badge ${map[st] || "badge-muted"}">${esc(String(st || "").replace(/_/g, " "))}</span>`;
}

function updateTopbarChips(overview) {
  if (!overview) return;
  const oChip = $("#ollama-chip");
  const router = overview.ai_router;
  if (router && router.active_fallback_chain && router.active_fallback_chain.length > 0) {
    oChip.className = "status-chip chip-ok";
    oChip.textContent = `AI: ${router.primary_provider.toUpperCase()} (+${Math.max(0, router.active_fallback_chain.length - 1)} fallback)`;
  } else if (overview.ollama.connected && overview.ollama.model_available) {
    oChip.className = "status-chip chip-ok";
    oChip.textContent = `AI: Ollama (${overview.ollama.configured_model || "Connected"})`;
  } else if (overview.ollama.connected) {
    oChip.className = "status-chip chip-warn";
    oChip.textContent = `AI: Select Model`;
  } else {
    oChip.className = "status-chip chip-danger";
    oChip.textContent = `AI: Configure Provider`;
  }
  state.mode = overview.automation.global_mode;
  state.emergencyStop = overview.automation.emergency_stop;
  const mChip = $("#mode-chip");
  mChip.textContent = state.emergencyStop ? "STOPPED" : `Mode: ${state.mode.toUpperCase()}`;
  mChip.className = `status-chip ${state.emergencyStop ? "chip-danger" : state.mode === "autonomous" ? "chip-ok" : "chip-info"}`;
  const stopBtn = $("#emergency-stop-btn");
  stopBtn.textContent = state.emergencyStop ? "RESUME AGENT" : "EMERGENCY STOP";
  stopBtn.className = state.emergencyStop ? "btn btn-success" : "btn btn-danger";

  const unread = overview.metrics.unread_notifications || 0;
  const nb = $("#nav-notif-badge");
  nb.textContent = unread;
  nb.classList.toggle("hidden", unread === 0);
}

// --- Auth ---
function showApp() {
  $("#auth-screen").classList.add("hidden");
  $("#app-shell").classList.remove("hidden");
  $("#chat-fab")?.classList.remove("hidden");
  navigate(state.page);
}
function logout() {
  state.token = "";
  localStorage.removeItem("aw_token");
  $("#app-shell").classList.add("hidden");
  $("#chat-fab")?.classList.add("hidden");
  $("#chat-widget")?.classList.add("hidden");
  $("#auth-screen").classList.remove("hidden");
}
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#auth-error").classList.add("hidden");
  try {
    const res = await api("/api/auth/login", {
      method: "POST",
      body: { email: $("#login-email").value, password: $("#login-password").value },
    });
    state.token = res.access_token;
    localStorage.setItem("aw_token", res.access_token);
    showApp();
  } catch (err) {
    $("#auth-error").textContent = err.message;
    $("#auth-error").classList.remove("hidden");
  }
});
$("#logout-btn").addEventListener("click", logout);
$("#theme-toggle").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  document.documentElement.setAttribute("data-theme", cur === "dark" ? "light" : "dark");
});
$("#emergency-stop-btn").addEventListener("click", async () => {
  try {
    const target = !state.emergencyStop;
    await api("/api/automation/emergency-stop", { method: "POST", body: { stop: target } });
    toast(target ? "EMERGENCY STOP activated — all automated actions halted." : "Emergency stop cleared.");
    navigate(state.page);
  } catch (err) { toast(err.message, true); }
});

function closeMobileSidebar() {
  $("#sidebar")?.classList.remove("open");
  $("#sidebar-backdrop")?.classList.add("hidden");
}
$("#menu-toggle")?.addEventListener("click", () => {
  $("#sidebar")?.classList.add("open");
  $("#sidebar-backdrop")?.classList.remove("hidden");
});
$("#sidebar-close")?.addEventListener("click", closeMobileSidebar);
$("#sidebar-backdrop")?.addEventListener("click", closeMobileSidebar);

document.querySelectorAll("#nav-menu .nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    closeMobileSidebar();
    navigate(btn.dataset.page);
  });
});

async function navigate(page) {
  state.page = page;
  document.querySelectorAll("#nav-menu .nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  const [title, sub] = PAGE_META[page] || ["AutoWork AI", ""];
  $("#page-title").textContent = title;
  $("#page-subtitle").textContent = sub;
  const content = $("#page-content");
  content.innerHTML = `<div class="loading-box">Loading ${esc(title)}…</div>`;
  try {
    const ov = await api("/api/overview").catch(() => null);
    updateTopbarChips(ov);
    state.cache.overview = ov;
    switch (page) {
      case "overview": await renderOverview(content, ov); break;
      case "assistant": await renderAssistant(content); break;
      case "resumes": await renderResumes(content); break;
      case "profile": await renderMasterProfile(content); break;
      case "jobs": await renderJobs(content, false); break;
      case "freelance": await renderJobs(content, true); break;
      case "matching": await renderMatching(content); break;
      case "tracker": await renderTracker(content); break;
      case "generator": await renderGenerator(content); break;
      case "platforms": await renderPlatforms(content); break;
      case "ollama": await renderOllama(content); break;
      case "automation": await renderAutomation(content); break;
      case "logs": await renderLogs(content); break;
      case "notifications": await renderNotifications(content); break;
      case "cloud": await renderCloud(content); break;
    }
  } catch (err) {
    content.innerHTML = `<div class="alert alert-error">${esc(err.message)}</div>`;
  }
}

// ==================== 1. OVERVIEW ====================
async function renderOverview(el, ov) {
  const m = ov.metrics;
  const p = ov.platforms;
  const aiRouter = ov.ai_router || {};
  const chain = aiRouter.active_fallback_chain || [];
  const ollamaWarning = chain.length === 0
    ? `<div class="alert alert-warn">No AI provider is currently ready. Deterministic resume extraction, eligibility checks, matching, and scheduling continue safely; add a free API key (Gemini, Groq, OpenRouter) or connect Ollama. <button class="btn btn-sm btn-primary" onclick="navigate('ollama')">Configure AI Providers</button></div>`
    : "";
  const sampleBanner = m.sample_opportunities > 0
    ? `<div class="alert alert-warn">Workspace includes <b>${m.sample_opportunities} clearly labeled FICTIONAL SAMPLE</b> mock listing(s) for safe end-to-end testing. Real live jobs discovered via API/RSS never carry the sample tag.</div>`
    : "";

  const setupBanner = (m.total_resumes === 0 || m.total_opportunities === 0)
    ? `<div class="alert alert-warn"><b>Why nothing has been applied yet:</b> You currently have <b>${m.total_resumes} resume(s)</b> and <b>${m.total_opportunities} job(s)</b> in the database. Upload your resume(s) first, save your Gmail App Password in <b>Notifications</b>, then click <b>Run Live Remote Discovery Now</b> → <b>Run Autonomous Cycle Now</b>.</div>`
    : "";

  el.innerHTML = `
    ${setupBanner}
    ${ollamaWarning}
    ${sampleBanner}
    <div class="grid grid-4">
      <div class="card stat-card"><div class="stat-label">Uploaded Resumes</div><div class="stat-value">${m.total_resumes}</div><div class="stat-sub">${m.unresolved_conflicts} unresolved conflict(s)</div></div>
      <div class="card stat-card"><div class="stat-label">Total Opportunities</div><div class="stat-value">${m.total_opportunities}</div><div class="stat-sub">${m.remote_opportunities} confirmed remote</div></div>
      <div class="card stat-card"><div class="stat-label">Eligible High-Matches</div><div class="stat-value" style="color:var(--success)">${m.eligible_opportunities}</div><div class="stat-sub">India/Worldwide eligible</div></div>
      <div class="card stat-card"><div class="stat-label">Applications Prepared</div><div class="stat-value" style="color:var(--info)">${m.applications_prepared}</div><div class="stat-sub">${m.applications_submitted} verified submitted</div></div>
      <div class="card stat-card" style="cursor:pointer" onclick="state.trackerTab='auto_submitted';navigate('tracker')"><div class="stat-label">Autonomously Submitted</div><div class="stat-value" style="color:var(--success)">${m.autonomous_submitted || 0}</div><div class="stat-sub">${m.autonomous_attempted || 0} auto-attempted · view history →</div></div>
      <div class="card stat-card"><div class="stat-label">Interviews</div><div class="stat-value">${m.interviews}</div><div class="stat-sub">${m.offers} offer(s)</div></div>
      <div class="card stat-card"><div class="stat-label">Failed Tasks</div><div class="stat-value" style="color:${m.failed_automation_tasks ? "var(--danger)" : "inherit"}">${m.failed_automation_tasks}</div><div class="stat-sub">${m.queued_tasks} queued in background</div></div>
      <div class="card stat-card"><div class="stat-label">Integrations</div><div class="stat-value">${p.working_api + p.working_rss} / ${p.total}</div><div class="stat-sub">${p.working_api} API · ${p.working_rss} RSS · ${p.manual_only} manual</div></div>
      <div class="card stat-card"><div class="stat-label">Last Discovery Run</div><div class="stat-value" style="font-size:15px">${ov.automation.last_successful_run_at ? new Date(ov.automation.last_successful_run_at).toLocaleString() : "Not run yet"}</div><div class="stat-sub">Every ${ov.automation.schedule_interval_hours}h scheduler</div></div>
    </div>

    <div class="card mt-16">
      <div class="card-header"><h3>Opportunity Preservation Lifecycle (Nothing Silently Discarded)</h3></div>
      <div class="tag-list">
        ${Object.entries(ov.lifecycle_counts || {}).filter(([, v]) => v > 0).map(([k, v]) => `<span class="badge ${k==="SUSPICIOUS"||k==="APPLICATION_FAILED"?"badge-danger":k==="CAPTCHA_BLOCKED"||k==="LOGIN_REQUIRED"||k==="MANUAL_APPLICATION_REQUIRED"||k==="ADDITIONAL_VERIFICATION_REQUIRED"?"badge-warning":k==="SUCCESSFULLY_SUBMITTED"||k==="EXCELLENT_MATCH"||k==="VERIFIED"?"badge-success":"badge-info"}">${esc(k)}: <b>${v}</b></span>`).join("") || `<span class="muted">No opportunities discovered yet.</span>`}
      </div>
    </div>

    <div class="card mt-16">
      <div class="card-header"><h3>Quick Actions</h3></div>
      <div class="row">
        <button id="qa-seed" class="btn btn-warning">Load Fictional Demo (3 Resumes + 7 Mock Jobs)</button>
        <button id="qa-discover" class="btn btn-primary">Run Live Remote Discovery Now</button>
        <button id="qa-autonomous" class="btn btn-success">Run Autonomous Cycle Now</button>
        <button class="btn" onclick="navigate('resumes')">Upload Resumes</button>
        <button class="btn" onclick="navigate('matching')">Open Multi-Resume Matcher</button>
        <button class="btn" onclick="navigate('ollama')">Manage AI Providers</button>
      </div>
    </div>

    <div class="grid grid-2 mt-16">
      <div class="card">
        <div class="card-header"><h3>System Readiness</h3></div>
        <p><b>Primary AI Brain:</b> ${chain.length > 0 ? `<span class="badge badge-success">Active</span> <code>${esc(chain[0])}</code>` : `<span class="badge badge-danger">Not Configured</span>`}</p>
        <p><b>Auto-Fallback:</b> ${aiRouter.auto_fallback ? `<span class="badge badge-info">ON</span>` : `<span class="badge badge-muted">OFF</span>`} <span class="muted">${chain.length > 1 ? `→ ${esc(chain.slice(1).join(" → "))}` : "(only 1 ready provider with key/model)"}</span></p>
        <p><b>Background Scheduler:</b> ${ov.scheduler.running ? `<span class="badge badge-success">Running</span>` : `<span class="badge badge-warning">Stopped</span>`}</p>
        <p><b>Automation Mode:</b> <code>${esc(ov.automation.global_mode.toUpperCase())}</code></p>
      </div>
      <div class="card">
        <div class="card-header"><h3>Mandatory Guardrails Active</h3></div>
        <ul class="muted" style="padding-left:18px; line-height:1.8">
          <li>Remote-only hard filter rejects hybrid, on-site &amp; relocation roles.</li>
          <li>India / Worldwide / APAC eligibility enforced deterministically.</li>
          <li>Resumes stay isolated — never mixes facts or fabricates credentials.</li>
          <li>Never buys paid credits, bypasses CAPTCHAs, or auto-signs legal forms.</li>
          <li>Submissions are only marked <code>submitted</code> after verification.</li>
        </ul>
      </div>
    </div>
  `;

  $("#qa-seed").addEventListener("click", async () => {
    try {
      const res = await api("/api/demo/seed", { method: "POST" });
      toast(`Loaded ${res.resumes_added} fictional resume(s), ${res.jobs_added} mock job(s), ${res.conflicts_detected} conflict(s) flagged.`);
      navigate("overview");
    } catch (e) { toast(e.message, true); }
  });
  $("#qa-discover").addEventListener("click", async () => {
    toast("Running live discovery across enabled API/RSS platforms…");
    try {
      const res = await api("/api/jobs/discover", { method: "POST", body: { limit: 15 } });
      toast(`Discovery done: ${res.new_jobs} new, ${res.duplicates} duplicates, ${res.errors.length} error(s).`);
      navigate("jobs");
    } catch (e) { toast(e.message, true); }
  });
  $("#qa-autonomous").addEventListener("click", async () => {
    toast("Running hybrid autonomous cycle (auto-apply open roles + email >50% manual alerts)…");
    try {
      const res = await api("/api/automation/run-autonomous-now", { method: "POST", body: { limit: 30 } });
      if (!res.ok) return toast(res.error || "Autonomous cycle blocked.", true);
      toast(`Done: ${res.auto_submitted} auto-submitted, ${res.manual_alerts_sent} manual alert(s) emailed, ${res.blocked_captcha} CAPTCHA, ${res.blocked_login} login.`);
      navigate("overview");
    } catch (e) { toast(e.message, true); }
  });
}

// ==================== 2. RESUME MANAGEMENT & INTELLIGENCE ====================
async function renderResumes(el) {
  const [listData, intel] = await Promise.all([api("/api/resumes"), api("/api/resumes/intelligence")]);
  const resumes = listData.items;

  const tabs = [
    ["list", `Resumes (${resumes.length})`],
    ["matrix", "Career Compatibility Matrix"],
    ["conflicts", `Conflicts (${intel.unresolved_conflict_count})`],
    ["skills", `Skills Database (${intel.skills_database.length})`],
    ["compare", "Side-by-Side Comparison"],
  ];

  let bodyHtml = "";
  if (state.resumeTab === "list") {
    bodyHtml = `
      <div class="card mb-12">
        <div class="card-header"><h3>Upload Multiple Resumes (PDF, DOCX, DOC, TXT)</h3></div>
        <form id="resume-upload-form" class="row">
          <input type="file" id="resume-files" accept=".pdf,.docx,.doc,.txt" multiple required style="max-width:340px" />
          <input type="text" id="resume-label" placeholder="Optional label (e.g. AI Engineer)" style="max-width:240px" />
          <label class="checkbox-row" style="margin:0"><input type="checkbox" id="resume-use-ollama" checked /> Enrich via Ollama if connected</label>
          <button type="submit" class="btn btn-primary">Upload &amp; Extract</button>
        </form>
      </div>
      <div class="grid grid-2">
        ${resumes.length === 0 ? `<div class="card"><p class="muted">No resumes uploaded yet. Upload PDF/DOCX/DOC/TXT files above or load fictional sample resumes from Overview.</p></div>` : ""}
        ${resumes.map((r) => `
          <div class="card">
            <div class="card-header">
              <div>
                <h3>${esc(r.label)} ${r.is_default ? `<span class="badge badge-success">Default</span>` : ""} ${r.is_sample ? `<span class="badge badge-warning">Sample</span>` : ""}</h3>
                <p class="muted">${esc(r.original_filename)} · ${esc(r.career_track)} · v${r.version} · ${esc(r.extraction_method)}</p>
              </div>
              <span class="badge ${r.extraction_status === "extracted" ? "badge-success" : "badge-warning"}">${esc(r.extraction_status)}</span>
            </div>
            <p class="muted">${esc(r.profile.summary)}</p>
            <div class="row mt-12" style="font-size:12px">
              <span><b>${r.profile.skills.length}</b> skills</span>
              <span><b>${r.profile.experience.length}</b> roles (${r.profile.total_experience_years} yrs)</span>
              <span><b>${r.profile.education.length}</b> edu</span>
              <span><b>${r.profile.certifications.length}</b> certs</span>
            </div>
            <div class="tag-list mt-12">${r.profile.skills.slice(0, 12).map((s) => `<span class="tag">${esc(s)}</span>`).join("")}</div>
            ${r.extraction_warnings?.length ? `<div class="alert alert-warn mt-12" style="margin-bottom:0">${r.extraction_warnings.map(esc).join("<br>")}</div>` : ""}
            <div class="row mt-12">
              <button class="btn btn-sm btn-primary" onclick="viewResumeModal(${r.id})">View / Edit Profile</button>
              <a class="btn btn-sm" href="/api/resumes/${r.id}/download" target="_blank">Original File</a>
              ${!r.is_default ? `<button class="btn btn-sm" onclick="setDefaultResume(${r.id})">Set Default</button>` : ""}
              <button class="btn btn-sm" onclick="reanalyzeResume(${r.id})">Re-Analyze</button>
              <button class="btn btn-sm btn-danger" onclick="deleteResume(${r.id})">Delete</button>
            </div>
          </div>
        `).join("")}
      </div>
    `;
  } else if (state.resumeTab === "matrix") {
    bodyHtml = `
      <div class="card">
        <div class="card-header"><h3>Career Compatibility Matrix (Pairwise Skill Overlap)</h3></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Resume</th><th>Career Track</th>${intel.career_matrix.map((m) => `<th>${esc(m.label)}</th>`).join("")}</tr></thead>
          <tbody>
            ${intel.career_matrix.map((row) => `
              <tr>
                <td><b>${esc(row.label)}</b></td>
                <td><span class="badge badge-info">${esc(row.career_track)}</span></td>
                ${row.comparisons.map((c) => `<td><b>${c.overlap_pct}%</b><div class="bar"><span style="width:${c.overlap_pct}%"></span></div></td>`).join("")}
              </tr>
            `).join("")}
          </tbody>
        </table></div>
      </div>
      <div class="grid grid-2 mt-16">
        <div class="card">
          <div class="card-header"><h3>Suitable Remote Job Categories</h3></div>
          <div class="table-wrap"><table><tbody>
            ${intel.recommended_remote_categories.map((c) => `<tr><td><b>${esc(c.category)}</b></td><td class="muted">${esc(c.supported_by.join(", "))}</td></tr>`).join("")}
          </tbody></table></div>
        </div>
        <div class="card">
          <div class="card-header"><h3>Freelance Services You Can Offer</h3></div>
          <div class="table-wrap"><table><tbody>
            ${intel.recommended_freelance_services.map((s) => `<tr><td><b>${esc(s.service)}</b></td><td class="muted">${esc(s.supported_by.join(", "))}</td></tr>`).join("")}
          </tbody></table></div>
        </div>
      </div>
      <div class="card mt-16">
        <div class="card-header"><h3>Grounded Skill &amp; Project Recommendations</h3></div>
        <div class="grid grid-3">
          ${intel.profiles.map((p) => `<div><h4>${esc(p.label)}</h4><ul class="muted" style="padding-left:18px">${p.skill_recommendations.map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>`).join("")}
        </div>
      </div>
    `;
  } else if (state.resumeTab === "conflicts") {
    bodyHtml = `
      <div class="card">
        <div class="card-header"><h3>Cross-Resume Conflicts &amp; Discrepancies</h3><p class="muted">Flagged automatically so AutoWork AI never mixes conflicting facts in applications.</p></div>
        ${intel.conflicts.length === 0 ? `<div class="alert alert-ok">No conflicts detected across uploaded resumes.</div>` : `
          <div class="table-wrap"><table>
            <thead><tr><th>Severity</th><th>Field</th><th>Resume A</th><th>Resume B</th><th>Details</th><th>Action</th></tr></thead>
            <tbody>
              ${intel.conflicts.map((c) => `
                <tr>
                  <td><span class="badge ${c.severity === "critical" ? "badge-danger" : "badge-warning"}">${esc(c.severity)}</span></td>
                  <td><code>${esc(c.field_name)}</code></td>
                  <td><b>${esc(c.resume_a_label)}</b><br><span class="muted">${esc(c.value_a)}</span></td>
                  <td><b>${esc(c.resume_b_label)}</b><br><span class="muted">${esc(c.value_b)}</span></td>
                  <td class="muted">${esc(c.description)}</td>
                  <td>${c.resolved ? `<span class="badge badge-success">Resolved</span>` : `<button class="btn btn-sm btn-primary" onclick="resolveConflict(${c.id})">Mark Verified</button>`}</td>
                </tr>
              `).join("")}
            </tbody>
          </table></div>
        `}
      </div>
    `;
  } else if (state.resumeTab === "skills") {
    bodyHtml = `
      <div class="card">
        <div class="card-header">
          <h3>Searchable Skills &amp; Experience Database</h3>
          <div class="row"><input id="skill-search-q" placeholder="Search skill, company, role, tool…" style="width:260px"/><button id="skill-search-btn" class="btn btn-primary">Search</button></div>
        </div>
        <div id="skill-search-results"></div>
        <div class="table-wrap mt-12"><table>
          <thead><tr><th>Skill</th><th>Resumes Containing Skill</th><th>Career Tracks</th></tr></thead>
          <tbody>
            ${intel.skills_database.map((s) => `
              <tr>
                <td><b>${esc(s.skill)}</b> ${s.resumes.length > 1 ? `<span class="badge badge-info">Overlap ×${s.resumes.length}</span>` : ""}</td>
                <td>${s.resumes.map((r) => esc(r.label)).join(", ")}</td>
                <td class="muted">${esc(s.tracks.join(", "))}</td>
              </tr>
            `).join("")}
          </tbody>
        </table></div>
      </div>
    `;
  } else if (state.resumeTab === "compare") {
    bodyHtml = `
      <div class="card">
        <div class="card-header"><h3>Compare Two or More Resumes</h3></div>
        <div class="row mb-12">
          ${resumes.map((r) => `<label class="checkbox-row" style="margin:0"><input type="checkbox" class="cmp-chk" value="${r.id}" ${state.selectedCompare.includes(r.id) ? "checked" : ""}/> ${esc(r.label)}</label>`).join("")}
          <button id="run-compare-btn" class="btn btn-primary">Compare Selected</button>
        </div>
        <div id="compare-output"></div>
      </div>
    `;
  }

  el.innerHTML = `
    <div class="section-tabs">
      ${tabs.map(([k, lbl]) => `<button class="tab-btn ${state.resumeTab === k ? "active" : ""}" onclick="state.resumeTab='${k}';renderResumes($('#page-content'))">${esc(lbl)}</button>`).join("")}
    </div>
    ${bodyHtml}
  `;

  if ($("#resume-upload-form")) {
    $("#resume-upload-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const files = $("#resume-files").files;
      if (!files.length) return;
      const fd = new FormData();
      for (const f of files) fd.append("files", f);
      fd.append("label", $("#resume-label").value);
      fd.append("use_ollama", $("#resume-use-ollama").checked ? "true" : "false");
      try {
        toast("Uploading & extracting resumes…");
        const res = await api("/api/resumes/upload", { method: "POST", body: fd });
        toast(`Uploaded ${res.uploaded.length} resume(s). ${res.conflicts_detected} conflict(s) detected.`);
        renderResumes(el);
      } catch (err) { toast(err.message, true); }
    });
  }
  if ($("#skill-search-btn")) {
    $("#skill-search-btn").addEventListener("click", async () => {
      const q = $("#skill-search-q").value;
      const res = await api(`/api/resumes/skills/search?q=${encodeURIComponent(q)}`);
      $("#skill-search-results").innerHTML = `<div class="alert alert-ok">${res.count} resume(s) matched "${esc(q)}". ${res.results.map((r) => `<div><b>${esc(r.label)}</b>: ${r.matched_skills.join(", ") || "(experience/project hit)"}</div>`).join("")}</div>`;
    });
  }
  if ($("#run-compare-btn")) {
    $("#run-compare-btn").addEventListener("click", async () => {
      const ids = Array.from(document.querySelectorAll(".cmp-chk:checked")).map((c) => Number(c.value));
      state.selectedCompare = ids;
      if (ids.length < 2) return toast("Select at least 2 resumes to compare.", true);
      try {
        const res = await api(`/api/resumes/compare?ids=${ids.join(",")}`);
        $("#compare-output").innerHTML = `
          <p><b>Shared skills (${res.shared_skills.length}):</b> <span class="tag-list">${res.shared_skills.map((s) => `<span class="tag tag-hit">${esc(s)}</span>`).join("") || "None"}</span></p>
          <div class="grid grid-2 mt-12">
            ${res.resumes.map((r) => `
              <div class="card" style="background:var(--bg)">
                <h4>${esc(r.label)}</h4>
                <p class="muted">${esc(r.career_track)} · ${r.profile.total_experience_years} yrs · ${esc(r.profile.email)}</p>
                <p><b>Unique skills:</b></p>
                <div class="tag-list">${(res.unique_skills_by_resume[String(r.id)] || []).map((s) => `<span class="tag">${esc(s)}</span>`).join("") || "None"}</div>
              </div>
            `).join("")}
          </div>
        `;
      } catch (err) { toast(err.message, true); }
    });
  }
}

window.viewResumeModal = async (id) => {
  const r = await api(`/api/resumes/${id}`);
  const p = r.profile;
  openModal(`Edit Profile: ${r.label}`, `
    <form id="edit-profile-form">
      <div class="form-grid">
        <label>Label<input id="ep-label" value="${esc(r.label)}"/></label>
        <label>Career Track<input id="ep-track" value="${esc(p.career_track)}"/></label>
        <label>Full Name<input id="ep-name" value="${esc(p.full_name)}"/></label>
        <label>Email<input id="ep-email" value="${esc(p.email)}"/></label>
        <label>Phone<input id="ep-phone" value="${esc(p.phone)}"/></label>
        <label>Location<input id="ep-loc" value="${esc(p.location)}"/></label>
        <label>Years Experience<input type="number" step="0.5" id="ep-yrs" value="${p.total_experience_years}"/></label>
        <label>Seniority<select id="ep-sen">${["intern","entry","mid","senior","lead"].map((s) => `<option ${p.seniority_level===s?"selected":""}>${s}</option>`).join("")}</select></label>
      </div>
      <label>Headline<input id="ep-head" value="${esc(p.headline)}"/></label>
      <label>Summary<textarea id="ep-sum" rows="3">${esc(p.summary)}</textarea></label>
      <label>Skills (comma-separated)<textarea id="ep-skills" rows="3">${esc((p.skills || []).join(", "))}</textarea></label>
      <label>Certifications (one per line)<textarea id="ep-certs" rows="2">${esc((p.certifications || []).join("\n"))}</textarea></label>
      <div class="row mt-12">
        <button type="submit" class="btn btn-primary">Save Verified Changes</button>
      </div>
    </form>
    <details class="mt-16"><summary style="cursor:pointer" class="muted">View Raw Extracted Text</summary><div class="pre-box mt-12">${esc(r.raw_text)}</div></details>
  `);
  $("#edit-profile-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/resumes/${id}`, { method: "PATCH", body: { label: $("#ep-label").value, career_track: $("#ep-track").value } });
      await api(`/api/resumes/${id}/profile`, {
        method: "PUT",
        body: {
          full_name: $("#ep-name").value, email: $("#ep-email").value, phone: $("#ep-phone").value,
          location: $("#ep-loc").value, total_experience_years: Number($("#ep-yrs").value),
          seniority_level: $("#ep-sen").value, career_track: $("#ep-track").value,
          headline: $("#ep-head").value, summary: $("#ep-sum").value,
          skills: $("#ep-skills").value.split(",").map((x) => x.trim()).filter(Boolean),
          certifications: $("#ep-certs").value.split("\n").map((x) => x.trim()).filter(Boolean),
        },
      });
      toast("Resume profile updated & all jobs re-matched.");
      $("#modal-backdrop").classList.add("hidden");
      renderResumes($("#page-content"));
    } catch (err) { toast(err.message, true); }
  });
};
window.setDefaultResume = async (id) => { await api(`/api/resumes/${id}`, { method: "PATCH", body: { is_default: true } }); toast("Default resume updated."); renderResumes($("#page-content")); };
window.reanalyzeResume = async (id) => { toast("Re-analyzing…"); await api(`/api/resumes/${id}/reanalyze`, { method: "POST" }); toast("Resume re-analyzed."); renderResumes($("#page-content")); };
window.deleteResume = async (id) => { if (!confirm("Delete this resume and its original file?")) return; await api(`/api/resumes/${id}`, { method: "DELETE" }); toast("Resume deleted."); renderResumes($("#page-content")); };
window.resolveConflict = async (id) => { const note = prompt("Verification note:", "Confirmed correct value in Master Profile"); if (note === null) return; await api(`/api/resumes/conflicts/${id}/resolve`, { method: "POST", body: { note } }); toast("Conflict marked verified."); renderResumes($("#page-content")); };

// ==================== 3. MASTER PROFILE ====================
async function renderMasterProfile(el) {
  const m = await api("/api/profile/master");
  el.innerHTML = `
    <div class="card">
      <div class="card-header"><h3>Master Candidate Profile (Separate from Resume-Specific Profiles)</h3></div>
      <form id="master-form">
        <div class="form-grid">
          <label>Full Name<input id="mp-name" value="${esc(m.full_name)}"/></label>
          <label>Email<input id="mp-email" value="${esc(m.email)}"/></label>
          <label>Phone<input id="mp-phone" value="${esc(m.phone)}"/></label>
          <label>City<input id="mp-city" value="${esc(m.current_city)}"/></label>
          <label>Country<input id="mp-country" value="${esc(m.current_country)}"/></label>
          <label>Timezone<input id="mp-tz" value="${esc(m.timezone)}"/></label>
          <label>Min Salary (USD/yr)<input type="number" id="mp-smin" value="${m.expected_salary_min_usd ?? ""}"/></label>
          <label>Max Salary (USD/yr)<input type="number" id="mp-smax" value="${m.expected_salary_max_usd ?? ""}"/></label>
          <label>Expected Hourly Rate (USD/hr)<input type="number" id="mp-hr" value="${m.expected_hourly_rate_usd ?? ""}"/></label>
          <label>Notice Period (days)<input type="number" id="mp-notice" value="${m.notice_period_days}"/></label>
          <label>LinkedIn URL<input id="mp-li" value="${esc(m.linkedin_url)}"/></label>
          <label>GitHub URL<input id="mp-gh" value="${esc(m.github_url)}"/></label>
          <label>Portfolio URL<input id="mp-port" value="${esc(m.portfolio_url)}"/></label>
        </div>
        <label>Work Authorization Statement<input id="mp-auth" value="${esc(m.work_authorization)}"/></label>
        <label>Approved Q&amp;A Bank (JSON object of pre-approved answers)<textarea id="mp-qa" rows="5">${esc(JSON.stringify(m.approved_qa_bank || {}, null, 2))}</textarea></label>
        <label>Bio<textarea id="mp-bio" rows="3">${esc(m.bio)}</textarea></label>
        <button type="submit" class="btn btn-primary">Save Master Profile</button>
      </form>
    </div>
  `;
  $("#master-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const qa = JSON.parse($("#mp-qa").value || "{}");
      await api("/api/profile/master", {
        method: "PUT",
        body: {
          full_name: $("#mp-name").value, email: $("#mp-email").value, phone: $("#mp-phone").value,
          current_city: $("#mp-city").value, current_country: $("#mp-country").value, timezone: $("#mp-tz").value,
          expected_salary_min_usd: $("#mp-smin").value ? Number($("#mp-smin").value) : null,
          expected_salary_max_usd: $("#mp-smax").value ? Number($("#mp-smax").value) : null,
          expected_hourly_rate_usd: $("#mp-hr").value ? Number($("#mp-hr").value) : null,
          notice_period_days: Number($("#mp-notice").value || 30),
          linkedin_url: $("#mp-li").value, github_url: $("#mp-gh").value, portfolio_url: $("#mp-port").value,
          work_authorization: $("#mp-auth").value, approved_qa_bank: qa, bio: $("#mp-bio").value,
        },
      });
      toast("Master profile saved.");
    } catch (err) { toast(err.message, true); }
  });
}

// ==================== 4 & 5. JOBS & FREELANCE ====================
async function renderJobs(el, freelanceOnly) {
  const f = state.jobFilters;
  const allStatuses = [
    "DISCOVERED","AUTHENTICITY_CHECK_PENDING","VERIFIED","ADDITIONAL_VERIFICATION_REQUIRED",
    "SUSPICIOUS","MATCHED","EXCELLENT_MATCH","RESUME_READY","AUTOMATIC_APPLICATION_AVAILABLE",
    "APPLICATION_IN_PROGRESS","SUCCESSFULLY_SUBMITTED","CAPTCHA_BLOCKED","LOGIN_REQUIRED",
    "UNSUPPORTED_APPLICATION","MANUAL_APPLICATION_REQUIRED","APPLICATION_FAILED","EXPIRED","DUPLICATE_REFERENCE",
  ];
  const qs = new URLSearchParams({
    q: f.q, category: f.category, page: f.page, page_size: 20,
    opportunity_status: f.opportunity_status || "",
    manual_queue_only: Boolean(f.manual_queue_only),
    india_only: f.india_only, hide_rejected: f.hide_rejected,
    ...(freelanceOnly ? { is_freelance: "true" } : {}),
  });
  const data = await api(`/api/jobs?${qs}`);

  el.innerHTML = `
    <div class="card mb-12">
      <div class="row">
        <input id="jf-q" placeholder="Search title, company, description…" value="${esc(f.q)}" style="max-width:220px"/>
        <select id="jf-ost" style="max-width:230px">
          <option value="">All 18 Lifecycle Statuses</option>
          ${allStatuses.map((st) => `<option value="${st}" ${f.opportunity_status===st?"selected":""}>${st}</option>`).join("")}
        </select>
        <select id="jf-cat" style="max-width:160px">
          <option value="">All Fit Tiers</option>
          <option value="excellent" ${f.category==="excellent"?"selected":""}>Excellent (85+)</option>
          <option value="strong" ${f.category==="strong"?"selected":""}>Strong (70–84)</option>
          <option value="manual_review" ${f.category==="manual_review"?"selected":""}>Manual Review (55–69)</option>
          <option value="reject" ${f.category==="reject"?"selected":""}>Flagged / Low</option>
        </select>
        <label class="checkbox-row" style="margin:0"><input type="checkbox" id="jf-manual" ${f.manual_queue_only?"checked":""}/> Manual Queue</label>
        <label class="checkbox-row" style="margin:0"><input type="checkbox" id="jf-india" ${f.india_only?"checked":""}/> India Eligible</label>
        <label class="checkbox-row" style="margin:0"><input type="checkbox" id="jf-norej" ${f.hide_rejected?"checked":""}/> Hide Flagged</label>
        <button id="jf-apply" class="btn btn-primary btn-sm">Filter</button>
        <div class="spacer"></div>
        <button id="jf-import" class="btn btn-sm">+ Manual Import</button>
        <button id="jf-discover" class="btn btn-sm btn-success">Discover Live Jobs</button>
      </div>
      <p class="muted mt-12">Every discovered listing is preserved (even CAPTCHA-blocked, login-required, or restricted roles). <b>Match Score</b> reflects resume-to-JD fit — <i>not</i> a probability of getting hired. <b>Authenticity Score</b> is evaluated independently.</p>
    </div>
    <div class="card">
      <div class="card-header"><h3>${freelanceOnly ? "Freelance & AI Evaluation Projects" : "All Preserved Opportunities"} (${data.total})</h3></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Match Fit / Auth</th><th>Title, Company &amp; Status</th><th>Global Eligibility</th><th>Best Resume</th><th>Salary / Budget</th><th>Actions</th></tr></thead>
        <tbody>
          ${data.items.length === 0 ? `<tr><td colspan="6" class="muted">No opportunities match your filters. Try running Live Discovery or loading Fictional Demo Data from Overview.</td></tr>` : ""}
          ${data.items.map((j) => {
            const m = j.match || {};
            const authSt = m.authenticity_status || "AUTHENTICITY_CHECK_PENDING";
            const authBadge = authSt === "VERIFIED" ? "badge-success" : authSt === "SUSPICIOUS" ? "badge-danger" : "badge-warning";
            return `
            <tr>
              <td style="min-width:130px">
                <div>Fit: <b>${m.overall_score ?? 0}%</b></div>
                <div class="bar ${barClass(m.overall_score ?? 0)}"><span style="width:${m.overall_score ?? 0}%"></span></div>
                <div class="mt-12">Auth: <span class="badge ${authBadge}">${m.authenticity_score ?? 50}%</span></div>
              </td>
              <td>
                <b>${esc(j.title)}</b> ${j.is_sample ? `<span class="badge badge-warning">FICTIONAL SAMPLE</span>` : ""} ${j.injection_warning ? `<span class="badge badge-danger">Prompt Injection</span>` : ""}
                <div class="muted">${esc(j.company)} · <code>${esc(j.platform)}</code> · ${esc(j.employment_type)}</div>
                <div class="mt-12"><span class="badge badge-info">${esc(j.opportunity_status || "DISCOVERED")}</span></div>
              </td>
              <td>
                <span class="badge ${j.india_eligible ? "badge-success" : "badge-warning"}">${esc(j.remote_status)} / ${esc(j.eligibility_tier)}</span>
                <div class="muted" style="max-width:220px">${esc(j.location_raw)}</div>
                ${j.timezone_requirements ? `<div class="muted">TZ: ${esc(j.timezone_requirements)}</div>` : ""}
              </td>
              <td>${esc(m.best_resume_label || "—")}</td>
              <td class="muted">${esc(j.salary_raw || j.budget_raw || "Unlisted")}</td>
              <td>
                <div class="row">
                  ${j.apply_url ? `<a class="btn btn-sm btn-success" href="${esc(j.apply_url)}" target="_blank" rel="noopener noreferrer">Apply ↗</a>` : ""}
                  <button class="btn btn-sm" onclick="viewJobModal(${j.id})">Inspect</button>
                  ${!m.hard_rejected ? `<button class="btn btn-sm btn-primary" onclick="prepareApp(${j.id})">Prepare</button>` : ""}
                </div>
              </td>
            </tr>`;
          }).join("")}
        </tbody>
      </table></div>
    </div>
  `;

  $("#jf-apply").addEventListener("click", () => {
    state.jobFilters.q = $("#jf-q").value;
    state.jobFilters.opportunity_status = $("#jf-ost").value;
    state.jobFilters.manual_queue_only = $("#jf-manual").checked;
    state.jobFilters.category = $("#jf-cat").value;
    state.jobFilters.india_only = $("#jf-india").checked;
    state.jobFilters.hide_rejected = $("#jf-norej").checked;
    renderJobs(el, freelanceOnly);
  });
  $("#jf-discover").addEventListener("click", async () => {
    toast("Running live discovery across enabled API/RSS platforms…");
    try {
      const res = await api("/api/jobs/discover", { method: "POST", body: { limit: 15 } });
      toast(`Found ${res.new_jobs} new remote opportunity(ies)!`);
      renderJobs(el, freelanceOnly);
    } catch (e) { toast(e.message, true); }
  });
  $("#jf-import").addEventListener("click", () => openManualImportModal(freelanceOnly));
}

function openManualImportModal(isFreelance) {
  openModal("Manual Job / Freelance Import", `
    <form id="manual-job-form">
      <div class="form-grid">
        <label>Platform Slug<input id="mj-plat" value="${isFreelance ? "upwork" : "linkedin"}"/></label>
        <label>Company / Client<input id="mj-comp" required/></label>
        <label>Job / Project Title<input id="mj-title" required/></label>
        <label>Location Text<input id="mj-loc" value="Remote - Worldwide"/></label>
        <label>Type<select id="mj-type"><option value="full_time">full_time</option><option value="part_time">part_time</option><option value="freelance" ${isFreelance?"selected":""}>freelance</option><option value="contract">contract</option><option value="ai_task">ai_task</option><option value="internship">internship</option></select></label>
        <label>Salary / Budget<input id="mj-sal" placeholder="e.g. $40,000/yr or $25/hr"/></label>
      </div>
      <label>Source URL<input id="mj-url" placeholder="https://..."/></label>
      <label>Full Job Description<textarea id="mj-desc" rows="6" required></textarea></label>
      <button type="submit" class="btn btn-primary">Import &amp; Match Against All Resumes</button>
    </form>
  `);
  $("#manual-job-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/jobs/import", {
        method: "POST",
        body: {
          platform: $("#mj-plat").value, company: $("#mj-comp").value, title: $("#mj-title").value,
          location_raw: $("#mj-loc").value, employment_type: $("#mj-type").value,
          is_freelance: $("#mj-type").value === "freelance", salary_raw: $("#mj-sal").value,
          source_url: $("#mj-url").value, description: $("#mj-desc").value,
        },
      });
      toast(`Imported & matched at ${res.job.match?.overall_score ?? 0}% (${res.job.match?.category}).`);
      $("#modal-backdrop").classList.add("hidden");
      navigate(state.page);
    } catch (err) { toast(err.message, true); }
  });
}

window.viewJobModal = async (id) => {
  const j = await api(`/api/jobs/${id}`);
  const m = j.match || {};
  openModal(j.title, `
    <p><b>${esc(j.company)}</b> · <code>${esc(j.platform)}</code> · <span class="badge badge-info">${esc(j.opportunity_status)}</span> ${j.apply_url ? `· <a class="btn btn-sm btn-success" href="${esc(j.apply_url)}" target="_blank" rel="noopener noreferrer">Open Job &amp; Apply Manually ↗</a>` : ""}</p>
    <div class="grid grid-2 mb-12">
      <div class="card" style="background:var(--bg)">
        <h4>Job Match Score: <b>${m.overall_score ?? 0}%</b></h4>
        <p class="muted">Fit score measuring resume-to-JD alignment — <b>NOT</b> a probability of getting hired.</p>
      </div>
      <div class="card" style="background:var(--bg)">
        <h4>Authenticity Score: <b>${m.authenticity_score ?? 50}%</b> <span class="badge ${m.authenticity_status==="VERIFIED"?"badge-success":m.authenticity_status==="SUSPICIOUS"?"badge-danger":"badge-warning"}">${esc(m.authenticity_status || "PENDING")}</span></h4>
        <ul class="muted" style="padding-left:16px;font-size:12px">${(m.authenticity_reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      </div>
    </div>
    ${j.manual_action_required || j.failure_reason ? `<div class="alert alert-warn"><b>Why Agent Could Not Auto-Apply:</b> ${esc(j.failure_reason || "Manual review required.")}<br/><b>Action Required:</b> ${esc(j.manual_action_required || "Open direct application link and apply manually.")}</div>` : ""}
    <div class="card mb-12" style="background:var(--bg)">
      <b>Global Eligibility Metadata (Preserved):</b>
      <div class="muted mt-12">Countries: ${esc((j.countries_eligible || []).join(", ") || "Unclear")} · Restrictions: ${esc((j.geographic_restrictions || []).join("; ") || "None detected")}</div>
      <div class="muted">Timezone: ${esc(j.timezone_requirements || "Not specified")} · Work Auth: ${esc(j.work_auth_requirements || "Not specified")} · Location: ${esc(j.location_raw)}</div>
    </div>
    ${m.hard_rejected ? `<div class="alert alert-error"><b>AUTO-APPLY BLOCKED (Preserved for Reference):</b> ${esc((m.rejection_reasons || []).join(" | "))}</div>` : `<div class="alert alert-ok"><b>Recommended Strategy:</b> ${esc(m.recommended_strategy)}</div>`}
    <h4>Match Score Across Every Uploaded Resume</h4>
    <div class="table-wrap"><table>
      <thead><tr><th>Resume</th><th>Track</th><th>Score</th><th>Skills</th><th>Exp</th><th>Loc</th><th>Edu</th></tr></thead>
      <tbody>
        ${(m.resume_scores || []).map((rs) => `
          <tr>
            <td><b>${esc(rs.resume_label)}</b></td>
            <td class="muted">${esc(rs.career_track)}</td>
            <td><b>${rs.overall_score}%</b></td>
            <td>${rs.breakdown.skills}%</td>
            <td>${rs.breakdown.experience}%</td>
            <td>${rs.breakdown.location}%</td>
            <td>${rs.breakdown.education}%</td>
          </tr>`).join("")}
      </tbody>
    </table></div>
    <div class="grid grid-2 mt-12">
      <div><h4>Matched Skills</h4><div class="tag-list">${(m.matched_skills || []).map((s) => `<span class="tag tag-hit">${esc(s)}</span>`).join("") || "None"}</div></div>
      <div><h4>Missing Skills</h4><div class="tag-list">${(m.missing_skills || []).map((s) => `<span class="tag tag-miss">${esc(s)}</span>`).join("") || "None"}</div></div>
    </div>
    <h4 class="mt-12">Reasons</h4>
    <ul class="muted">${(m.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    <details class="mt-12"><summary class="muted" style="cursor:pointer">Job Description</summary><div class="pre-box mt-12">${esc(j.description)}</div></details>
    ${!m.hard_rejected ? `<div class="row mt-16"><button class="btn btn-primary" onclick="$('#modal-backdrop').classList.add('hidden');prepareApp(${j.id})">Prepare Tailored Application</button></div>` : ""}
  `);
};

window.prepareApp = async (jobId) => {
  try {
    toast("Preparing tailored application & selecting strongest resume…");
    await api("/api/applications", { method: "POST", body: { job_id: jobId } });
    toast("Application prepared and added to Tracker!");
    navigate("tracker");
  } catch (err) { toast(err.message, true); }
};

// ==================== 6. AI JOB MATCHING ====================
async function renderMatching(el) {
  const data = await api("/api/jobs?page_size=40&sort=score_desc");
  el.innerHTML = `
    <div class="card mb-12"><div class="row">
      <p class="muted" style="margin:0">Every job is evaluated against every uploaded resume independently. Hard eligibility overrides always take priority.</p>
      <div class="spacer"></div>
      <button id="rematch-btn" class="btn btn-primary btn-sm">Re-Match All Jobs</button>
    </div></div>
    <div class="grid grid-2">
      ${data.items.map((j) => {
        const m = j.match || {};
        return `
        <div class="card">
          <div class="card-header">
            <div><h3>${esc(j.title)}</h3><p class="muted">${esc(j.company)} · ${esc(j.location_raw)}</p></div>
            <div>${catBadge(m.category)} <b style="margin-left:6px">${m.overall_score ?? 0}%</b></div>
          </div>
          ${m.hard_rejected ? `<div class="alert alert-error">${esc((m.rejection_reasons||[]).join(" | "))}</div>` : ""}
          <div class="table-wrap"><table>
            <tbody>
              ${(m.resume_scores || []).map((rs, i) => `<tr><td>${i===0?"🏆 ":""}${esc(rs.resume_label)}</td><td style="width:120px"><div class="bar ${barClass(rs.overall_score)}"><span style="width:${rs.overall_score}%"></span></div></td><td><b>${rs.overall_score}%</b></td></tr>`).join("")}
            </tbody>
          </table></div>
          <div class="row mt-12">
            ${j.apply_url ? `<a class="btn btn-sm btn-success" href="${esc(j.apply_url)}" target="_blank" rel="noopener noreferrer">Apply ↗</a>` : ""}
            <button class="btn btn-sm" onclick="viewJobModal(${j.id})">Full Breakdown</button>
            ${!m.hard_rejected ? `<button class="btn btn-sm btn-primary" onclick="prepareApp(${j.id})">Prepare Application</button>` : ""}
          </div>
        </div>`;
      }).join("")}
    </div>
  `;
  $("#rematch-btn").addEventListener("click", async () => {
    const res = await api("/api/jobs/rematch", { method: "POST" });
    toast(`Re-matched ${res.total} jobs (${res.excellent} excellent, ${res.strong} strong, ${res.reject} rejected).`);
    renderMatching(el);
  });
}

// ==================== 7. APPLICATION TRACKER & AUTONOMOUS HISTORY ====================
async function renderTracker(el) {
  const tab = state.trackerTab || "all";
  const [data, autoHist] = await Promise.all([
    api("/api/applications?page_size=100"),
    api("/api/applications/autonomous-history?limit=100"),
  ]);
  const s = autoHist.summary || {};
  let rows = data.items || [];
  if (tab === "auto_submitted") rows = (autoHist.items || []).filter((a) => a.status === "submitted");
  else if (tab === "auto_all") rows = autoHist.items || [];
  else if (tab === "manual") rows = rows.filter((a) => a.mode_used !== "autonomous");
  else if (tab === "blocked") rows = rows.filter((a) => a.status === "application_failed" || a.status === "awaiting_approval" || ["CAPTCHA_BLOCKED","LOGIN_REQUIRED","UNSUPPORTED_APPLICATION","APPLICATION_FAILED"].includes(a.job?.opportunity_status));

  const statuses = ["discovered","analysed","eligible","rejected","prepared","awaiting_approval","submitted","application_failed","interview","assessment","offer","rejected_by_employer","withdrawn"];
  const tabs = [
    ["all", `All Applications (${data.total})`],
    ["auto_all", `Autonomous History (${s.total_auto_attempted || 0})`],
    ["auto_submitted", `Auto-Submitted (${s.auto_submitted_total || 0})`],
    ["manual", `Manual Queue`],
    ["blocked", `Blocked / Failed`],
  ];
  el.innerHTML = `
    <div class="grid grid-4 mb-12">
      <div class="card stat-card"><div class="stat-label">Auto-Submitted (Verified)</div><div class="stat-value" style="color:var(--success)">${s.auto_submitted_verified || 0}</div><div class="stat-sub">${s.auto_submitted_total || 0} total submitted</div></div>
      <div class="card stat-card"><div class="stat-label">Auto-Attempted</div><div class="stat-value">${s.total_auto_attempted || 0}</div><div class="stat-sub">${s.awaiting_or_prepared || 0} prepared/awaiting</div></div>
      <div class="card stat-card"><div class="stat-label">CAPTCHA / Login Blocked</div><div class="stat-value" style="color:var(--warning)">${(s.captcha_blocked || 0) + (s.login_required || 0)}</div><div class="stat-sub">${s.captcha_blocked || 0} CAPTCHA · ${s.login_required || 0} login</div></div>
      <div class="card stat-card"><div class="stat-label">Unsupported / Failed</div><div class="stat-value" style="color:var(--danger)">${(s.unsupported || 0) + (s.failed || 0)}</div><div class="stat-sub">${s.unsupported || 0} unsupported · ${s.failed || 0} failed</div></div>
    </div>
    <div class="section-tabs">
      ${tabs.map(([k, lbl]) => `<button class="tab-btn ${tab === k ? "active" : ""}" onclick="state.trackerTab='${k}';renderTracker($('#page-content'))">${esc(lbl)}</button>`).join("")}
    </div>
    <div class="card">
      <div class="card-header"><h3>${tabs.find(([k]) => k === tab)?.[1] || "Applications"}</h3></div>
      <div class="table-wrap"><table>
        <thead><tr><th>Job &amp; Company</th><th>Mode / Outcome</th><th>Resume Used</th><th>Status</th><th>Verified</th><th>Updated</th><th>Actions</th></tr></thead>
        <tbody>
          ${rows.length === 0 ? `<tr><td colspan="7" class="muted">No applications in this view yet.</td></tr>` : ""}
          ${rows.map((a) => `
            <tr>
              <td><b>${esc(a.job?.title)}</b> ${a.job?.is_sample ? `<span class="badge badge-warning">Sample</span>` : ""}<div class="muted">${esc(a.job?.company)} · <code>${esc(a.job?.platform)}</code> · ${a.job?.match_score ?? 0}%</div></td>
              <td><span class="badge ${a.mode_used === "autonomous" ? "badge-success" : "badge-muted"}">${esc(a.mode_used || "manual")}</span><div class="muted">${esc(a.job?.opportunity_status || "")}</div></td>
              <td>${esc(a.resume_label || "—")}</td>
              <td>
                <select onchange="updateAppStatus(${a.id}, this.value)" style="width:155px">
                  ${statuses.map((st) => `<option value="${st}" ${a.status===st?"selected":""}>${st.replace(/_/g," ")}</option>`).join("")}
                </select>
              </td>
              <td>${a.verified_submission ? `<span class="badge badge-success">Verified</span>` : `<span class="badge badge-muted">No</span>`}</td>
              <td class="muted">${a.updated_at ? new Date(a.updated_at).toLocaleString() : ""}</td>
              <td><div class="row">
                ${a.job?.apply_url ? `<a class="btn btn-sm btn-success" href="${esc(a.job.apply_url)}" target="_blank" rel="noopener noreferrer">Apply ↗</a>` : ""}
                <button class="btn btn-sm" onclick="openAppDetail(${a.id})">Review</button>
                <button class="btn btn-sm btn-primary" onclick="runPlaywright(${a.id})">Auto-Apply &amp; Submit</button>
              </div></td>
            </tr>
          `).join("")}
        </tbody>
      </table></div>
    </div>
  `;
  state.cache.apps = data.items;
}
window.updateAppStatus = async (id, st) => { await api(`/api/applications/${id}`, { method: "PATCH", body: { status: st } }); toast(`Status updated to ${st}.`); };
window.openAppDetail = (id) => {
  const a = (state.cache.apps || []).find((x) => x.id === id);
  if (!a) return;
  openModal(`Application #${a.id}: ${a.job?.title}`, `
    <p><b>Company:</b> ${esc(a.job?.company)} · <b>Resume:</b> ${esc(a.resume_label)} · <b>Status:</b> ${statusBadge(a.status)} ${a.job?.apply_url ? `· <a class="btn btn-sm btn-success" href="${esc(a.job.apply_url)}" target="_blank" rel="noopener noreferrer">Open Job Link ↗</a>` : ""}</p>
    ${a.blocked_reason ? `<div class="alert alert-warn">${esc(a.blocked_reason)}</div>` : ""}
    ${a.external_reference ? `<div class="alert alert-ok">Confirmation Reference: <b>${esc(a.external_reference)}</b></div>` : ""}
    ${a.rate_recommendation ? `<p><b>Rate Recommendation:</b> ${esc(a.rate_recommendation)}</p>` : ""}
    <h4>${a.job?.is_freelance ? "Proposal" : "Cover Letter"}</h4>
    <div class="pre-box">${esc(a.proposal_text || a.cover_letter || "(None generated yet)")}</div>
    ${a.form_snapshot?.filled_fields?.length ? `<h4 class="mt-12">Playwright Filled Fields</h4><div class="pre-box">${esc(JSON.stringify(a.form_snapshot.filled_fields, null, 2))}</div>` : ""}
  `);
};
window.runPlaywright = async (id) => {
  const allowSubmit = state.mode === "autonomous" && !state.emergencyStop;
  toast(allowSubmit ? "Launching Playwright to auto-fill AND submit…" : "Launching Playwright to fill form for review…");
  try {
    const res = await api(`/api/applications/${id}/automate`, { method: "POST", body: { allow_submit: allowSubmit } });
    if (res.submitted) toast(`SUBMITTED & VERIFIED! Ref: ${res.external_reference || "confirmed"}`);
    else if (res.ok) toast(`Playwright filled ${res.filled_count} field(s). Status: ${res.opportunity_status || res.status}`);
    else toast(res.reason || (res.blocked_reasons || []).join(" | "), true);
    renderTracker($("#page-content"));
  } catch (err) { toast(err.message, true); }
};

// ==================== 8. GENERATOR ====================
async function renderGenerator(el) {
  const [jobs, resumes] = await Promise.all([api("/api/jobs?page_size=50"), api("/api/resumes")]);
  el.innerHTML = `
    <div class="card">
      <div class="card-header"><h3>Cover Letter, Freelance Proposal &amp; Q&amp;A Generator</h3></div>
      <div class="form-grid">
        <label>Select Opportunity<select id="gen-job">${jobs.items.map((j) => `<option value="${j.id}">${esc(j.title)} — ${esc(j.company)}</option>`).join("")}</select></label>
        <label>Select Resume<select id="gen-res"><option value="">Auto-select best matching resume</option>${resumes.items.map((r) => `<option value="${r.id}">${esc(r.label)}</option>`).join("")}</select></label>
        <label>Document Type<select id="gen-type"><option value="cover_letter">Cover Letter</option><option value="proposal">Freelance Proposal</option><option value="qa_answer">Application Questions Q&amp;A</option></select></label>
      </div>
      <label>Custom Notes (or one question per line for Q&amp;A)<textarea id="gen-notes" rows="3" placeholder="Optional emphasis or screening questions…"></textarea></label>
      <button id="gen-btn" class="btn btn-primary">Generate (Grounded in Selected Resume Only)</button>
      <div id="gen-output" class="mt-16"></div>
    </div>
  `;
  $("#gen-btn").addEventListener("click", async () => {
    const type = $("#gen-type").value;
    const notes = $("#gen-notes").value;
    try {
      toast("Generating document…");
      const res = await api("/api/documents/generate", {
        method: "POST",
        body: {
          job_id: Number($("#gen-job").value),
          resume_id: $("#gen-res").value ? Number($("#gen-res").value) : null,
          doc_type: type,
          custom_instructions: type === "qa_answer" ? "" : notes,
          questions: type === "qa_answer" ? notes.split("\n").filter(Boolean) : [],
        },
      });
      const text = res.cover_letter || res.proposal || JSON.stringify(res.answers, null, 2);
      $("#gen-output").innerHTML = `
        <div class="alert alert-ok">Resume used: <b>${esc(res.resume_label)}</b> · Engine: <code>${esc(res.generated_by || "verified_qa")}</code></div>
        ${res.rate_recommendation ? `<p><b>Rate Recommendation:</b> ${esc(res.rate_recommendation)}</p>` : ""}
        <div class="pre-box">${esc(text)}</div>
      `;
    } catch (err) { toast(err.message, true); }
  });
}

// ==================== 9. WEBSITE INTEGRATIONS (ALL 100 PDF PLATFORMS) ====================
async function renderPlatforms(el) {
  const data = await api("/api/platforms");
  const groups = {
    remote: "1. International Remote-Job Platforms",
    general: "2. General Job Boards with Remote Filters",
    india: "3. India-Focused Job Platforms",
    freelance: "4. Freelance Marketplaces",
    ai_task: "5. AI Training, Data Annotation, Testing & Research",
    specialist: "6. Specialist & Niche Remote Platforms",
  };
  const allItems = data.items || [];
  const pdfCount = allItems.filter((p) => p.slug !== "mock_portal").length;

  el.innerHTML = `
    <div class="card mb-12">
      <div class="row">
        <input id="pl-search" placeholder="Search all ${pdfCount} platforms by name or notes…" style="max-width:280px" />
        <select id="pl-cat" style="max-width:230px">
          <option value="">All Categories (${allItems.length})</option>
          ${Object.entries(groups).map(([k, t]) => `<option value="${k}">${t} (${allItems.filter((p) => p.category === k).length})</option>`).join("")}
        </select>
        <select id="pl-status" style="max-width:170px">
          <option value="">All Statuses</option>
          <option value="working_api">Working API</option>
          <option value="working_rss">Working RSS</option>
          <option value="manual_only">Manual Only</option>
        </select>
        <label class="checkbox-row" style="margin:0"><input type="checkbox" id="pl-shortlist" /> PDF Starter Shortlist Only</label>
        <div class="spacer"></div>
        <span class="badge badge-info">${pdfCount} PDF Directory Platforms</span>
      </div>
      <p class="muted mt-12">Click <b>Open / Apply ↗</b> on any platform to jump straight to its job board and apply manually. Platforms marked <code>working_api</code> / <code>working_rss</code> also sync automatically in Job Discovery. Verify India residency, remote-only status, and never pay to secure a job.</p>
    </div>
    <div id="platforms-list"></div>
  `;

  function draw() {
    const q = ($("#pl-search").value || "").trim().toLowerCase();
    const cat = $("#pl-cat").value;
    const st = $("#pl-status").value;
    const shortlistOnly = $("#pl-shortlist").checked;

    const filtered = allItems.filter((p) => {
      if (cat && p.category !== cat) return false;
      if (st && p.integration_status !== st) return false;
      if (shortlistOnly && !p.is_starter_shortlist) return false;
      if (q && !p.name.toLowerCase().includes(q) && !p.notes.toLowerCase().includes(q) && !p.base_url.toLowerCase().includes(q)) return false;
      return true;
    });

    $("#platforms-list").innerHTML = Object.entries(groups).map(([key, title]) => {
      const rows = filtered.filter((p) => p.category === key);
      if (!rows.length) return "";
      return `
        <div class="card mb-12">
          <div class="card-header"><h3>${title} (${rows.length})</h3></div>
          <div class="table-wrap"><table>
            <thead><tr><th>Platform</th><th>Direct Link</th><th>Honest Status</th><th>Auth / Fees</th><th>Sync</th><th>Notes</th></tr></thead>
            <tbody>
              ${rows.map((p) => `
                <tr>
                  <td><b>${esc(p.name)}</b> ${p.is_starter_shortlist ? `<span class="badge badge-warning">Starter</span>` : ""}</td>
                  <td>${p.base_url ? `<a class="btn btn-sm btn-success" href="${esc(p.base_url)}" target="_blank" rel="noopener noreferrer">Open / Apply ↗</a>` : "—"}</td>
                  <td>${statusBadge(p.integration_status)}<div class="muted"><code>${esc(p.discovery_method)}</code></div></td>
                  <td class="muted">${p.requires_auth ? "Login" : "Public"}${p.has_paid_credits ? " · <b>Credits/Fees</b>" : ""}</td>
                  <td>${
                    (p.integration_status === "working_api" || p.integration_status === "working_rss")
                      ? `<span class="badge badge-success">Auto-Sync ON</span>`
                      : (p.supports_gmail_alerts
                          ? `<span class="badge badge-info" title="Turn on free job alerts in this platform so AutoWork AI imports them from Gmail automatically">Gmail Alerts</span>`
                          : `<span class="badge badge-muted">Manual Only</span>`)
                  }</td>
                  <td class="muted">${esc(p.notes)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table></div>
        </div>
      `;
    }).join("") || `<div class="card"><p class="muted">No platforms match your current filter.</p></div>`;
  }

  ["pl-search", "pl-cat", "pl-status", "pl-shortlist"].forEach((id) => {
    const node = $("#" + id);
    node.addEventListener(id === "pl-search" ? "input" : "change", draw);
  });
  draw();
}
window.togglePlatform = async (slug, enabled) => { await api(`/api/platforms/${slug}`, { method: "PATCH", body: { enabled } }); toast(`${slug} ${enabled ? "enabled" : "disabled"}.`); };

// ==================== 10. AI PROVIDERS & FREE-TIER MODELS (GEMINI + GROQ + OPENROUTER + MORE + OLLAMA) ====================
async function renderOllama(el) {
  const [ai, data] = await Promise.all([api("/api/ai/providers"), api("/api/ollama/status")]);
  const c = data.config;
  const h = data.health;

  el.innerHTML = `
    <div class="card mb-12">
      <div class="card-header">
        <h3>Multi-Provider AI Router (Auto-Fallback Across Free-Tier APIs)</h3>
        <span class="badge badge-success">${(ai.active_fallback_chain || []).length} Ready</span>
      </div>
      <p class="muted mb-12">Pick any strong cloud model (<b>Google Gemini</b>, <b>Groq</b>, <b>OpenRouter :free</b>, <b>Mistral</b>, <b>Cerebras</b>, <b>GitHub Models</b>, <b>SambaNova</b>, <b>NVIDIA NIM</b>, Custom, or Ollama). If one hits a rate limit or goes down, AutoWork AI automatically fails over to the next configured provider!</p>
      <div class="row">
        <label style="margin:0;min-width:240px">Primary Provider
          <select id="ai-primary">
            ${(ai.providers || []).map((p) => `<option value="${esc(p.id)}" ${p.id === ai.primary_provider ? "selected" : ""}>${esc(p.name)}${p.has_key || p.id === "ollama" ? " ✓" : " (add key below)"}</option>`).join("")}
          </select>
        </label>
        <label class="checkbox-row" style="margin:18px 0 0"><input type="checkbox" id="ai-fallback" ${ai.auto_fallback ? "checked" : ""}/> Auto-Fallback Across Configured Providers</label>
        <button id="ai-save-router" class="btn btn-primary" style="margin-top:18px">Save Routing Settings</button>
      </div>
      <div class="mt-12">
        <b>Active Fallback Chain:</b>
        <div class="tag-list mt-12">
          ${(ai.active_fallback_chain || []).length ? ai.active_fallback_chain.map((x, i) => `<span class="badge ${i===0?"badge-success":"badge-info"}">${i+1}. ${esc(x)}</span>`).join("") : `<span class="badge badge-warning">No provider ready yet — paste a free API key below (Gemini recommended).</span>`}
        </div>
      </div>
    </div>

    <div class="grid grid-2 mb-12">
      ${(ai.providers || []).filter((p) => p.id !== "ollama").map((p) => `
        <div class="card">
          <div class="card-header">
            <div>
              <h3>${esc(p.name)} ${p.is_primary ? `<span class="badge badge-success">Primary</span>` : ""}</h3>
              <p class="muted">${esc(p.free_tier_note)}</p>
            </div>
            ${p.signup_url ? `<a class="btn btn-sm btn-success" href="${esc(p.signup_url)}" target="_blank" rel="noopener noreferrer">Get Free Key ↗</a>` : ""}
          </div>
          <label class="checkbox-row"><input type="checkbox" id="pv-en-${esc(p.id)}" ${p.enabled ? "checked" : ""}/> Enabled in fallback chain</label>
          <label>Model<input id="pv-model-${esc(p.id)}" list="dl-${esc(p.id)}" value="${esc(p.model)}" placeholder="Model ID"/><datalist id="dl-${esc(p.id)}">${(p.suggested_models || []).map((m) => `<option value="${esc(m)}">`).join("")}</datalist></label>
          <label>API Base URL<input id="pv-url-${esc(p.id)}" value="${esc(p.base_url)}" placeholder="https://.../v1"/></label>
          <label>API Key ${p.has_key ? `<span class="badge badge-success" style="width:fit-content">Key Saved (encrypted)</span>` : `<span class="badge badge-muted" style="width:fit-content">Not set</span>`}
            <input type="password" id="pv-key-${esc(p.id)}" placeholder="${p.has_key ? "Leave blank to keep saved key" : "Paste free API key"}" autocomplete="off"/>
          </label>
          <div class="row mt-12">
            <button class="btn btn-sm btn-primary" onclick="saveProvider('${esc(p.id)}')">Save</button>
            <button class="btn btn-sm btn-success" onclick="testProvider('${esc(p.id)}')">Test Live</button>
            ${p.has_key ? `<button class="btn btn-sm btn-danger" onclick="clearProviderKey('${esc(p.id)}')">Clear Key</button>` : ""}
          </div>
          <div id="pv-out-${esc(p.id)}" class="mt-12"></div>
        </div>
      `).join("")}
    </div>

    <div class="grid grid-2">
      <div class="card">
        <div class="card-header"><h3>Ollama (Local / Cloud Backup)</h3>${h.connected ? `<span class="badge badge-success">Connected</span>` : `<span class="badge badge-danger">Disconnected</span>`}</div>
        <div class="alert alert-warn" style="font-size:12px">
          <b>Using <code>:cloud</code> / <code>-cloud</code> models (e.g. <code>glm-5.3-flash:cloud</code>)?</b><br/>
          • <b>Local (<code>http://localhost:11434</code>):</b> run <code>ollama signin</code> and <code>ollama pull &lt;model&gt;:cloud</code>.<br/>
          • <b>Direct Cloud (<code>https://ollama.com</code>):</b> paste your Ollama API key below.
        </div>
        ${h.notice ? `<div class="alert alert-ok" style="font-size:12px">${esc(h.notice)}</div>` : ""}
        <form id="ollama-form">
          <label>Ollama Server URL<input id="ol-url" value="${esc(c.ollama_base_url)}" required/></label>
          <label>Model Name<input id="ol-model" list="ol-models" value="${esc(c.ollama_model)}" placeholder="e.g. llama3.2:latest, glm-5.3-flash:cloud"/><datalist id="ol-models">${(h.models || []).map((m) => `<option value="${esc(m.name)}">`).join("")}</datalist></label>
          <label>Ollama API Key (optional) ${c.has_api_key ? `<span class="badge badge-success" style="width:fit-content">Key Saved (encrypted)</span>` : ""}
            <input type="password" id="ol-key" placeholder="${c.has_api_key ? "Leave blank to keep saved key" : "Optional Bearer API key"}" autocomplete="off"/>
          </label>
          ${c.has_api_key ? `<label class="checkbox-row"><input type="checkbox" id="ol-clear-key"/> Clear saved Ollama API key</label>` : ""}
          <div class="form-grid">
            <label>Temperature<input type="number" step="0.05" min="0" max="2" id="ol-temp" value="${c.ollama_temperature}"/></label>
            <label>Context Window (num_ctx)<input type="number" id="ol-ctx" value="${c.ollama_num_ctx}"/></label>
            <label>Timeout (seconds)<input type="number" id="ol-to" value="${c.ollama_timeout_seconds}"/></label>
          </div>
          <div class="row">
            <button type="submit" class="btn btn-primary">Save Ollama Settings</button>
            <button type="button" id="ol-test" class="btn btn-success">Test Ollama</button>
          </div>
        </form>
        <div id="ol-test-out" class="mt-12"></div>
      </div>
      <div class="card">
        <div class="card-header"><h3>Local Ollama Installed Models</h3></div>
        ${!h.connected ? `<div class="alert alert-error">${esc(h.error)}</div><p class="muted">You don't need Ollama running if you configure Gemini, Groq, OpenRouter, or any free-tier cloud provider above!</p>` : `
          <div class="table-wrap"><table>
            <thead><tr><th>Model</th><th>Size</th><th>Params</th><th>Family</th><th>Use</th></tr></thead>
            <tbody>
              ${(h.models || []).map((m) => `<tr><td><code>${esc(m.name)}</code></td><td>${m.size_gb} GB</td><td>${esc(m.parameter_size)}</td><td>${esc(m.family)}</td><td><button class="btn btn-sm" onclick="$('#ol-model').value='${esc(m.name)}'">Select</button></td></tr>`).join("")}
            </tbody>
          </table></div>
        `}
      </div>
    </div>
  `;

  $("#ai-save-router").addEventListener("click", async () => {
    try {
      await api("/api/ai/providers", {
        method: "PUT",
        body: { primary_provider: $("#ai-primary").value, auto_fallback: $("#ai-fallback").checked },
      });
      toast("AI routing & fallback settings saved!");
      navigate("ollama");
    } catch (err) { toast(err.message, true); }
  });
  $("#ollama-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/ollama/config", {
        method: "PUT",
        body: {
          ollama_base_url: $("#ol-url").value,
          ollama_model: $("#ol-model").value,
          ollama_api_key: $("#ol-key").value || null,
          clear_api_key: $("#ol-clear-key") ? $("#ol-clear-key").checked : false,
          ollama_temperature: Number($("#ol-temp").value),
          ollama_num_ctx: Number($("#ol-ctx").value),
          ollama_timeout_seconds: Number($("#ol-to").value),
        },
      });
      toast(res.health.connected ? "Ollama settings saved!" : "Saved, but Ollama server is unreachable.", !res.health.connected);
      navigate("ollama");
    } catch (err) { toast(err.message, true); }
  });
  $("#ol-test").addEventListener("click", async () => {
    $("#ol-test-out").innerHTML = `<p class="muted">Testing generation…</p>`;
    const res = await api("/api/ollama/test", { method: "POST" });
    $("#ol-test-out").innerHTML = res.ok
      ? `<div class="alert alert-ok">Test passed in <b>${res.latency_ms}ms</b> using <code>${esc(res.model)}</code>.<div class="mt-12">${esc(res.response)}</div></div>`
      : `<div class="alert alert-error">${esc(res.error)}</div>`;
  });
}

window.saveProvider = async (pid) => {
  try {
    const pdata = {
      enabled: $("#pv-en-" + pid).checked,
      model: $("#pv-model-" + pid).value.trim(),
      base_url: $("#pv-url-" + pid).value.trim(),
    };
    const keyVal = $("#pv-key-" + pid).value.trim();
    if (keyVal) pdata.api_key = keyVal;
    const providers = {};
    providers[pid] = pdata;
    await api("/api/ai/providers", { method: "PUT", body: { providers } });
    toast(`Saved ${pid} settings!`);
    navigate("ollama");
  } catch (err) { toast(err.message, true); }
};
window.clearProviderKey = async (pid) => {
  const providers = {};
  providers[pid] = { clear_key: true };
  await api("/api/ai/providers", { method: "PUT", body: { providers } });
  toast(`Cleared saved key for ${pid}.`);
  navigate("ollama");
};
window.testProvider = async (pid) => {
  const out = $("#pv-out-" + pid);
  out.innerHTML = `<p class="muted">Testing ${esc(pid)}…</p>`;
  try {
    const res = await api(`/api/ai/providers/${pid}/test`, { method: "POST" });
    out.innerHTML = res.ok
      ? `<div class="alert alert-ok">Passed in <b>${res.latency_ms}ms</b> (${esc(res.model)}): ${esc(res.response)}</div>`
      : `<div class="alert alert-error">${esc(res.error)}</div>`;
  } catch (err) {
    out.innerHTML = `<div class="alert alert-error">${esc(err.message)}</div>`;
  }
};

// ==================== 11. AUTOMATION SETTINGS ====================
async function renderAutomation(el) {
  const s = await api("/api/automation/settings");
  el.innerHTML = `
    <div class="card">
      <div class="card-header"><h3>Autonomy Mode, Scoring Weights &amp; Safety Controls</h3></div>
      <form id="auto-form">
        <div class="form-grid">
          <label>Operating Mode
            <select id="as-mode">
              <option value="discovery" ${s.global_mode==="discovery"?"selected":""}>MODE A — Discovery Only</option>
              <option value="preparation" ${s.global_mode==="preparation"?"selected":""}>MODE B — Preparation (Fill &amp; Review)</option>
              <option value="autonomous" ${s.global_mode==="autonomous"?"selected":""}>MODE C — Autonomous (Permitted Auto-Submit)</option>
            </select>
          </label>
          <label>Discovery Schedule Interval
            <select id="as-int">
              ${[2,4,8,12,24].map((h) => `<option value="${h}" ${s.schedule_interval_hours===h?"selected":""}>Every ${h} hours</option>`).join("")}
            </select>
          </label>
          <label>Max Daily Applications<input type="number" id="as-max" value="${s.max_daily_applications}"/></label>
          <label>Manual Email Alert Threshold (&gt; %)<input type="number" id="as-manual" value="${s.manual_alert_min_score ?? 50}"/></label>
          <label>Min Auto-Apply Score (%)<input type="number" id="as-min" value="${s.min_auto_apply_score}"/></label>
          <label>Excellent Threshold (%)<input type="number" id="as-te" value="${s.threshold_excellent}"/></label>
          <label>Strong Threshold (%)<input type="number" id="as-ts" value="${s.threshold_strong}"/></label>
          <label>Manual Review Threshold (%)<input type="number" id="as-tr" value="${s.threshold_review}"/></label>
        </div>
        <h4>Scoring Weights</h4>
        <div class="form-grid">
          <label>Technical Skills<input type="number" id="w-sk" value="${s.weight_skills}"/></label>
          <label>Experience Relevance<input type="number" id="w-ex" value="${s.weight_experience}"/></label>
          <label>Location Eligibility<input type="number" id="w-loc" value="${s.weight_location}"/></label>
          <label>Education<input type="number" id="w-ed" value="${s.weight_education}"/></label>
          <label>Salary Compatibility<input type="number" id="w-sal" value="${s.weight_salary}"/></label>
          <label>Employment Type<input type="number" id="w-emp" value="${s.weight_employment_type}"/></label>
        </div>
        <label class="checkbox-row"><input type="checkbox" id="as-sched" ${s.scheduler_enabled?"checked":""}/> Enable Scheduled Background Discovery</label>
        <label class="checkbox-row"><input type="checkbox" id="as-legal" ${s.require_approval_for_legal?"checked":""}/> Always Pause for Legal Declarations / Signatures</label>
        <label class="checkbox-row"><input type="checkbox" id="as-free" ${s.require_approval_for_freelance?"checked":""}/> Require Approval Before Freelance Proposal Submission</label>
        <label class="checkbox-row"><input type="checkbox" id="as-paid" ${s.allow_paid_credits?"checked":""}/> Allow Paid Application Credits (recommended: OFF)</label>
        <div class="row mt-12">
          <button type="submit" class="btn btn-primary">Save Settings &amp; Re-Match</button>
          <button type="button" id="as-run-auto" class="btn btn-success">Run Autonomous Cycle Now</button>
          <button type="button" id="as-queue" class="btn">Queue Discovery + Auto Cycle</button>
        </div>
      </form>
    </div>
  `;
  $("#auto-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/automation/settings", {
        method: "PUT",
        body: {
          global_mode: $("#as-mode").value, schedule_interval_hours: Number($("#as-int").value),
          max_daily_applications: Number($("#as-max").value),
          manual_alert_min_score: Number($("#as-manual").value),
          min_auto_apply_score: Number($("#as-min").value),
          threshold_excellent: Number($("#as-te").value), threshold_strong: Number($("#as-ts").value), threshold_review: Number($("#as-tr").value),
          weight_skills: Number($("#w-sk").value), weight_experience: Number($("#w-ex").value), weight_location: Number($("#w-loc").value),
          weight_education: Number($("#w-ed").value), weight_salary: Number($("#w-sal").value), weight_employment_type: Number($("#w-emp").value),
          scheduler_enabled: $("#as-sched").checked, require_approval_for_legal: $("#as-legal").checked,
          require_approval_for_freelance: $("#as-free").checked, allow_paid_credits: $("#as-paid").checked,
        },
      });
      toast("Automation settings saved & jobs re-matched.");
      navigate("automation");
    } catch (err) { toast(err.message, true); }
  });
  $("#as-run-auto").addEventListener("click", async () => {
    toast("Running hybrid autonomous cycle…");
    try {
      const res = await api("/api/automation/run-autonomous-now", { method: "POST", body: { limit: 30 } });
      if (!res.ok) return toast(res.error || "Blocked.", true);
      toast(`Cycle done: ${res.auto_submitted} auto-submitted, ${res.manual_alerts_sent} manual alert(s) emailed.`);
    } catch (err) { toast(err.message, true); }
  });
  $("#as-queue").addEventListener("click", async () => {
    const res = await api("/api/automation/queue-discovery", { method: "POST" });
    toast(`Queued background discovery + autonomous task #${res.task_id}.`);
  });
}

// ==================== 12. ACTIVITY LOGS ====================
async function renderLogs(el) {
  const data = await api("/api/logs?limit=100");
  el.innerHTML = `<div class="card"><div class="card-header"><h3>Activity Logs (${data.items.length})</h3></div>
    <div class="table-wrap"><table><thead><tr><th>Time</th><th>Level</th><th>Module</th><th>Action</th><th>Message</th></tr></thead><tbody>
    ${data.items.map((l) => `<tr><td class="muted">${new Date(l.created_at).toLocaleString()}</td><td><span class="badge ${l.level==="ERROR"||l.level==="CRITICAL"?"badge-danger":l.level==="WARNING"?"badge-warning":"badge-info"}">${esc(l.level)}</span></td><td><code>${esc(l.module)}</code></td><td>${esc(l.action)}</td><td>${esc(l.message)}</td></tr>`).join("")}
    </tbody></table></div></div>`;
}

// ==================== 13. NOTIFICATIONS & EMAIL ALERTS ====================
async function renderNotifications(el) {
  const [data, settings] = await Promise.all([
    api("/api/notifications"),
    api("/api/automation/settings"),
  ]);
  el.innerHTML = `
    <div class="card mb-12">
      <div class="card-header">
        <h3>Email Alerts &amp; Confirmations (SMTP)</h3>
        ${settings.smtp_enabled ? `<span class="badge badge-success">Email Alerts Enabled</span>` : `<span class="badge badge-warning">In-App Only (Configure SMTP below)</span>`}
      </div>
      <p class="muted mb-12">Get emailed automatically whenever you submit an application (manual or Playwright), hit interview/offer, or when anything fails (automation error, CAPTCHA pause, discovery error, Ollama disconnect, background task failure, or server error).</p>
      <div class="alert alert-ok" style="font-size:12px">
        <b>Quick SMTP tip:</b> For Gmail use host <code>smtp.gmail.com</code>, port <code>587</code>, your Gmail address as Username/From, and a <b>Google App Password</b> (not your regular password). Outlook: <code>smtp.office365.com</code> port <code>587</code>. SSL providers: port <code>465</code>.
      </div>
      <form id="smtp-form">
        <label class="checkbox-row"><input type="checkbox" id="smtp-en" ${settings.smtp_enabled ? "checked" : ""}/> Enable Email Confirmations &amp; Failure Alerts</label>
        <div class="form-grid">
          <label>Send Alerts To (Recipient Email)<input type="email" id="smtp-to" value="${esc(settings.smtp_to_email)}" placeholder="you@gmail.com"/></label>
          <label>From Email<input type="email" id="smtp-from" value="${esc(settings.smtp_from_email)}" placeholder="you@gmail.com"/></label>
          <label>SMTP Host<input id="smtp-host" value="${esc(settings.smtp_host)}" placeholder="smtp.gmail.com"/></label>
          <label>SMTP Port<input type="number" id="smtp-port" value="${settings.smtp_port || 587}"/></label>
          <label>SMTP Username<input id="smtp-user" value="${esc(settings.smtp_username)}" placeholder="you@gmail.com"/></label>
          <label>SMTP Password / App Password ${settings.has_smtp_password ? `<span class="badge badge-success" style="width:fit-content">Saved (encrypted)</span>` : ""}
            <input type="password" id="smtp-pass" placeholder="${settings.has_smtp_password ? "Leave blank to keep saved password" : "App Password"}" autocomplete="off"/>
          </label>
        </div>
        <div class="row mt-12">
          <button type="submit" class="btn btn-primary">Save Email Settings</button>
          <button type="button" id="smtp-test-btn" class="btn btn-success">Send Test Email</button>
          <button type="button" id="imap-sync-btn" class="btn btn-primary">Import Job Alerts From Gmail Now</button>
          <button type="button" id="digest-preview-btn" class="btn">Preview Daily Digest</button>
          <button type="button" id="digest-send-btn" class="btn btn-warning">Send Daily Digest Email Now</button>
        </div>
        <p class="muted mt-12" style="font-size:12px"><b>Auto-Import Official Job Alerts:</b> Turn on free Job Alerts inside LinkedIn, Indeed, Wellfound, Naukri, Upwork, Freelancer, Glassdoor, Internshala, Instahyre, Cutshort, Outlier, DataAnnotation, etc. AutoWork AI reads those emails via read-only Gmail IMAP (same App Password), matches every job against all your resumes, and emails you a 12-field alert + attached resume for every match <b>&gt; 50%</b>.</p>
      </form>
      <div id="smtp-test-out" class="mt-12"></div>
    </div>

    <div class="card"><div class="card-header"><h3>Notifications History (${data.items.length})</h3><button id="mark-all-read" class="btn btn-sm">Mark All Read</button></div>
      ${data.items.length === 0 ? `<p class="muted">No notifications yet.</p>` : data.items.map((n) => `
        <div class="alert ${n.severity==="error"?"alert-error":n.severity==="warning"?"alert-warn":"alert-ok"}" style="opacity:${n.is_read?0.72:1}">
          <div class="row" style="justify-content:space-between">
            <span><b>${esc(n.title)}</b> <span class="muted">· ${new Date(n.created_at).toLocaleString()}</span></span>
            <span class="badge ${n.email_sent ? "badge-success" : "badge-muted"}">${n.email_sent ? "Email Sent" : "In-App Only"}</span>
          </div>
          <div class="mt-12" style="white-space:pre-wrap">${esc(n.message)}</div>
        </div>`).join("")}
    </div>
  `;

  $("#smtp-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const body = {
        smtp_enabled: $("#smtp-en").checked,
        smtp_to_email: $("#smtp-to").value.trim(),
        smtp_from_email: $("#smtp-from").value.trim(),
        smtp_host: $("#smtp-host").value.trim(),
        smtp_port: Number($("#smtp-port").value || 587),
        smtp_username: $("#smtp-user").value.trim(),
      };
      if ($("#smtp-pass").value) body.smtp_password = $("#smtp-pass").value;
      await api("/api/automation/settings", { method: "PUT", body });
      toast("Email notification settings saved.");
      navigate("notifications");
    } catch (err) { toast(err.message, true); }
  });
  $("#smtp-test-btn").addEventListener("click", async () => {
    $("#smtp-test-out").innerHTML = `<p class="muted">Sending test email…</p>`;
    try {
      const res = await api("/api/notifications/test-email", { method: "POST" });
      $("#smtp-test-out").innerHTML = res.ok
        ? `<div class="alert alert-ok">Test email delivered successfully! Check your inbox.</div>`
        : `<div class="alert alert-error">Failed to send test email: ${esc(res.error)}</div>`;
    } catch (err) {
      $("#smtp-test-out").innerHTML = `<div class="alert alert-error">${esc(err.message)}</div>`;
    }
  });
  $("#imap-sync-btn").addEventListener("click", async () => {
    $("#smtp-test-out").innerHTML = `<p class="muted">Reading recent job-alert emails from Gmail (read-only IMAP)…</p>`;
    try {
      const res = await api("/api/notifications/ingest-job-alerts", { method: "POST" });
      $("#smtp-test-out").innerHTML = res.ok
        ? `<div class="alert alert-ok">Scanned <b>${res.emails_scanned}</b> email(s) · Matched <b>${res.alert_emails_matched}</b> job-alert email(s) · Found <b>${res.new_jobs}</b> new job(s) (${res.duplicates} duplicate(s)).</div>`
        : `<div class="alert alert-error">IMAP sync failed: ${esc(res.error)}</div>`;
    } catch (err) {
      $("#smtp-test-out").innerHTML = `<div class="alert alert-error">${esc(err.message)}</div>`;
    }
  });
  $("#digest-preview-btn").addEventListener("click", async () => {
    try {
      const res = await api("/api/notifications/digest-preview");
      openModal(`Daily Digest Preview: ${res.subject}`, `<div class="pre-box">${esc(res.body)}</div>`);
    } catch (err) { toast(err.message, true); }
  });
  $("#digest-send-btn").addEventListener("click", async () => {
    $("#smtp-test-out").innerHTML = `<p class="muted">Sending daily digest…</p>`;
    try {
      const res = await api("/api/notifications/send-digest", { method: "POST" });
      $("#smtp-test-out").innerHTML = res.ok
        ? `<div class="alert alert-ok">Daily Digest emailed! (${res.counts.newly_discovered} new, ${res.counts.strong_matches} strong, ${res.counts.manual_queue} manual)</div>`
        : `<div class="alert alert-error">Digest saved in-app; email failed: ${esc(res.error)}</div>`;
    } catch (err) { toast(err.message, true); }
  });
  $("#mark-all-read").addEventListener("click", async () => { await api("/api/notifications/read-all", { method: "POST" }); navigate("notifications"); });
}

// ==================== AI ASSISTANT CHATBOT (FULL PAGE + FLOATING WIDGET) ====================
function fmtChatText(raw) {
  let s = esc(raw || "");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  return s;
}

function renderChatMessagesHtml(items) {
  if (!items || !items.length) {
    return `<div class="chat-bubble chat-bot">Hi! I have full live visibility into your AutoWork AI platform — resumes, jobs, match &amp; authenticity scores, autonomous submission history, blockers, logs, emails, and AI providers.<br/><br/>Ask me anything (e.g. <em>"What's going on right now?"</em>, <em>"Why didn't it auto-submit?"</em>, or <em>"Run autonomous cycle"</em>).</div>`;
  }
  return items.map((m) => `
    <div class="chat-bubble ${m.role === "user" ? "chat-user" : "chat-bot"}">
      <div>${m.role === "user" ? esc(m.content) : fmtChatText(m.content)}</div>
      ${m.role === "assistant" ? `<div class="chat-meta">${m.provider_used ? `via ${esc(m.provider_used)}` : ""}${m.action_taken?.action ? ` · action: ${esc(m.action_taken.action)}` : ""}</div>` : ""}
    </div>
  `).join("");
}

async function loadChatInto(container) {
  try {
    const res = await api("/api/chat/history?limit=60");
    container.innerHTML = renderChatMessagesHtml(res.items);
    container.scrollTop = container.scrollHeight;
  } catch (err) {
    container.innerHTML = `<div class="alert alert-error">${esc(err.message)}</div>`;
  }
}

let _chatBusy = false;
async function sendChatTo(text, container, inputEl, submitBtn = null) {
  const msg = (text || "").trim();
  if (!msg || _chatBusy) return;
  _chatBusy = true;
  if (inputEl) {
    inputEl.value = "";
    inputEl.disabled = true;
  }
  if (submitBtn) {
    submitBtn.dataset.origLabel = submitBtn.textContent;
    submitBtn.textContent = "Sending…";
    submitBtn.disabled = true;
  }
  const tempUser = document.createElement("div");
  tempUser.className = "chat-bubble chat-user";
  tempUser.textContent = msg;
  container.appendChild(tempUser);
  const thinking = document.createElement("div");
  thinking.className = "chat-bubble chat-bot muted";
  thinking.textContent = "Checking live platform data…";
  container.appendChild(thinking);
  container.scrollTop = container.scrollHeight;
  try {
    await api("/api/chat", { method: "POST", body: { message: msg } });
    await loadChatInto(container);
    const ov = await api("/api/overview").catch(() => null);
    updateTopbarChips(ov);
  } catch (err) {
    const errMsg = err?.message || "Chat request failed — check that the backend server is running.";
    thinking.className = "chat-bubble chat-bot";
    thinking.style.borderColor = "var(--danger)";
    thinking.style.color = "var(--danger)";
    thinking.textContent = `Error: ${errMsg}`;
    toast(`AI Chat error: ${errMsg}`, true);
  } finally {
    _chatBusy = false;
    if (inputEl) {
      inputEl.disabled = false;
      inputEl.focus();
    }
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.textContent = submitBtn.dataset.origLabel || "Send";
    }
  }
}

async function renderAssistant(el) {
  const quickPrompts = [
    "Give me a complete status summary of what's going on right now.",
    "How many jobs were autonomously submitted vs blocked?",
    "Show my top 5 matching jobs and what I should do next.",
    "Why haven't some jobs auto-applied yet?",
    "Check my AI providers, Gmail alerts, and scheduler health.",
    "Run autonomous cycle",
  ];
  el.innerHTML = `
    <div class="card chat-page-card">
      <div class="card-header">
        <div><h3>AutoWork AI Assistant</h3><p class="muted">Live read access to your entire database + safe tracking &amp; action controls</p></div>
        <button id="chat-clear-btn" class="btn btn-sm btn-danger">Clear Chat</button>
      </div>
      <div class="tag-list mb-12">
        ${quickPrompts.map((p) => `<button class="btn btn-sm chat-qp" data-q="${esc(p)}">${esc(p)}</button>`).join("")}
      </div>
      <div id="chat-page-msgs" class="chat-msgs" style="background:var(--bg);border-radius:10px;border:1px solid var(--border)"></div>
      <form id="chat-page-form" class="chat-input-row" style="border-top:0;padding:12px 0 0;background:transparent">
        <input id="chat-page-input" placeholder="Ask about jobs, applications, scores, errors, or say 'run discovery' / 'mark application #3 as interview'…" autocomplete="off" />
        <button id="chat-page-send" type="submit" class="btn btn-primary">Send</button>
      </form>
    </div>
  `;
  const box = $("#chat-page-msgs");
  const inp = $("#chat-page-input");
  const sendBtn = $("#chat-page-send");
  await loadChatInto(box);
  $("#chat-page-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendChatTo(inp.value, box, inp, sendBtn);
  });
  el.querySelectorAll(".chat-qp").forEach((b) => {
    b.addEventListener("click", () => sendChatTo(b.dataset.q, box, inp, sendBtn));
  });
  $("#chat-clear-btn").addEventListener("click", async () => {
    if (!confirm("Clear chat history?")) return;
    await api("/api/chat/history", { method: "DELETE" });
    await loadChatInto(box);
  });
}

// Floating widget bindings
$("#chat-fab")?.addEventListener("click", async () => {
  const w = $("#chat-widget");
  w.classList.toggle("hidden");
  if (!w.classList.contains("hidden")) {
    await loadChatInto($("#chat-widget-msgs"));
    $("#chat-widget-input")?.focus();
  }
});
$("#chat-widget-close")?.addEventListener("click", () => $("#chat-widget")?.classList.add("hidden"));
$("#chat-widget-expand")?.addEventListener("click", () => {
  $("#chat-widget")?.classList.add("hidden");
  navigate("assistant");
});
$("#chat-widget-form")?.addEventListener("submit", (e) => {
  e.preventDefault();
  sendChatTo(
    $("#chat-widget-input").value,
    $("#chat-widget-msgs"),
    $("#chat-widget-input"),
    $("#chat-widget-form button[type='submit']"),
  );
});

// ==================== 14. CLOUD SERVER STATUS ====================
async function renderCloud(el) {
  const s = await api("/api/system/status");
  el.innerHTML = `
    <div class="grid grid-3">
      <div class="card"><h3>Database</h3><p>Status: ${s.database.connected?`<span class="badge badge-success">Connected</span>`:`<span class="badge badge-danger">Down</span>`}</p><p>Dialect: <code>${esc(s.database.dialect)}</code></p><p class="muted">${s.database.production_ready?"PostgreSQL production-ready":"SQLite local dev (switch DATABASE_URL to PostgreSQL in cloud)"}</p></div>
      <div class="card"><h3>Runtime &amp; Scheduler</h3><p>Python: <code>${esc(s.runtime.python_version)}</code></p><p>Celery/Redis: <code>${s.runtime.celery_enabled?"Enabled":"DB Queue (dev)"}</code></p><p>Scheduler: ${s.scheduler.running?`<span class="badge badge-success">Running</span>`:`<span class="badge badge-warning">Stopped</span>`}</p></div>
      <div class="card"><h3>Privacy &amp; Backup</h3><p class="muted">Export your metadata or securely wipe personal resume data.</p><div class="row mt-12"><a class="btn btn-sm btn-primary" href="/api/system/export" target="_blank">Export Data</a></div></div>
    </div>
    <div class="card mt-16">
      <div class="card-header"><h3>Background Task Queue</h3></div>
      <div class="table-wrap"><table><thead><tr><th>ID</th><th>Type</th><th>Status</th><th>Attempts</th><th>Created</th><th>Error</th></tr></thead><tbody>
        ${s.tasks.length===0?`<tr><td colspan="6" class="muted">No background tasks queued yet.</td></tr>`:s.tasks.map((t) => `<tr><td>#${t.id}</td><td><code>${esc(t.task_type)}</code></td><td>${statusBadge(t.status)}</td><td>${t.attempts}/${t.max_attempts}</td><td class="muted">${new Date(t.created_at).toLocaleString()}</td><td class="muted">${esc(t.last_error)}</td></tr>`).join("")}
      </tbody></table></div>
    </div>
  `;
}

// Boot
if (state.token) showApp();
