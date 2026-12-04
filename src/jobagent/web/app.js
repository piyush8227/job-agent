// ============ Job Agent UI ============
// Plain ES module, no build step. All data is rendered with textContent (never innerHTML), so text from
// job descriptions or the knowledge base can't inject markup.

// ---------- tiny DOM helper ----------
function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else if (k === "svg") el.innerHTML = v; // trusted, static icon markup only
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const $ = (sel, root = document) => root.querySelector(sel);
// replaceChildren(null) would render the text "null": skip empty slots everywhere, like h() does
const nativeReplace = Element.prototype.replaceChildren;
Element.prototype.replaceChildren = function (...kids) {
  return nativeReplace.apply(this, kids.flat(Infinity).filter((k) => k != null && k !== false));
};

// ---------- icons (static SVG) ----------
const P = {
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.6A8 8 0 1 1 21 12z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/>',
  book: '<path d="M4 4.5A2.5 2.5 0 0 1 6.5 2H20v17H6.5A2.5 2.5 0 0 0 4 21.5z"/><path d="M4 19.5V4.5M8 7h8M8 11h6"/>',
  wand: '<path d="m15 4 5 5L9 20H4v-5z"/><path d="m12.5 6.5 5 5M19 2v3M17.5 3.5h3M5 3v2M4 4h2"/>',
  brief: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M3 13h18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  alert: '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  file: '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5"/>',
  folder: '<path d="M3 6a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>',
  down: '<path d="M12 4v12M6 11l6 6 6-6M5 20h14"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  back: '<path d="M19 12H5M11 18l-6-6 6-6"/>',
  shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/><path d="m9 12 2 2 4-4"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  refresh: '<path d="M20 11a8 8 0 0 0-14.9-3M4 13a8 8 0 0 0 14.9 3"/><path d="M4 4v4h4M20 20v-4h-4"/>',
  job: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V5h6v2"/>',
  play: '<circle cx="12" cy="12" r="9"/><path d="M10 8.5v7l6-3.5z"/>',
  send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  radar: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="M12 12l6-6"/><circle cx="12" cy="12" r="1"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  cursor: '<path d="M5 3l6 17 2.4-7L20 10.5z"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 0 1 1-1h10"/>',
  pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
  grip: '<circle cx="9" cy="6" r="1.2"/><circle cx="15" cy="6" r="1.2"/><circle cx="9" cy="12" r="1.2"/><circle cx="15" cy="12" r="1.2"/><circle cx="9" cy="18" r="1.2"/><circle cx="15" cy="18" r="1.2"/>',
  up: '<path d="m6 15 6-6 6 6"/>',
  chev: '<path d="m6 9 6 6 6-6"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
  bulb: '<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
};
const icon = (name, cls = "") =>
  h("span", { class: `ico-wrap ${cls}`, "aria-hidden": "true", style: { display: "inline-flex" },
    svg: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${P[name] || ""}</svg>` });

// ---------- storage (never throws) ----------
const store = {
  get(k, d = null) { try { const v = localStorage.getItem("ja." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("ja." + k, JSON.stringify(v)); } catch {} },
  del(k) { try { localStorage.removeItem("ja." + k); } catch {} },
};

// ---------- toasts ----------
function toast(msg, type = "info", ms = 4200) {
  const ic = { ok: "check", bad: "alert", warn: "alert", info: "info" }[type] || "info";
  const t = h("div", { class: `toast ${type}`, role: type === "bad" ? "alert" : "status" }, icon(ic), h("div", {}, msg));
  $("#toasts").append(t);
  const kill = () => { t.classList.add("out"); setTimeout(() => t.remove(), 320); };
  setTimeout(kill, ms);
  t.addEventListener("click", kill);
}

// ---------- API with timeouts, retries and offline detection ----------
class ApiError extends Error { constructor(msg, status) { super(msg); this.status = status; } }
let online = true;
function setOnline(v) {
  if (v === online) return;
  online = v;
  $("#conn-banner").hidden = v;
  if (v) toast("Reconnected to the server.", "ok", 2500);
}
async function api(path, { method = "GET", body, retries = method === "GET" ? 2 : 0, timeout = 20000 } = {}) {
  let lastErr;
  for (let attempt = 0; attempt <= retries; attempt++) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeout);
    try {
      const res = await fetch(path, {
        method, signal: ctrl.signal,
        headers: body ? { "Content-Type": "application/json" } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      clearTimeout(timer);
      setOnline(true);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        let msg = data.detail || `Request failed (${res.status})`;
        if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(-1)[0] || "input"}: ${d.msg}`).join("; ");
        throw new ApiError(msg, res.status);
      }
      return data;
    } catch (e) {
      clearTimeout(timer);
      if (e instanceof ApiError) throw e; // server answered: don't retry
      lastErr = new ApiError(e.name === "AbortError" ? "The server took too long to respond." : "Can't reach the server.", 0);
      setOnline(false);
      if (attempt < retries) await sleep(600 * 2 ** attempt);
    }
  }
  throw lastErr;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function busy(btn, fn) {
  if (!btn || btn.getAttribute("aria-busy") === "true") return;
  btn.setAttribute("aria-busy", "true");
  try { return await fn(); }
  catch (e) { toast(e.message || String(e), "bad", 6000); }
  finally { btn.removeAttribute("aria-busy"); }
}

// ---------- job watcher: polls a background graph run, survives refreshes and outages ----------
const watchers = {};
class Watcher {
  constructor(id, kind) {
    Object.assign(this, { id, kind, since: 0, events: [], snap: null, listeners: new Set(), failures: 0, expired: null, t: 0 });
    this.tick();
  }
  async tick() {
    clearTimeout(this.t);
    try {
      const s = await api(`/api/jobs/${this.id}?since=${this.since}`, { retries: 0, timeout: 10000 });
      this.failures = 0;
      if (s.events.length) { this.events.push(...s.events); this.since = s.events[s.events.length - 1].seq; }
      this.snap = s;
      this.emit();
      if (s.status === "running") this.t = setTimeout(() => this.tick(), 700);
    } catch (e) {
      if (e.status === 404) { this.expired = e.message; this.emit(); return; }
      this.failures++;
      this.t = setTimeout(() => this.tick(), Math.min(6000, 700 * 2 ** this.failures));
    }
  }
  async resume(value) {
    await api(`/api/jobs/${this.id}/resume`, { method: "POST", body: { value } });
    this.snap = { ...this.snap, status: "running", interrupt: null };
    this.emit();
    this.t = setTimeout(() => this.tick(), 250);
  }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit() { for (const fn of [...this.listeners]) { try { fn(this); } catch (e) { console.error(e); } } }
  stop() { clearTimeout(this.t); this.listeners.clear(); }
}
function watcher(kind) {
  const id = store.get(`job.${kind}`);
  if (!id) return null;
  if (!watchers[kind] || watchers[kind].id !== id) { watchers[kind]?.stop(); watchers[kind] = new Watcher(id, kind); }
  return watchers[kind];
}
function startWatch(kind, snap) {
  store.set(`job.${kind}`, snap.id);
  return watcher(kind);
}
function forget(kind) { watchers[kind]?.stop(); delete watchers[kind]; store.del(`job.${kind}`); }

// ---------- router ----------
const ROUTES = [
  { id: "overview", label: "Overview", icon: "home", render: viewOverview },
  { id: "autopilot", label: "Autopilot", icon: "play", render: viewAutopilot },
  { id: "scout", label: "Job Scout", icon: "radar", render: viewScout },
  { id: "tailor", label: "Tailor", icon: "wand", render: viewTailor },
  { id: "applications", label: "Applications", icon: "brief", render: viewApplications },
  { id: "editor", label: "Resume editor", icon: "pen", render: viewEditor },
  { id: "outreach", label: "Outreach", icon: "send", render: viewOutreach },
  { id: "profile", label: "Profile audit", icon: "user", render: viewProfile },
  { id: "interview", label: "Interview", icon: "chat", render: viewInterview },
  { id: "knowledge", label: "Knowledge", icon: "book", render: viewKnowledge },
  { id: "linkedin", label: "LinkedIn", icon: "globe", render: viewLinkedIn },
];
let cleanups = [];
let renderToken = 0;
function onCleanup(fn) { cleanups.push(fn); }

function buildNav() {
  for (const target of [$("#nav"), $("#tabbar")]) {
    target.replaceChildren(...ROUTES.map((r) =>
      h("a", { href: `#/${r.id}`, "data-route": r.id, "aria-label": r.label, title: r.label }, icon(r.icon), h("span", {}, r.label))));
  }
}
function currentRoute() {
  const id = (location.hash.match(/^#\/(\w+)/) || [])[1];
  return ROUTES.find((r) => r.id === id) || ROUTES[0];
}
async function navigate() {
  const route = currentRoute();
  document.querySelectorAll("[data-route]").forEach((a) => {
    if (a.dataset.route === route.id) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  cleanups.forEach((fn) => { try { fn(); } catch {} });
  cleanups = [];
  const token = ++renderToken;
  const view = $("#view");
  view.classList.remove("enter");
  view.replaceChildren(skeletonPage());
  document.title = `${route.label} - Job Agent`;
  try {
    const node = await route.render(() => token === renderToken);
    if (token !== renderToken) return;
    view.replaceChildren(node);
    void view.offsetWidth; // restart entrance animation
    view.classList.add("enter");
  } catch (e) {
    if (token !== renderToken) return;
    view.replaceChildren(errorState(e, navigate));
  }
}
const rerender = () => navigate();

function skeletonPage() {
  return h("div", { class: "stack" },
    h("div", { class: "skeleton", style: { maxWidth: "380px" } }, h("span"), h("span")),
    h("div", { class: "grid cols-4" }, [0, 1, 2, 3].map(() => h("div", { class: "skeleton block" }, h("span")))),
    h("div", { class: "skeleton block" }, h("span", { style: { height: "220px" } })));
}
function errorState(e, retry) {
  return h("div", { class: "card empty" },
    h("div", { class: "art", style: { background: "var(--bad-soft)", color: "var(--bad)" } }, icon("alert")),
    h("h2", {}, "Something went wrong"),
    h("p", {}, e.message || String(e)),
    h("button", { class: "btn primary", onclick: retry }, icon("refresh"), h("span", { class: "btn-label" }, "Try again")));
}
function pageHead(eyebrow, title, sub, ...actions) {
  return h("header", { class: "page-head" },
    h("div", {}, h("div", { class: "eyebrow" }, eyebrow), h("h1", {}, title), sub ? h("p", {}, sub) : null),
    actions.length ? h("div", { class: "row" }, actions) : null);
}

// ---------- shared widgets ----------
function countUp(el, to, { from = 0, dur = 900, suffix = "", decimals = 0 } = {}) {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce) { el.textContent = to.toFixed(decimals) + suffix; return; }
  const t0 = performance.now();
  const step = (t) => {
    const p = Math.min(1, (t - t0) / dur);
    const e = 1 - Math.pow(1 - p, 3);
    el.textContent = (from + (to - from) * e).toFixed(decimals) + suffix;
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
function stat(label, value, sub, ic, tone = "") {
  const v = h("div", { class: "v" }, "0");
  requestAnimationFrame(() => countUp(v, value));
  return h("div", { class: "card stat lift" }, h("div", { class: `ico ${tone}` }, icon(ic)), h("div", { class: "k" }, label), v,
    sub ? h("div", { class: "s" }, sub) : null);
}
function svgDefs() {
  // must be parsed as real SVG markup (document.createElement("svg") would make an HTML element)
  return h("div", { style: { position: "absolute", width: 0, height: 0, overflow: "hidden" }, "aria-hidden": "true",
    svg: `<svg width="0" height="0"><defs><linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--info)"/><stop offset="1" style="stop-color:var(--brand)"/></linearGradient>
          <linearGradient id="gaugeGrad" x1="0" y1="0" x2="1" y2="0"><stop offset="0" style="stop-color:var(--info)"/><stop offset="1" style="stop-color:var(--brand)"/></linearGradient></defs></svg>` });
}
function ring(pct, label, sub) {
  const r = 50, c = 2 * Math.PI * r;
  const el = h("div", { class: "ring" },
    h("div", { svg: `<svg viewBox="0 0 120 120"><circle class="t" cx="60" cy="60" r="${r}"/><circle class="f" cx="60" cy="60" r="${r}" stroke-dasharray="${c}" stroke-dashoffset="${c}"/></svg>`, style: { width: "100%", height: "100%" } }),
    h("div", { class: "lbl" }, h("div", {}, h("b", {}, label), h("span", { class: "tiny muted" }, sub))));
  requestAnimationFrame(() => requestAnimationFrame(() => { const f = el.querySelector(".f"); if (f) f.style.strokeDashoffset = c * (1 - pct); }));
  return el;
}
function empty(ic, title, text, action) {
  return h("div", { class: "empty" }, h("div", { class: "art" }, icon(ic)), h("h3", {}, title), text ? h("p", { class: "small" }, text) : null, action);
}
function autosize(ta) {
  const fit = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight + 2, 560) + "px"; };
  ta.addEventListener("input", fit);
  requestAnimationFrame(fit);
}

// ============ OVERVIEW ============
async function viewOverview(alive) {
  const d = await api("/api/overview");
  if (!alive()) return h("div");
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const first = (d.name || "").split(" ")[0];
  const q = d.questions, qTotal = q.open + q.skipped + q.answered;
  const hasRisk = d.risky.length > 0;

  return h("div", { class: "stack", style: { gap: "20px" } },
    svgDefs(),
    h("section", { class: "card pad-lg hero" },
      h("div", { class: "row between", style: { alignItems: "flex-start", gap: "24px" } },
        h("div", { class: "stack tight grow" },
          h("div", { class: "eyebrow" }, greet),
          h("h1", {}, (() => {
            const words = `${first}, let's land your next role.`.split(" ");
            return words.map((w, i) => [h("span", { class: "word", style: { animationDelay: `${i * 70}ms` } }, i >= words.length - 2 ? h("em", {}, w) : w),
              i < words.length - 1 ? " " : null]);
          })()),
          h("p", { class: "muted", style: { maxWidth: "60ch" } },
            "Your knowledge base is the single source of truth. Every resume edit cites a real achievement, and anything without evidence is flagged, never invented."),
          h("div", { class: "row", style: { marginTop: "8px" } },
            h("a", { class: "btn primary", href: "#/tailor" }, icon("wand"), h("span", { class: "btn-label" }, "Tailor for a new job")),
            h("a", { class: "btn", href: "#/interview" }, icon("plus"), h("span", { class: "btn-label" }, "Add a fact")))),
        ring(qTotal ? q.answered / qTotal : 0, `${q.answered}/${qTotal}`, "questions answered"))),
    h("section", { class: "grid cols-4" },
      stat("Achievements", d.counts.achievements, `${d.counts.experiences} jobs · ${d.counts.projects} projects`, "book"),
      stat("Skills with evidence", d.counts.backed, `of ${d.counts.skills} skills`, "shield", "ok"),
      stat("Hidden achievements", d.counts.hidden, "not on your resume yet", "eye", "warn"),
      stat("Tailored resumes", d.counts.applications, "in applications/", "brief")),
    h("section", { class: "grid cols-2 keep-1" },
      h("div", { class: "card" },
        h("div", { class: "card-head" },
          h("div", {}, h("h2", {}, "Resume honesty check"),
            h("p", {}, hasRisk ? "These skills are on your base resume but nothing in your knowledge base backs them up." : "Every skill on your resume is backed by evidence."))),
        hasRisk
          ? h("div", { class: "stack" },
              h("div", { class: "chips" }, d.risky.map((s, i) =>
                h("span", { class: `chip ${s.status === "not_used" ? "bad strike" : "outline-bad"}`, style: { "--i": i } }, s.name))),
              h("div", { class: "row" },
                h("a", { class: "btn sm", href: "#/interview" }, "Back them up in the interview"),
                h("a", { class: "btn sm ghost", href: "#/knowledge?tab=skills" }, "See all skills")))
          : empty("shield", "All clear", "")),
      h("div", { class: "card" },
        h("div", { class: "card-head" }, h("div", {}, h("h2", {}, "Recent applications"), h("p", {}, "Resumes tailored and saved on your PC.")),
          h("a", { class: "btn sm ghost", href: "#/applications" }, "View all", icon("arrow"))),
        d.recent.length
          ? h("div", { class: "list" }, d.recent.map((r) => h("div", { class: "item" },
              h("div", { class: "grow" }, h("div", { style: { fontWeight: 620 } }, r.company), h("div", { class: "small muted" }, r.role)),
              h("span", { class: "metric" }, `${r.match_before}% → ${r.match_after}%`))))
          : empty("brief", "No resumes yet", "Paste a job description in Tailor to create your first one.",
              h("a", { class: "btn sm primary", href: "#/tailor" }, "Start tailoring")))),
    d.issues.length ? h("details", { class: "card" },
      h("summary", { style: { cursor: "pointer", fontWeight: 600 } }, `Knowledge base checks (${d.issues.length})`),
      h("ul", { class: "small muted", style: { marginTop: "10px" } }, d.issues.map((i) => h("li", {}, i)))) : null);
}

// ============ INTERVIEW ============
async function viewInterview(alive) {
  let questions = await api("/api/questions");
  if (!alive()) return h("div");
  let filter = store.get("interview.filter", "open");
  let selected = store.get("interview.selected", null);
  const root = h("div", {});
  const listCard = h("div", { class: "card stack" });
  const panel = h("div", { class: "card pad-lg", style: { minHeight: "420px" } });

  const counts = () => ({ open: 0, skipped: 0, answered: 0, ...questions.reduce((a, q) => (a[q.status] = (a[q.status] || 0) + 1, a), {}) });
  function pickDefault() {
    if (!questions.some((q) => q.status === filter)) {  // nothing in the remembered filter: show what's left to do
      filter = ["open", "skipped", "answered"].find((f) => questions.some((q) => q.status === f)) || "open";
    }
    const pool = questions.filter((q) => q.status === filter);
    if (!selected || (selected !== "__free" && !questions.find((q) => q.id === selected))) selected = pool[0]?.id || "__free";
  }
  function renderList() {
    const c = counts();
    const seg = h("div", { class: "seg", role: "group", "aria-label": "Filter questions" },
      ["open", "skipped", "answered"].map((f) => h("button", {
        type: "button", "aria-pressed": String(filter === f),
        onclick: () => { filter = f; store.set("interview.filter", f); renderList(); },
      }, f[0].toUpperCase() + f.slice(1), h("span", { class: "n" }, c[f] || 0))));
    const items = questions.filter((q) => q.status === filter);
    const free = h("button", { class: "qcard free", "aria-current": String(selected === "__free"), onclick: () => select("__free") },
      h("span", { class: "st" }, icon("plus")), h("span", { class: "qt" }, h("b", {}, "Add any fact"), h("br"), "A hidden contract, a project, a tool you used..."));
    listCard.replaceChildren(
      h("div", { class: "row between" }, h("h2", {}, "Questions"), h("span", { class: "tiny muted" }, `${c.answered} of ${questions.length} answered`)),
      h("div", { class: "bar ok" }, h("span", { style: { width: `${(100 * c.answered) / Math.max(1, questions.length)}%` } })),
      seg,
      h("div", { class: "qlist" }, free,
        items.length ? items.map((q, i) => h("button", {
          class: `qcard ${q.status}`, style: { "--i": i }, "aria-current": String(selected === q.id), onclick: () => select(q.id),
        }, h("span", { class: "st" }, q.status === "answered" ? icon("check") : null), h("span", { class: "qt" }, q.question)))
        : h("p", { class: "small muted", style: { padding: "14px 4px" } }, filter === "open" ? "No open questions. Nice work." : `No ${filter} questions.`)));
  }
  function activeJob() {
    const w = watcher("intake");
    return w && !w.expired && (!w.snap || ["running", "waiting"].includes(w.snap.status)) ? w : null;
  }
  function select(id) {
    if (id !== selected && activeJob()) { toast("Save or discard the current answer first.", "warn"); return; }
    selected = id; store.set("interview.selected", id);
    renderList(); renderPanel();
    if (matchMedia("(max-width: 1000px)").matches) panel.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  async function refreshQuestions() {
    try { questions = await api("/api/questions"); renderList(); } catch {}
  }

  // ----- the right-hand panel follows the intake job's state -----
  let unsub = null;
  function renderPanel() {
    unsub?.(); unsub = null;
    const w = watcher("intake");
    if (!w) return drawCompose();
    unsub = w.on(() => drawJob(w));
    drawJob(w);
  }
  onCleanup(() => unsub?.());

  function currentQuestion() {
    return selected === "__free" ? null : questions.find((q) => q.id === selected);
  }
  function drawCompose(prefill) {
    const q = currentQuestion();
    const key = `draft.${selected}`;
    const ta = h("textarea", {
      class: "textarea", id: "answer", placeholder: q ? "Answer in your own words. Dates, tools, numbers you can stand behind..." : "e.g. In 2023 I did a one-month contract at XYZ as a data analyst, built 3 Power BI dashboards with SQL...",
      value: prefill ?? store.get(key, ""), "aria-label": "Your answer",
      oninput: () => { store.set(key, ta.value); hint.textContent = `${ta.value.trim().length} characters · saved as draft`; ta.classList.remove("invalid"); },
      onkeydown: (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit.click(); },
    });
    autosize(ta);
    const hint = h("span", { class: "hint" }, store.get(key, "") ? "Draft restored" : "Your draft is saved automatically.");
    const submit = h("button", { class: "btn primary lg", type: "button", onclick: () => busy(submit, async () => {
      const answer = ta.value.trim();
      if (answer.length < 3) { ta.classList.add("invalid"); ta.focus(); throw new Error("Write an answer first."); }
      const snap = await api("/api/intake/start", { method: "POST", body: { answer, question_id: q?.id || null } });
      store.set("interview.selected", selected); // a refresh comes back to this question
      startWatch("intake", snap);
      renderPanel();
    }) }, icon("spark"), h("span", { class: "btn-label" }, "Structure with Gemini"));
    const skip = q && q.status !== "skipped" ? h("button", { class: "btn ghost", type: "button", onclick: () => busy(skip, async () => {
      await api(`/api/questions/${q.id}/status`, { method: "POST", body: { status: "skipped" } });
      toast("Skipped. You can come back to it any time.", "info");
      await refreshQuestions(); const next = questions.find((x) => x.status === "open"); select(next ? next.id : "__free");
    }) }, h("span", { class: "btn-label" }, "Skip for now")) : null;

    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px", animation: "rise .35s var(--ease)" } },
      h("div", { class: "row between" },
        h("span", { class: `badge ${q ? (q.status === "answered" ? "ok" : q.status === "skipped" ? "warn" : "brand") : "brand"}` },
          q ? (q.status === "answered" ? "Answered · add more" : q.status) : "Free fact"),
        h("span", { class: "tiny muted" }, h("span", { class: "kbd" }, "Ctrl"), " + ", h("span", { class: "kbd" }, "Enter"), " to submit")),
      h("div", { class: "question-big" }, q ? q.question : "Tell me anything about your work that should be in your knowledge base."),
      h("div", { class: "answer-box" }, ta),
      h("div", { class: "row between" }, hint, h("div", { class: "row" }, skip, submit))));
    requestAnimationFrame(() => ta.focus({ preventScroll: true }));
  }

  function drawJob(w) {
    if (w.expired) { toast(w.expired, "warn"); forget("intake"); return drawCompose(); }
    const s = w.snap;
    if (!s || s.status === "running") {
      const last = [...w.events].reverse().find((e) => e.type === "progress");
      return panel.replaceChildren(h("div", { class: "thinking" },
        h("div", { class: "orb" }), h("h3", {}, last?.message || "Starting..."),
        h("p", { class: "small muted" }, "Gemini only records what you said. You approve everything before it's saved."),
        h("div", { class: "skeleton" }, h("span"), h("span"), h("span"))));
    }
    if (s.status === "error") {
      return panel.replaceChildren(h("div", { class: "stack" },
        h("div", { class: "callout bad" }, h("h3", {}, icon("alert"), "Couldn't process that answer"), h("p", {}, s.error)),
        h("div", { class: "row" }, h("button", { class: "btn primary", onclick: () => { forget("intake"); drawCompose(); } }, "Back to my answer"))));
    }
    if (s.status === "waiting") return drawReview(w, s.interrupt);
    if (s.status === "done") {
      const outcome = s.result?.outcome;
      if (outcome === "saved") {
        store.del(`draft.${selected}`);
        forget("intake"); // shown once; the next visit starts fresh
        refreshQuestions();
        const log = s.result.saved_log || [];
        const next = () => { const n = questions.find((x) => x.status === "open") || questions.find((x) => x.status === "skipped");
          select(n ? n.id : "__free"); };
        return panel.replaceChildren(h("div", { class: "success" },
          h("div", { svg: '<svg class="check-anim" viewBox="0 0 82 82"><circle class="bg" cx="41" cy="41" r="38"/><circle cx="41" cy="41" r="38" transform="rotate(-90 41 41)"/><path d="M25 42l11 11 21-23"/></svg>' }),
          h("h2", {}, "Saved to your knowledge base"),
          h("div", { class: "chips", style: { justifyContent: "center" } }, log.map((l, i) => h("span", { class: "chip ok", style: { "--i": i } }, l.replace(/^[+~!] /, "")))),
          h("div", { class: "row", style: { justifyContent: "center" } },
            h("button", { class: "btn primary", onclick: next }, h("span", { class: "btn-label" }, "Next question"), icon("arrow")),
            h("button", { class: "btn", onclick: () => { forget("intake"); drawCompose(""); } }, "Add more to this one"))));
      }
      forget("intake");
      toast("Discarded. Your answer is still here.", "info");
      return drawCompose();
    }
  }

  function drawReview(w, intr) {
    const patch = intr.patch || {};
    const fix = h("input", { class: "input", placeholder: "Something wrong? e.g. 'the contract was 2 months, not 1'",
      onkeydown: (e) => { if (e.key === "Enter") correct.click(); } });
    const save = h("button", { class: "btn ok lg", onclick: () => busy(save, () => w.resume("y")) }, icon("check"), h("span", { class: "btn-label" }, "Save to knowledge base"));
    const discard = h("button", { class: "btn ghost", onclick: () => busy(discard, () => w.resume("n")) }, h("span", { class: "btn-label" }, "Discard"));
    const correct = h("button", { class: "btn", onclick: () => busy(correct, async () => {
      if (!fix.value.trim()) { fix.classList.add("invalid"); fix.focus(); throw new Error("Type what should change."); }
      await w.resume(fix.value.trim());
    }) }, h("span", { class: "btn-label" }, "Fix it"));
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "16px" } },
      h("div", {}, h("div", { class: "eyebrow" }, "Review"), h("h2", {}, "Here's what Gemini understood"),
        h("p", { class: "small muted", style: { marginTop: "4px" } }, "Nothing is saved until you approve.")),
      h("details", { class: "callout" }, h("summary", { class: "small", style: { cursor: "pointer" } }, "Your answer"),
        h("p", { class: "small", style: { whiteSpace: "pre-wrap", marginTop: "8px" } }, intr.answer || "")),
      renderPatch(patch),
      h("div", { class: "row" }, h("div", { class: "grow" }, fix), correct),
      h("div", { class: "row", style: { justifyContent: "flex-end" } }, discard, save)));
  }

  pickDefault();
  renderList();
  renderPanel();
  root.append(
    pageHead("Knowledge intake", "Interview", "Answer in your own words. Gemini turns it into structured facts, you approve them, and they become evidence your resumes can cite."),
    h("div", { class: "split" }, listCard, panel));
  return root;
}

function renderPatch(p) {
  const blocks = [];
  let i = 0;
  const ach = (a) => h("li", {}, a.text,
    h("div", { class: "chips", style: { marginTop: "6px" } },
      a.metrics ? h("span", { class: "metric" }, a.metrics) : null,
      (a.skills || []).map((s, j) => h("span", { class: "chip brand", style: { "--i": j } }, s)),
      a.ok_for_resume === false ? h("span", { class: "badge bad" }, "private") : null));
  for (const e of p.new_experiences || []) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("job"), "New job"),
      h("div", {}, h("b", {}, `${e.title} · ${e.company}`), h("div", { class: "small muted" },
        `${e.employment_type || ""} · ${e.start} → ${e.end}${e.location ? " · " + e.location : ""}`)),
      e.summary ? h("p", { class: "small" }, e.summary) : null,
      (e.achievements || []).length ? h("ul", {}, e.achievements.map(ach)) : null));
  }
  for (const pr of p.new_projects || []) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("bulb"), "New project"),
      h("b", {}, pr.name), pr.tagline ? h("p", { class: "small muted" }, pr.tagline) : null,
      (pr.skills || []).length ? h("div", { class: "chips" }, pr.skills.map((s) => h("span", { class: "chip brand" }, s))) : null,
      (pr.achievements || []).length ? h("ul", {}, pr.achievements.map(ach)) : null));
  }
  if ((p.new_achievements || []).length) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("plus"), "New achievements"),
      h("ul", {}, p.new_achievements.map((x) => h("li", {}, h("span", { class: "idtag" }, `→ ${x.parent_id}  `), x.achievement.text,
        h("div", { class: "chips", style: { marginTop: "6px" } }, x.achievement.metrics ? h("span", { class: "metric" }, x.achievement.metrics) : null,
          (x.achievement.skills || []).map((s) => h("span", { class: "chip brand" }, s))))))));
  }
  if ((p.skill_updates || []).length) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("shield"), "Skills"),
      h("ul", {}, p.skill_updates.map((s) => h("li", {}, h("span", { class: `chip ${/not used/i.test(s.note || "") ? "bad strike" : "ok"}` }, s.name),
        s.note ? h("span", { class: "small muted" }, "  " + s.note) : null)))));
  }
  if ((p.new_certifications || []).length) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("check"), "Certifications"),
      h("ul", {}, p.new_certifications.map((c) => h("li", {}, `${c.name}${c.issuer ? " · " + c.issuer : ""}${c.date ? " · " + c.date : ""}`)))));
  }
  if ((p.preference_updates || []).length) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("spark"), "Job preferences"),
      h("dl", { class: "kv small" }, p.preference_updates.flatMap((u) => [h("dt", {}, u.field.replace(/_/g, " ")), h("dd", {}, u.value)]))));
  }
  if ((p.notes || []).length) {
    blocks.push(h("div", { class: "fact", style: { "--i": i++ } }, h("div", { class: "fk" }, icon("info"), "Notes"),
      p.notes.map((n) => h("blockquote", { class: "small" }, n))));
  }
  return h("div", { class: "stack tight" }, blocks.length ? blocks : h("p", { class: "muted" }, "No facts found in that answer."));
}

// ============ KNOWLEDGE ============
async function viewKnowledge(alive) {
  const kb = await api("/api/kb");
  if (!alive()) return h("div");
  const params = new URLSearchParams(location.hash.split("?")[1] || "");
  let tab = params.get("tab") || store.get("kb.tab", "experience");
  const body = h("div", {});
  const tabs = [["experience", "Experience", kb.experience.length], ["projects", "Projects", kb.projects.length],
    ["skills", "Skills", kb.skills.length], ["profile", "Profile", null], ["notes", "Notes", kb.notes.length]];
  const seg = h("div", { class: "seg", role: "tablist" });
  const drawTabs = () => seg.replaceChildren(...tabs.map(([id, label, n]) => h("button", {
    type: "button", role: "tab", "aria-pressed": String(tab === id), "aria-selected": String(tab === id),
    onclick: () => { tab = id; store.set("kb.tab", id); drawTabs(); draw(); },
  }, label, n != null ? h("span", { class: "n" }, n) : null)));

  async function toggle(id, value, el) {
    try { await api("/api/kb/toggle", { method: "POST", body: { id, ok_for_resume: value } });
      toast(value ? "Will be used in resumes." : "Excluded from all resumes.", value ? "ok" : "warn", 2500);
      el?.closest(".ach")?.classList.toggle("excluded", !value);
    } catch (e) { toast(e.message, "bad"); const cb = el; if (cb) cb.checked = !value; }
  }
  const sw = (id, val, label = "Use in resumes") => {
    const cb = h("input", { type: "checkbox", checked: val, onchange: (e) => toggle(id, e.target.checked, e.target) });
    return h("label", { class: "switch", title: label }, cb, h("span", { class: "track" }), h("span", { class: "sr-only" }, label));
  };
  const achList = (items) => h("div", {}, items.map((a) => h("div", { class: `ach ${a.ok_for_resume ? "" : "excluded"}` },
    h("div", { class: "grow" }, h("div", { class: "txt" }, a.text),
      h("div", { class: "meta" },
        a.metrics ? h("span", { class: "metric" }, a.metrics) : null,
        (a.skills || []).map((s, i) => h("span", { class: "chip", style: { "--i": i } }, s)),
        !a.on_resume ? h("span", { class: "badge warn" }, "Not on resume") : null,
        h("span", { class: "idtag" }, a.id))),
    sw(a.id, a.ok_for_resume))));

  function draw() {
    if (tab === "experience" || tab === "projects") {
      const items = tab === "experience" ? kb.experience : kb.projects;
      body.replaceChildren(items.length ? h("div", { class: "timeline" }, items.map((x, i) => h("article", {
        class: `card tl-item ${x.on_resume ? "" : "hidden-job"}`, style: { "--i": i } },
        h("div", { class: "card-head" },
          h("div", {},
            h("h2", {}, tab === "experience" ? x.title : x.name),
            h("p", {}, tab === "experience" ? `${x.company} · ${x.start} → ${x.end}${x.location ? " · " + x.location : ""}` : (x.tagline || x.status || ""))),
          h("div", { class: "row" },
            tab === "experience" ? h("span", { class: "badge" }, (x.employment_type || "").replace("_", " ")) : (x.status ? h("span", { class: "badge" }, x.status) : null),
            !x.on_resume ? h("span", { class: "badge warn" }, "Hidden from resume") : null,
            sw(x.id, x.ok_for_resume))),
        x.summary ? h("p", { class: "small muted", style: { marginBottom: "6px" } }, x.summary) : null,
        tab === "projects" && x.skills?.length ? h("div", { class: "chips", style: { marginBottom: "6px" } }, x.skills.map((s) => h("span", { class: "chip brand" }, s))) : null,
        achList(x.achievements || []))))
        : empty("book", `No ${tab} yet`, "Add them in the interview.", h("a", { class: "btn sm primary", href: "#/interview" }, "Open interview")));
    } else if (tab === "skills") {
      drawSkills();
    } else if (tab === "profile") {
      const p = kb.profile, pr = p.preferences || {};
      const val = (v) => Array.isArray(v) ? (v.length ? h("div", { class: "chips" }, v.map((x) => h("span", { class: "chip" }, x))) : h("span", { class: "muted" }, "—")) : (v || h("span", { class: "muted" }, "—"));
      body.replaceChildren(h("div", { class: "grid cols-2 keep-1" },
        h("div", { class: "card" }, h("h2", { style: { marginBottom: "14px" } }, "Profile"),
          h("dl", { class: "kv" }, [["Name", p.name], ["Headline", p.headline], ["Email", p.email], ["Phone", p.phone], ["Location", p.location]]
            .flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, val(v))]),
            Object.entries(p.links || {}).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, h("a", { href: v, target: "_blank", rel: "noopener" }, v))]))),
        h("div", { class: "card" }, h("h2", { style: { marginBottom: "14px" } }, "Job preferences"),
          h("dl", { class: "kv" }, Object.entries(pr).flatMap(([k, v]) => [h("dt", {}, k.replace(/_/g, " ")), h("dd", {}, val(v))]))),
        kb.education.length ? h("div", { class: "card" }, h("h2", { style: { marginBottom: "10px" } }, "Education"),
          h("div", { class: "list" }, kb.education.map((e) => h("div", { class: "item" }, h("div", { class: "grow" }, h("b", {}, e.degree),
            h("div", { class: "small muted" }, `${e.institution}${e.location ? ", " + e.location : ""} · ${e.start || ""}–${e.end || ""}${e.grade ? " · " + e.grade : ""}`)))))) : null,
        kb.certifications.length ? h("div", { class: "card" }, h("h2", { style: { marginBottom: "10px" } }, "Certifications"),
          h("div", { class: "list" }, kb.certifications.map((c) => h("div", { class: "item" }, h("div", {}, h("b", {}, c.name),
            h("div", { class: "small muted" }, [c.issuer, c.date].filter(Boolean).join(" · "))))))) : null));
    } else {
      body.replaceChildren(kb.notes.length ? h("div", { class: "card" }, h("div", { class: "list" }, kb.notes.map((n) => {
        const del = h("button", { class: "icon-btn", "aria-label": "Delete note", title: "Delete note", onclick: () => busy(del, async () => {
          if (!confirm("Delete this note?")) return;
          await api(`/api/kb/notes/${n.index}`, { method: "DELETE" });
          toast("Note deleted.", "ok"); rerender();
        }) }, icon("trash"));
        return h("div", { class: "item" }, h("div", { class: "grow" }, h("div", {}, n.text), h("div", { class: "tiny muted" }, n.date)), del);
      }))) : empty("info", "No notes", "Facts that don't fit anywhere else land here."));
    }
  }

  const STATUS = {
    backed: ["ok", "Backed by work", "var(--ok)"], note: ["warn", "Note only", "var(--warn)"],
    unbacked: ["outline-bad", "No evidence", "var(--bad)"], not_used: ["bad strike", "Not used", "var(--idle)"],
  };
  const shown = new Set(store.get("kb.skillFilter", Object.keys(STATUS)));
  let query = "";
  function drawSkills() {
    const counts = kb.skills.reduce((a, s) => (a[s.status] = (a[s.status] || 0) + 1, a), {});
    const legend = h("div", { class: "legend" }, Object.entries(STATUS).map(([k, [, label, color]]) => h("button", {
      type: "button", "aria-pressed": String(shown.has(k)),
      onclick: () => { shown.has(k) ? shown.delete(k) : shown.add(k); store.set("kb.skillFilter", [...shown]); drawSkills(); },
    }, h("span", { class: "d", style: { background: color } }), `${label} · ${counts[k] || 0}`)));
    const search = h("input", { class: "input", placeholder: "Search skills", value: query, "aria-label": "Search skills",
      oninput: (e) => { query = e.target.value; drawGroups(); } });
    const groupsEl = h("div", {});
    function drawGroups() {
      const q = query.trim().toLowerCase();
      const list = kb.skills.filter((s) => shown.has(s.status) && (!q || s.name.toLowerCase().includes(q) || s.aliases.some((a) => a.toLowerCase().includes(q))));
      const byCat = {};
      list.forEach((s) => (byCat[s.category] ||= []).push(s));
      groupsEl.replaceChildren(...(Object.keys(byCat).length ? Object.entries(byCat).map(([cat, skills]) => h("div", { class: "skill-group" },
        h("h4", {}, cat), h("div", { class: "chips" }, skills.map((s, i) => h("button", {
          type: "button", class: `chip ${STATUS[s.status][0]}`, style: { "--i": i }, onclick: () => skillDrawer(s),
          title: STATUS[s.status][1],
        }, s.name, s.on_resume ? h("span", { class: "d", title: "On your resume" }) : null))))) : [h("p", { class: "muted" }, "No skills match.")]));
    }
    drawGroups();
    body.replaceChildren(h("div", { class: "card stack" },
      h("div", { class: "row between" }, legend, h("div", { class: "search", style: { minWidth: "220px" } }, icon("search"), search)),
      h("p", { class: "tiny muted" }, "Dot = on your base resume. Click a skill to see its evidence."),
      groupsEl));
  }
  function skillDrawer(s) {
    const close = () => { scrim.remove(); dr.remove(); document.removeEventListener("keydown", esc); };
    const esc = (e) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", esc);
    const scrim = h("div", { class: "scrim", onclick: close });
    const dr = h("aside", { class: "drawer", role: "dialog", "aria-label": `Skill ${s.name}` },
      h("div", { class: "row between", style: { marginBottom: "16px" } }, h("h2", {}, s.name),
        h("button", { class: "icon-btn", "aria-label": "Close", onclick: close }, icon("x"))),
      h("div", { class: "row", style: { marginBottom: "14px" } }, h("span", { class: `chip ${STATUS[s.status][0]}` }, STATUS[s.status][1]),
        h("span", { class: "badge" }, s.category), s.on_resume ? h("span", { class: "badge brand" }, "on resume") : null),
      s.aliases.length ? h("p", { class: "small muted", style: { marginBottom: "12px" } }, "Also matches: " + s.aliases.join(", ")) : null,
      s.note ? h("div", { class: `callout ${s.status === "not_used" ? "bad" : "warn"}`, style: { marginBottom: "14px" } }, h("h3", {}, icon("info"), "Note"), h("p", { class: "small" }, s.note)) : null,
      h("h3", { style: { margin: "6px 0 10px" } }, `Evidence (${s.evidence.length})`),
      s.evidence.length ? h("div", { class: "stack tight" }, s.evidence.map((e, i) => h("div", { class: "fact", style: { "--i": i } },
        h("div", { class: "fk" }, e.source), h("div", { class: "small" }, e.text), h("span", { class: "idtag" }, e.id))))
        : h("div", { class: "callout" }, h("p", { class: "small" }, "No achievement uses this skill. Resumes can't claim it in a bullet."),
            h("a", { class: "btn sm", href: "#/interview", style: { marginTop: "10px" }, onclick: close }, "Add evidence in the interview")));
    document.body.append(scrim, dr);
    dr.querySelector("button")?.focus();
  }

  drawTabs();
  draw();
  return h("div", {},
    pageHead("Single source of truth", "Knowledge base", "Everything the agent knows about your career. Switch anything off and it will never appear on a resume."),
    h("div", { style: { marginBottom: "18px" } }, seg), body);
}

// ============ TAILOR ============
const STEPS = ["Read job description", "Plan edits", "Fact-check", "Render & count pages", "Your review"];
const STAGE_STEP = { parse: 0, parse_done: 1, plan: 1, plan_done: 2, check: 2, check_reject: 2, render: 3, check_done: 4,
  retry: 1, review: 4, feedback: 1, save: 4, saved: 5 };

// ---- shared by Tailor and Autopilot ----
function gauge(before, after) {
  const L = Math.PI * 80;
  const el = h("div", { class: "gauge" },
    h("div", { svg: `<svg viewBox="0 0 200 112"><path class="trk" d="M20 100 A80 80 0 0 1 180 100"/>
      <path class="bef" d="M20 100 A80 80 0 0 1 180 100" stroke-dasharray="${L}" stroke-dashoffset="${L}"/>
      <path class="aft" d="M20 100 A80 80 0 0 1 180 100" stroke-dasharray="${L}" stroke-dashoffset="${L}"/></svg>` }),
    h("div", { class: "num" }, h("b", {}, "0"), h("span", { class: "muted" }, "%")));
  requestAnimationFrame(() => requestAnimationFrame(() => {
    el.querySelector(".bef").style.strokeDashoffset = L * (1 - before / 100);
    el.querySelector(".aft").style.strokeDashoffset = L * (1 - after / 100);
    const b = el.querySelector("b");
    countUp(b, before, { dur: 700, decimals: 1 });
    setTimeout(() => countUp(b, after, { from: before, dur: 1300, decimals: 1 }), 750);
  }));
  return el;
}

function diffCard(e, i) {
  const OP = { replace_text: ["Rewrite", "brand"], insert_bullet_after: ["New bullet", "ok"], delete: ["Removed", "bad"], add_experience: ["New job", "warn"] };
  const [label, tone] = OP[e.op] || [e.op, ""];
  const foot = h("div", { class: "diff-foot" });
  const allCites = e.op === "add_experience" ? e.bullets.flatMap((b) => b.cited) : e.cited;
  const uniq = [...new Map(allCites.map((c) => [c.id, c])).values()];
  if (uniq.length) {
    foot.append(h("span", { class: "tiny muted" }, "Backed by"));
    let box = null;
    uniq.forEach((c) => {
      const pill = h("button", { class: "cite", type: "button", "aria-expanded": "false", onclick: () => {
        const open = pill.getAttribute("aria-expanded") === "true";
        foot.querySelectorAll(".cite").forEach((p) => p.setAttribute("aria-expanded", "false"));
        box?.remove(); box = null;
        if (!open) { pill.setAttribute("aria-expanded", "true");
          box = h("div", { class: "cite-box" }, h("b", {}, c.source), " · ", c.text, c.metrics ? h("span", { class: "metric", style: { marginLeft: "6px" } }, c.metrics) : null);
          foot.append(box); }
      } }, c.id);
      foot.append(pill);
    });
  } else if (e.kind === "skill_line" || e.kind === "headline") {
    foot.append(h("span", { class: "tiny muted" }, "Skill names checked against your knowledge base"));
  }
  const lines = [];
  if (e.op === "add_experience") {
    lines.push(h("div", { class: "ln add" }, h("span", { class: "sg" }, "+"), h("span", { class: "tx job" }, `${e.title} - ${e.company_location}  ·  ${e.dates || ""}`)));
    e.bullets.forEach((b) => lines.push(h("div", { class: "ln add" }, h("span", { class: "sg" }, "•"), h("span", { class: "tx" }, b.text))));
  } else {
    if (e.old) lines.push(h("div", { class: "ln del" }, h("span", { class: "sg" }, "−"), h("span", { class: "tx" }, e.old)));
    if (e.new) lines.push(h("div", { class: "ln add" }, h("span", { class: "sg" }, "+"), h("span", { class: "tx" }, e.new)));
  }
  return h("article", { class: "diff", style: { "--i": i } },
    h("div", { class: "diff-head" }, h("span", { class: `badge ${tone}` }, label),
      h("span", { class: "tiny muted" }, (e.section || "top").toLowerCase()), h("span", { class: "why" }, e.reason)),
    lines, foot);
}


async function viewTailor(alive) {
  const root = h("div", {}, svgDefs());
  const panel = h("div", {});
  let unsub = null;
  let lastStatus = null;
  onCleanup(() => { unsub?.(); clearInterval(timerId); });
  let timerId = 0;

  function route() {
    unsub?.(); unsub = null;
    const w = watcher("tailor");
    if (!w) return drawForm();
    lastStatus = null;
    unsub = w.on(() => {
      const st = w.expired ? "expired" : w.snap?.status || "running";
      if (st === "running" && lastStatus === "running") return updateRunning(w);
      lastStatus = st;
      drawJob(w);
    });
    drawJob(w);
  }

  function drawForm(err) {
    clearInterval(timerId);
    const saved = store.get("tailor.form", {});
    const save = () => store.set("tailor.form", { jd: jd.value, company: company.value, role: role.value, url: url.value });
    const jd = h("textarea", { class: "textarea", id: "jd", placeholder: "Paste the full job description here: title, responsibilities, requirements, nice-to-haves...",
      value: saved.jd || "", style: { minHeight: "280px" }, oninput: () => { save(); counter(); jd.classList.remove("invalid"); }, "aria-label": "Job description" });
    const company = h("input", { class: "input", id: "company", placeholder: "Auto-detected", value: saved.company || "", oninput: save });
    const role = h("input", { class: "input", id: "role", placeholder: "Auto-detected", value: saved.role || "", oninput: save });
    const url = h("input", { class: "input", id: "url", type: "url", placeholder: "https://...", value: saved.url || "", oninput: save });
    const count = h("span", { class: "hint" });
    const counter = () => {
      const n = jd.value.trim().length;
      count.textContent = n < 200 ? `${n} characters · paste at least 200` : `${n.toLocaleString()} characters`;
      count.classList.toggle("bad", n > 0 && n < 200);
    };
    counter();
    const go = h("button", { class: "btn primary lg", type: "button", onclick: () => busy(go, async () => {
      if (jd.value.trim().length < 200) { jd.classList.add("invalid"); jd.focus(); throw new Error("Paste the full job description (at least 200 characters)."); }
      const snap = await api("/api/tailor/start", { method: "POST", body: {
        jd_text: jd.value, company: company.value || null, role: role.value || null, url: url.value || null } });
      startWatch("tailor", snap);
      route();
    }) }, icon("wand"), h("span", { class: "btn-label" }, "Tailor my resume"));

    panel.replaceChildren(
      err ? h("div", { class: "callout bad", style: { marginBottom: "16px" } }, h("h3", {}, icon("alert"), "The last run failed"), h("p", { class: "small" }, err)) : null,
      h("div", { class: "split-review" },
        h("div", { class: "card pad-lg stack" },
          h("div", { class: "field" }, h("label", { for: "jd" }, "Job description"), jd, count),
          h("div", { class: "grid cols-3" },
            h("div", { class: "field" }, h("label", { for: "company" }, "Company ", h("span", { class: "muted" }, "(optional)")), company),
            h("div", { class: "field" }, h("label", { for: "role" }, "Role ", h("span", { class: "muted" }, "(optional)")), role),
            h("div", { class: "field" }, h("label", { for: "url" }, "Job link ", h("span", { class: "muted" }, "(optional)")), url)),
          h("div", { class: "row between" }, h("span", { class: "hint" }, "Your text is saved as you type."), go)),
        h("aside", { class: "card stack sticky" },
          h("h2", {}, "How it works"),
          h("ol", { class: "stack tight small", style: { paddingLeft: "18px", margin: 0 } },
            h("li", {}, h("b", {}, "Read: "), "Gemini extracts every skill and keyword from the job."),
            h("li", {}, h("b", {}, "Plan: "), "it proposes edits using only your knowledge base."),
            h("li", {}, h("b", {}, "Fact-check: "), "code rejects any edit with a skill, number or job you can't back up."),
            h("li", {}, h("b", {}, "Render: "), "Word checks the page count and builds a PDF preview."),
            h("li", {}, h("b", {}, "Review: "), "you approve, ask for changes, or discard.")),
          h("div", { class: "callout" }, h("p", { class: "small" }, "Saved to ", h("code", {}, "applications/<Company>__<Role>/"), " as .docx + .pdf, plus the job description.")))));
  }

  function stepsEl(cur, failed) {
    return h("div", { class: "steps" }, STEPS.map((label, i) => h("div", {
      class: `step ${i < cur ? "done" : i === cur && !failed ? "active" : ""}` },
      h("div", { class: "bubble" }, i < cur ? icon("check") : String(i + 1)), h("div", { class: "lbl" }, label))));
  }
  function currentStep(w) {
    let cur = 0;
    for (const e of w.events) if (e.type === "progress" && e.stage in STAGE_STEP) cur = STAGE_STEP[e.stage];
    return cur;
  }
  const fmtTime = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  function evRow(e) {
    const warn = e.level === "warn";
    const ok = /_done$|^saved$|^review$/.test(e.stage || "");
    return h("div", { class: `ev ${warn ? "warn" : ok ? "ok" : ""}` }, h("time", {}, fmtTime(e.ts)),
      h("span", { class: "ic" }, icon(warn ? "alert" : ok ? "check" : "spark")), h("span", {}, e.message));
  }

  let runEls = null;
  function drawRunning(w) {
    const feed = h("div", { class: "feed", "aria-live": "polite" });
    const steps = h("div", {});
    const title = h("h2", {});
    const timer = h("span", { class: "timer" });
    const started = w.events[0]?.ts || Date.now() / 1000;
    clearInterval(timerId);
    const tickTimer = () => { const s = Math.max(0, Math.round(Date.now() / 1000 - started)); timer.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
    tickTimer(); timerId = setInterval(tickTimer, 1000);
    runEls = { feed, steps, title, rendered: 0 };
    const cancel = h("button", { class: "btn ghost sm", onclick: () => { if (confirm("Stop following this run? It will finish in the background but you won't see the result.")) { forget("tailor"); drawForm(); } } }, "Cancel");
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card pad-lg stack", style: { gap: "22px" } },
        h("div", { class: "row between" }, h("div", { class: "row" }, h("span", { class: "spinner", style: { color: "var(--brand)" } }), title), h("div", { class: "row" }, timer, cancel)),
        steps, h("div", { class: "indeterminate" })),
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Activity")), feed)));
    updateRunning(w);
  }
  function updateRunning(w) {
    // compare with our own panel, not the document: right after a refresh the panel isn't attached yet
    if (!runEls || !panel.contains(runEls.feed)) return drawRunning(w);
    const cur = currentStep(w);
    runEls.steps.replaceChildren(stepsEl(cur));
    const progress = w.events.filter((e) => e.type === "progress");
    const last = progress[progress.length - 1];
    runEls.title.textContent = last ? STEPS[Math.min(cur, 4)] + "..." : "Starting...";
    for (const e of progress.slice(runEls.rendered)) runEls.feed.append(evRow(e));
    if (progress.length > runEls.rendered) runEls.feed.scrollTop = runEls.feed.scrollHeight;
    runEls.rendered = progress.length;
  }

  function drawJob(w) {
    if (w.expired) { toast(w.expired, "warn"); forget("tailor"); return drawForm(); }
    const s = w.snap;
    if (!s || s.status === "running") { runEls = null; return drawRunning(w); }
    clearInterval(timerId);
    if (s.status === "error") { forget("tailor"); return drawForm(s.error); }
    if (s.status === "waiting") return drawReview(w, s.interrupt.data);
    if (s.status === "done") {
      if (s.result?.outcome === "saved") return drawSaved(w, s.result);
      forget("tailor"); toast("Discarded. Nothing was saved.", "info"); return drawForm();
    }
  }

  function drawReview(w, d) {
    const delta = Math.round((d.score_after - d.score_before) * 10) / 10;
    const t = d.terms || [];
    const groups = [
      ["Newly covered", t.filter((x) => !x.before && x.after), "ok new"],
      ["Already covered", t.filter((x) => x.before && x.after), "ok"],
      ["Backed but still missing", t.filter((x) => !x.after && ["evidence", "note"].includes(x.kb_status)), "warn"],
      ["No record in your KB (not added)", t.filter((x) => !x.after && !["evidence", "note"].includes(x.kb_status) && x.kind !== "keyword"), "outline-bad"],
      ["Other keywords not covered", t.filter((x) => !x.after && !["evidence", "note"].includes(x.kb_status) && x.kind === "keyword"), "idle"],
    ].filter(([, arr]) => arr.length);

    const fb = h("textarea", { class: "textarea", placeholder: "e.g. Keep the NER project, drop the Android bullet, mention Power BI in the headline...", style: { minHeight: "90px" } });
    const fbWrap = h("div", { class: "stack tight", hidden: true }, fb,
      h("div", { class: "row", style: { justifyContent: "flex-end" } },
        h("button", { class: "btn ghost sm", onclick: () => { fbWrap.hidden = true; } }, "Cancel"),
        (() => { const b = h("button", { class: "btn primary sm", onclick: () => busy(b, async () => {
          if (!fb.value.trim()) { fb.classList.add("invalid"); throw new Error("Describe what should change."); }
          await w.resume(fb.value.trim());
        }) }, h("span", { class: "btn-label" }, "Re-plan with this feedback")); return b; })()));
    const approve = h("button", { class: "btn ok", onclick: () => busy(approve, () => w.resume("y")) }, icon("check"), h("span", { class: "btn-label" }, "Approve & save"));
    const discard = h("button", { class: "btn ghost danger", onclick: () => busy(discard, async () => { if (confirm("Discard this tailored resume?")) await w.resume("n"); }) }, h("span", { class: "btn-label" }, "Discard"));
    const changes = h("button", { class: "btn", onclick: () => { fbWrap.hidden = false; fb.focus(); } }, "Request changes");

    const pdf = d.has_pdf ? h("div", { class: "card stack sticky" },
      h("div", { class: "row between" }, h("h2", {}, "Preview"), h("a", { class: "btn sm ghost", href: `/api/jobs/${w.id}/draft.pdf`, target: "_blank", rel: "noopener" }, icon("eye"), "Open")),
      h("iframe", { class: "pdf-frame", src: `/api/jobs/${w.id}/draft.pdf#view=FitH`, title: "Draft resume preview", loading: "lazy" }))
      : h("div", { class: "card" }, h("h2", {}, "Preview"), h("p", { class: "small muted", style: { marginTop: "8px" } }, "PDF preview needs Microsoft Word on this PC."));

    const warnings = [
      d.dropped.length ? h("div", { class: "callout warn" }, h("h3", {}, icon("shield"), `Fact checker dropped ${d.dropped.length} edit(s)`), h("ul", {}, d.dropped.map((x) => h("li", {}, x)))) : null,
      d.unbacked.length ? h("div", { class: "callout warn" }, h("h3", {}, icon("alert"), "On the resume with no evidence (interviewers may ask)"),
        h("div", { class: "chips" }, d.unbacked.map((x, i) => h("span", { class: "chip outline-bad", style: { "--i": i } }, x))),
        h("p", { class: "small", style: { marginTop: "8px" } }, "Back them up in the Interview, or ask for them to be removed.")) : null,
      d.red_flags.length ? h("div", { class: "callout bad" }, h("h3", {}, icon("alert"), "Red flags in this job post"), h("ul", {}, d.red_flags.map((x) => h("li", {}, x)))) : null,
    ].filter(Boolean);

    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card pad-lg hero" },
        h("div", { class: "row between", style: { alignItems: "center", gap: "24px" } },
          h("div", { class: "stack tight grow" },
            h("div", { class: "eyebrow" }, "Ready for review"),
            h("h1", {}, d.role), h("div", { class: "row muted" }, h("b", { style: { color: "var(--ink)" } }, d.company),
              d.location ? h("span", {}, "· " + d.location) : null, d.work_mode ? h("span", { class: "badge" }, d.work_mode) : null),
            h("div", { class: "row", style: { marginTop: "6px" } },
              h("span", { class: "badge brand" }, `${d.edits.length} edits`),
              d.pages ? h("span", { class: `badge ${d.base_pages && d.pages > d.base_pages ? "bad" : "ok"}` }, `${d.pages} page${d.pages > 1 ? "s" : ""}`) : null,
              d.years_required ? h("span", { class: "badge" }, `asks ${d.years_required} · you ${d.years_mine || "?"}`) : null),
            d.plan_note ? h("p", { class: "small muted", style: { marginTop: "6px", maxWidth: "70ch" } }, d.plan_note) : null),
          h("div", { class: "stack tight", style: { alignItems: "center" } }, gauge(d.score_before, d.score_after),
            h("span", { class: `delta ${delta < 0 ? "neg" : ""}` }, `${delta >= 0 ? "+" : ""}${delta} pts keyword match`),
            h("span", { class: "tiny muted" }, `was ${d.score_before}%`)))),
      h("div", { class: "split-review" },
        h("div", { class: "stack", style: { gap: "18px" } },
          h("div", { class: "card stack" }, h("h2", {}, "Keywords from the job"),
            groups.map(([label, arr, cls]) => h("div", { class: "stack tight" }, h("div", { class: "tiny muted", style: { fontWeight: 650, textTransform: "uppercase", letterSpacing: ".06em" } }, `${label} · ${arr.length}`),
              h("div", { class: "chips" }, arr.map((x, i) => h("span", { class: `chip ${cls}`, style: { "--i": i }, title: `${x.kind} · KB: ${x.kb_status}` }, x.term, x.kind === "required" ? h("span", { class: "d", title: "required" }) : null)))))),
          ...warnings,
          h("div", { class: "stack" }, h("h2", {}, "Proposed edits"),
            d.edits.length ? d.edits.map(diffCard) : h("div", { class: "card" }, h("p", { class: "muted" }, "No edits passed the fact check. Try requesting changes.")))),
        pdf),
      h("div", { class: "actionbar" }, h("div", { class: "grow small muted" }, "Approving saves the .docx and .pdf to your applications folder."), discard, changes, approve),
      fbWrap));
  }

  function drawSaved(w, r) {
    forget("tailor"); store.del("tailor.form"); // shown once; the next visit starts fresh
    const folder = (r.out_dir || "").split(/[\\/]/).pop();
    const files = r.saved_files || [];
    const pdf = files.find((f) => f.endsWith(".pdf")), docx = files.find((f) => f.endsWith(".docx"));
    const openFolder = h("button", { class: "btn", onclick: () => busy(openFolder, () => api("/api/open", { method: "POST", body: { folder } })) }, icon("folder"), h("span", { class: "btn-label" }, "Open folder"));
    const again = h("button", { class: "btn primary", onclick: () => drawForm() }, icon("wand"), h("span", { class: "btn-label" }, "Tailor another"));
    panel.replaceChildren(h("div", { class: "card pad-lg success" },
      h("div", { svg: '<svg class="check-anim" viewBox="0 0 82 82"><circle class="bg" cx="41" cy="41" r="38"/><circle cx="41" cy="41" r="38" transform="rotate(-90 41 41)"/><path d="M25 42l11 11 21-23"/></svg>' }),
      h("h1", {}, "Resume saved"),
      h("p", { class: "muted" }, h("code", {}, `applications/${folder}`)),
      h("div", { class: "row", style: { justifyContent: "center" } },
        pdf ? h("a", { class: "btn", href: `/api/files/${encodeURIComponent(folder)}/${encodeURIComponent(pdf)}`, target: "_blank", rel: "noopener" }, icon("eye"), "View PDF") : null,
        docx ? h("a", { class: "btn", href: `/api/files/${encodeURIComponent(folder)}/${encodeURIComponent(docx)}` }, icon("down"), "Download .docx") : null,
        docx ? h("a", { class: "btn", href: `#/editor/${encodeURIComponent(folder)}` }, icon("pen"), "Edit resume") : null,
        openFolder, again),
      h("p", { class: "small muted" }, "Apply on the company site yourself, then mark it as applied in ", h("a", { href: "#/applications" }, "Applications"), ".")));
  }

  root.append(pageHead("Truthful tailoring", "Tailor a resume", "Paste a job description. Every change is checked against your knowledge base before you see it."), panel);
  route();
  return root;
}

// ============ APPLICATIONS ============
async function viewApplications(alive) {
  const { rows, statuses } = await api("/api/applications");
  if (!alive()) return h("div");
  let filter = store.get("apps.filter", "all");
  const body = h("div", {});
  const label = (s) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  const seg = h("div", { class: "seg" });
  function drawSeg() {
    const counts = rows.reduce((a, r) => (a[r.status] = (a[r.status] || 0) + 1, a), {});
    seg.replaceChildren(...["all", ...statuses].filter((s) => s === "all" || counts[s]).map((s) => h("button", {
      type: "button", "aria-pressed": String(filter === s), onclick: () => { filter = s; store.set("apps.filter", s); drawSeg(); draw(); },
    }, s === "all" ? "All" : label(s), h("span", { class: "n" }, s === "all" ? rows.length : counts[s]))));
  }
  function draw() {
    const list = rows.filter((r) => filter === "all" || r.status === filter);
    if (!rows.length) return body.replaceChildren(h("div", { class: "card" }, empty("brief", "No applications yet", "Tailored resumes show up here with their match scores.", h("a", { class: "btn primary", href: "#/tailor" }, "Tailor your first resume"))));
    body.replaceChildren(h("div", { class: "card" }, list.length ? list.map((r, i) => {
      const sel = h("select", { class: `status-select st-${r.status}`, "aria-label": `Status for ${r.company}`, onchange: async (e) => {
        const prev = r.status, next = e.target.value;
        sel.className = `status-select st-${next}`;
        try { await api(`/api/applications/${encodeURIComponent(r.folder)}/status`, { method: "POST", body: { status: next } });
          r.status = next; drawSeg(); toast(`${r.company}: ${label(next)}`, "ok", 2200);
        } catch (err) { toast(err.message, "bad"); e.target.value = prev; sel.className = `status-select st-${prev}`; }
      } }, statuses.map((s) => h("option", { value: s, ...(s === r.status ? { selected: true } : {}) }, label(s))));
      const pdf = r.files.find((f) => f.endsWith(".pdf")), docx = r.files.find((f) => f.endsWith(".docx"));
      const f = encodeURIComponent(r.folder);
      const open = h("button", { class: "icon-btn", title: "Open folder", "aria-label": "Open folder", onclick: () => busy(open, () => api("/api/open", { method: "POST", body: { folder: r.folder } })) }, icon("folder"));
      return h("div", { class: "app-row", style: { animation: "rise .4s var(--ease) both", animationDelay: `${i * 40}ms` } },
        h("div", {}, h("div", { class: "co" }, r.company), h("div", { class: "small muted" }, r.role),
          h("div", { class: "tiny muted" }, [r.location, r.date_found].filter(Boolean).join(" · "))),
        h("div", { class: "mini-bars" },
          h("div", { class: "lbl" }, h("span", {}, "Match"), h("span", {}, `${r.match_before}% → ${r.match_after}%`)),
          (() => { const b = h("div", { class: "bar ok" }, h("span")); requestAnimationFrame(() => requestAnimationFrame(() => { b.firstChild.style.width = `${r.match_after}%`; })); return b; })()),
        sel,
        h("div", { class: "row", style: { justifyContent: "flex-end", gap: "6px" } },
          pdf ? h("a", { class: "icon-btn", href: `/api/files/${f}/${encodeURIComponent(pdf)}`, target: "_blank", rel: "noopener", title: "View PDF", "aria-label": "View PDF" }, icon("eye")) : null,
          docx ? h("a", { class: "icon-btn", href: `#/editor/${f}`, title: "Edit resume", "aria-label": `Edit resume for ${r.company}` }, icon("pen")) : null,
          docx ? h("a", { class: "icon-btn", href: `/api/files/${f}/${encodeURIComponent(docx)}`, title: "Download .docx", "aria-label": "Download docx" }, icon("down")) : null,
          r.job_url ? h("a", { class: "icon-btn", href: r.job_url, target: "_blank", rel: "noopener", title: "Job posting", "aria-label": "Job posting" }, icon("link")) : null,
          open));
    }) : h("p", { class: "muted", style: { padding: "20px" } }, "Nothing with this status.")));
  }
  drawSeg(); draw();
  return h("div", {}, pageHead("Pipeline", "Applications", "Every tailored resume, saved on your PC. Track where each one stands.",
    h("a", { class: "btn primary", href: "#/tailor" }, icon("plus"), h("span", { class: "btn-label" }, "New"))),
  h("div", { style: { marginBottom: "16px" } }, seg), body);
}

// ============ RESUME EDITOR ============
// The resume is edited as top lines + sections -> blocks (job/project entries or single lines) -> bullets.
// Typing changes the model in place (no redraw, so focus is never lost); add / delete / move redraws with a
// FLIP animation. Every change is undoable, kept as a local draft, and checked live by the server.
const ED_HEADER = {
  job_header: ["Role - Company, City", "Dates (e.g. June 2024 - Present)", "Job"],
  project_header: ["Project name", "Tagline or tech stack", "Project"],
  education: ["Degree - Institution, City", "Years · CGPA", "Education"],
};
const ED_ADD = { job_header: "job", project_header: "project", education: "education line", skill_line: "skill line", bullet: "bullet" };
const BULLET_MAX = 260;
let edSeq = 0;
const edUid = () => `u${Date.now().toString(36)}${++edSeq}`;
const edReduce = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function edLines(doc) {
  const out = [...(doc.top || [])];
  for (const s of doc.sections || []) {
    out.push(s.header, ...(s.tail || []));
    for (const b of s.blocks || []) out.push(b.head, ...(b.bullets || []), ...(b.tail || []));
    out.push(...(s.end || []));
  }
  return out;
}
function edTag(doc) { for (const ln of edLines(doc)) if (!ln.uid) ln.uid = edUid(); return doc; }
const edText = (ln) => {
  const f = ln.fields || {};
  if (ln.kind === "skill_line") return `${f.label || ""}: ${f.value || ""}`;
  if (ED_HEADER[ln.kind]) return [f.main, f.detail].filter(Boolean).join(" | ");
  return f.text ?? ln.text ?? "";
};

async function editorPicker(alive) {
  const list = await api("/api/resumes");
  if (!alive()) return h("div");
  const fmt = (t) => new Date(t * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const card = (r, i) => {
    const draft = store.get(`edit.${r.key}`);
    return h("a", { class: "card lift ed-pick", href: `#/editor/${encodeURIComponent(r.key)}`, style: { "--i": i } },
      h("div", { class: `ed-pick-ico ${r.base ? "base" : ""}` }, icon(r.base ? "shield" : "file")),
      h("div", { class: "grow" },
        h("div", { class: "row between" }, h("b", {}, r.title), draft ? h("span", { class: "badge warn" }, "Unsaved draft") : null),
        h("div", { class: "small muted" }, r.sub),
        h("div", { class: "row tiny muted", style: { marginTop: "8px", gap: "8px" } },
          r.base ? h("span", { class: "badge brand" }, "Used for all new tailoring") : null,
          r.match ? h("span", { class: "badge ok" }, `${r.match}% match`) : null,
          r.status ? h("span", { class: "badge" }, r.status.replace(/_/g, " ")) : null,
          r.versions ? h("span", {}, icon("clock"), ` ${r.versions} earlier version${r.versions > 1 ? "s" : ""}`) : null,
          h("span", {}, `Edited ${fmt(r.modified)}`))),
      icon("arrow", "ed-pick-go"));
  };
  const base = list.filter((r) => r.base), apps = list.filter((r) => !r.base);
  return h("div", {},
    pageHead("Resumes", "Resume editor", "Edit any resume section by section, even after you approved it. Every save keeps the previous version, so nothing is lost."),
    h("div", { class: "stack" },
      base.map(card),
      h("h3", { class: "ed-group" }, `Tailored resumes (${apps.length})`),
      apps.length ? h("div", { class: "grid cols-2 keep-1" }, apps.map((r, i) => card(r, i + 1)))
        : h("div", { class: "card" }, empty("brief", "No tailored resumes yet", "Resumes you approve in Tailor or Autopilot show up here.", h("a", { class: "btn primary", href: "#/tailor" }, "Tailor a resume")))));
}

async function viewEditor(alive) {
  const key = decodeURIComponent((location.hash.match(/^#\/editor\/([^/?#]+)/) || [])[1] || "");
  if (!key) return editorPicker(alive);
  const enc = encodeURIComponent(key);
  const d = await api(`/api/resumes/${enc}`);
  if (!alive()) return h("div");

  // ---------- state ----------
  let doc = edTag(d.structure);
  let token = doc.token;
  let saved = JSON.stringify(doc);
  let checks = d.checks;
  let versions = d.versions || [];
  let pages = null;
  let saving = false;
  const past = [], future = [];
  const collapsed = new Set();
  const draftKey = `edit.${key}`;
  let typing = false, typingT = 0, draftT = 0, checkT = 0, paperT = 0, checkSeq = 0;

  const isDirty = () => JSON.stringify(doc) !== saved;
  const snap = () => JSON.stringify(doc);
  function pushHist() { past.push(snap()); if (past.length > 200) past.shift(); future.length = 0; }
  function beforeType() {
    if (!typing) { pushHist(); typing = true; }
    clearTimeout(typingT); typingT = setTimeout(() => { typing = false; }, 900);
  }
  function changed({ now = false } = {}) {
    drawStatus();
    clearTimeout(draftT);
    draftT = setTimeout(() => { if (isDirty()) store.set(draftKey, { token, doc, at: Date.now() }); else store.del(draftKey); }, 350);
    clearTimeout(checkT); checkT = setTimeout(runChecks, now ? 50 : 700);
    clearTimeout(paperT); paperT = setTimeout(drawPaper, 220);
  }
  function mutate(fn, focus) {
    pushHist(); typing = false;
    const before = measure();
    fn();
    drawEditor();
    flip(before);
    changed({ now: true });
    if (focus) focusLine(focus);
  }
  function restoreSnap(s) {
    doc = JSON.parse(s); typing = false;
    const before = measure(); drawEditor(); flip(before); changed({ now: true });
  }
  const undo = () => { if (!past.length) return; future.push(snap()); restoreSnap(past.pop()); };
  const redo = () => { if (!future.length) return; past.push(snap()); restoreSnap(future.pop()); };

  // ---------- animation helpers ----------
  function measure() {
    const m = new Map();
    editorEl.querySelectorAll("[data-uid]").forEach((el) => m.set(el.dataset.uid, el.getBoundingClientRect().top));
    return m;
  }
  function flip(before) {
    if (edReduce() || !before.size) return;
    editorEl.querySelectorAll("[data-uid]").forEach((el) => {
      const was = before.get(el.dataset.uid);
      if (was == null) { el.classList.add("ed-new"); return; }
      const parent = el.parentElement?.closest("[data-uid]");
      const pShift = parent && before.has(parent.dataset.uid) ? before.get(parent.dataset.uid) - parent.getBoundingClientRect().top : 0;
      const dy = was - el.getBoundingClientRect().top - pShift;
      if (Math.abs(dy) > 1) el.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }], { duration: 340, easing: "cubic-bezier(.2,.8,.2,1)" });
    });
  }
  function removeAnimated(uid, fn) {
    const el = editorEl.querySelector(`[data-uid="${uid}"]`);
    if (!el || edReduce()) return mutate(fn);
    el.style.overflow = "hidden";
    el.animate([{ opacity: 1, height: `${el.offsetHeight}px` }, { opacity: 0, height: "0px", marginTop: "0px", marginBottom: "0px", paddingTop: "0px", paddingBottom: "0px" }],
      { duration: 220, easing: "ease-in" }).onfinish = () => mutate(fn);
  }
  function focusLine(uid, atEnd = true) {
    requestAnimationFrame(() => {
      const el = editorEl.querySelector(`[data-uid="${uid}"] .ed-in`);
      if (!el) return;
      el.focus();
      if (atEnd && el.setSelectionRange) { const n = el.value.length; el.setSelectionRange(n, n); }
    });
  }
  function flash(uid) {
    const el = editorEl.querySelector(`[data-uid="${uid}"]`);
    if (!el) return;
    const sec = el.closest(".ed-sec");
    if (sec && collapsed.has(sec.dataset.uid)) { collapsed.delete(sec.dataset.uid); drawEditor(); return flash(uid); }
    el.scrollIntoView({ behavior: edReduce() ? "auto" : "smooth", block: "center" });
    el.classList.remove("ed-flash"); void el.offsetWidth; el.classList.add("ed-flash");
    el.querySelector(".ed-in")?.focus({ preventScroll: true });
  }

  // ---------- building blocks ----------
  function input(obj, k, opts = {}) {
    const { ph = "", label, multi = false, upper = false, max = 600, cls = "", onKey, onInput } = opts;
    const el = h(multi ? "textarea" : "input", { class: `${multi ? "textarea ed-ta" : "input"} ed-in ${cls}`, placeholder: ph, "aria-label": label || ph, maxlength: max, rows: multi ? 1 : null, spellcheck: "true" });
    el.value = obj[k] ?? "";
    el.addEventListener("input", () => { beforeType(); obj[k] = upper ? el.value.toUpperCase() : el.value; onInput?.(el.value); changed(); });
    if (onKey) el.addEventListener("keydown", onKey);
    else if (multi && !opts.enter) el.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); }); // one-line fields that wrap
    if (multi) autosize(el);
    return el;
  }
  const tool = (ic, label, fn, cls = "") => h("button", { type: "button", class: `icon-btn ed-tool ${cls}`, title: label, "aria-label": label, onclick: fn }, icon(ic));
  function move(arr, i, dir) { const j = i + dir; if (j < 0 || j >= arr.length) return; mutate(() => { [arr[i], arr[j]] = [arr[j], arr[i]]; }, null); }

  // drag and drop (mouse); the up/down buttons do the same on touch screens and keyboards
  let drag = null;
  function handle(kind, arr, i, rowEl) {
    const el = h("span", { class: "ed-grip", draggable: "true", title: "Drag to reorder", "aria-hidden": "true" }, icon("grip"));
    el.addEventListener("dragstart", (e) => {
      drag = { kind, arr, item: arr[i] };
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", kind);
      try { e.dataTransfer.setDragImage(rowEl(), 24, 20); } catch {}
      requestAnimationFrame(() => rowEl()?.classList.add("ed-dragging"));
    });
    el.addEventListener("dragend", () => { drag = null; editorEl.querySelectorAll(".ed-dragging,.drop-before,.drop-after").forEach((x) => x.classList.remove("ed-dragging", "drop-before", "drop-after")); });
    return el;
  }
  function dropTarget(el, kind, arr, i) {
    const accepts = () => drag && drag.kind === kind && (kind === "bullet" || drag.arr === arr);
    el.addEventListener("dragover", (e) => {
      if (!accepts()) return;
      e.preventDefault(); e.stopPropagation();
      const after = e.clientY > el.getBoundingClientRect().top + el.offsetHeight / 2;
      el.classList.toggle("drop-after", after); el.classList.toggle("drop-before", !after);
    });
    el.addEventListener("dragleave", () => el.classList.remove("drop-before", "drop-after"));
    el.addEventListener("drop", (e) => {
      if (!accepts()) return;
      e.preventDefault(); e.stopPropagation();
      const after = el.classList.contains("drop-after");
      el.classList.remove("drop-before", "drop-after");
      const { arr: from, item } = drag;
      drag = null;
      mutate(() => {
        const fi = from.indexOf(item);
        let ti = arr.indexOf(arr[i]) + (after ? 1 : 0);
        from.splice(fi, 1);
        if (from === arr && fi < ti) ti--;
        arr.splice(ti, 0, item);
      });
    });
  }

  function newLine(kind, templateLine, fields) {
    const tpl = templateLine ? (templateLine.src ?? templateLine.template) : doc.templates[kind];
    return { uid: edUid(), src: null, template: tpl ?? doc.templates[kind], kind, fields };
  }
  const emptyFields = (kind) => kind === "skill_line" ? { label: "", value: "" } : ED_HEADER[kind] ? { main: "", detail: "" } : { text: "" };

  function bulletRow(list, i) {
    const b = list[i];
    const count = h("span", { class: "ed-count" });
    const setCount = (v) => { count.textContent = `${v.length}/${BULLET_MAX}`; count.classList.toggle("over", v.length > BULLET_MAX); count.classList.toggle("near", v.length > BULLET_MAX - 30 && v.length <= BULLET_MAX); };
    const ta = input(b.fields, "text", { multi: true, ph: "Start with an action verb: Built, Reduced, Shipped...", label: "Bullet", max: 600, onInput: setCount,
      onKey: (e) => {
        if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); const nb = newLine("bullet", b, { text: "" }); mutate(() => list.splice(list.indexOf(b) + 1, 0, nb), nb.uid); }
        else if (e.key === "Backspace" && !ta.value && list.length > 1) { e.preventDefault(); const prev = list[Math.max(0, list.indexOf(b) - 1)]; mutate(() => list.splice(list.indexOf(b), 1), prev !== b ? prev.uid : null); }
        else if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); move(list, list.indexOf(b), e.key === "ArrowUp" ? -1 : 1); focusLine(b.uid); }
      } });
    setCount(b.fields.text || "");
    let row;
    row = h("div", { class: "ed-bullet", "data-uid": b.uid },
      handle("bullet", list, i, () => row),
      h("span", { class: "ed-dot", "aria-hidden": "true" }),
      h("div", { class: "grow" }, ta, count),
      h("div", { class: "ed-tools" },
        tool("up", "Move up (Alt+Up)", () => move(list, i, -1)),
        tool("chev", "Move down (Alt+Down)", () => move(list, i, 1)),
        tool("trash", "Delete bullet", () => removeAnimated(b.uid, () => list.splice(list.indexOf(b), 1)), "danger")));
    dropTarget(row, "bullet", list, i);
    return row;
  }

  function headFields(ln) {
    const [mainPh, detailPh] = ED_HEADER[ln.kind];
    return h("div", { class: "ed-head-fields" },
      h("label", { class: "field" }, h("span", { class: "tiny muted" }, mainPh), input(ln.fields, "main", { ph: mainPh, cls: "ed-strong", multi: true })),
      h("label", { class: "field" }, h("span", { class: "tiny muted" }, detailPh), input(ln.fields, "detail", { ph: detailPh, cls: "ed-italic", multi: true })));
  }

  function blockCard(sec, j) {
    const blocks = sec.blocks, b = blocks[j], ln = b.head;
    const del = () => {
      const what = b.type === "entry" ? `"${ln.fields.main || "this entry"}" and its ${b.bullets.length} bullet(s)` : "this line";
      if (b.type === "entry" && b.bullets.some((x) => (x.fields.text || "").trim()) && !confirm(`Delete ${what}? You can undo this.`)) return;
      removeAnimated(ln.uid, () => blocks.splice(blocks.indexOf(b), 1));
    };
    const tools = h("div", { class: "ed-tools" },
      tool("up", "Move up", () => move(blocks, j, -1)), tool("chev", "Move down", () => move(blocks, j, 1)),
      tool("trash", b.type === "entry" ? "Delete entry" : "Delete line", del, "danger"));
    let card;
    if (b.type === "entry") {
      const list = h("div", { class: "ed-bullets" }, b.bullets.map((_, k) => bulletRow(b.bullets, k)));
      const addB = h("button", { type: "button", class: "btn ghost sm ed-add" }, icon("plus"), "Add bullet");
      addB.onclick = () => { const nb = newLine("bullet", b.bullets[b.bullets.length - 1], { text: "" }); mutate(() => b.bullets.push(nb), nb.uid); };
      // dropping a bullet on the empty area of a list appends it there
      list.addEventListener("dragover", (e) => { if (drag?.kind === "bullet" && !b.bullets.length) e.preventDefault(); });
      list.addEventListener("drop", (e) => { if (drag?.kind !== "bullet" || b.bullets.length) return; e.preventDefault(); const { arr, item } = drag; drag = null; mutate(() => { arr.splice(arr.indexOf(item), 1); b.bullets.push(item); }); });
      card = h("div", { class: "ed-entry", "data-uid": ln.uid },
        h("div", { class: "ed-entry-head" }, handle("block", blocks, j, () => card), h("span", { class: "chip brand ed-kind" }, ED_HEADER[ln.kind][2]), h("div", { class: "grow" }), tools),
        headFields(ln), list, addB);
    } else {
      let body;
      if (ln.kind === "skill_line") {
        body = h("div", { class: "ed-skill" },
          input(ln.fields, "label", { ph: "Group (e.g. Programming)", label: "Skill group", cls: "ed-strong", max: 80, multi: true }),
          input(ln.fields, "value", { ph: "Comma-separated, most relevant first", label: "Skills", multi: true }));
      } else if (ED_HEADER[ln.kind]) body = headFields(ln);
      else if (ln.kind === "bullet") body = h("div", { class: "row", style: { alignItems: "flex-start", flexWrap: "nowrap" } }, h("span", { class: "ed-dot" }), h("div", { class: "grow" }, input(ln.fields, "text", { multi: true, ph: "Bullet text", label: "Bullet" })));
      else body = input(ln.fields, "text", { multi: true, ph: "Text", label: "Line" });
      card = h("div", { class: `ed-line k-${ln.kind}`, "data-uid": ln.uid }, handle("block", blocks, j, () => card), h("div", { class: "grow" }, body), tools);
    }
    dropTarget(card, "block", blocks, j);
    return card;
  }

  function sectionKinds(sec) {
    const title = (sec.header.fields.text || "").toUpperCase();
    const kinds = new Set(sec.blocks.map((b) => b.head.kind));
    if (/EXPERIENCE|WORK|EMPLOY/.test(title)) kinds.add("job_header");
    if (/PROJECT/.test(title)) kinds.add("project_header");
    if (/SKILL/.test(title)) kinds.add("skill_line");
    if (/EDUCATION/.test(title)) kinds.add("education");
    if (!kinds.size) ["bullet", "skill_line", "job_header", "project_header"].forEach((k) => kinds.add(k));
    return [...kinds].filter((k) => doc.templates[k] != null);
  }
  function addBlock(sec, kind) {
    const sameKind = [...sec.blocks].reverse().find((b) => b.head.kind === kind)?.head;
    const head = newLine(kind, sameKind, emptyFields(kind));
    const block = { type: ED_HEADER[kind] && kind !== "education" ? "entry" : "line", head, bullets: [], tail: [] };
    if (block.type === "entry") {
      const tplBullet = sec.blocks.flatMap((b) => b.bullets)[0];
      block.bullets.push(newLine("bullet", tplBullet, { text: "" }));
    }
    mutate(() => sec.blocks.push(block), head.uid);
  }

  function sectionCard(sec, i) {
    const secs = doc.sections, uid = sec.header.uid;
    const isCol = collapsed.has(uid);
    const n = sec.blocks.length;
    const title = input(sec.header.fields, "text", { ph: "SECTION TITLE", label: "Section title", upper: true, max: 38, cls: "ed-sec-title" });
    const del = () => {
      if (n && !confirm(`Delete the whole ${sec.header.fields.text || "untitled"} section (${n} item${n > 1 ? "s" : ""})? You can undo this.`)) return;
      removeAnimated(uid, () => secs.splice(secs.indexOf(sec), 1));
    };
    let card;
    const blocks = h("div", { class: "ed-blocks" }, sec.blocks.map((_, j) => blockCard(sec, j)));
    card = h("section", { class: `card ed-sec ${isCol ? "collapsed" : ""}`, "data-uid": uid, "aria-label": `Section ${sec.header.fields.text}` },
      h("div", { class: "ed-sec-head" },
        handle("section", secs, i, () => card),
        h("button", { type: "button", class: "icon-btn ed-tool ed-col", "aria-expanded": String(!isCol), "aria-label": isCol ? "Expand section" : "Collapse section",
          onclick: () => { isCol ? collapsed.delete(uid) : collapsed.add(uid); drawEditor(); } }, icon("chev")),
        title,
        h("span", { class: "badge" }, `${n} item${n === 1 ? "" : "s"}`),
        h("div", { class: "ed-tools" }, tool("up", "Move section up", () => move(secs, i, -1)), tool("chev", "Move section down", () => move(secs, i, 1)), tool("trash", "Delete section", del, "danger"))),
      isCol ? null : h("div", { class: "ed-sec-body" }, blocks,
        h("div", { class: "row ed-adds" }, sectionKinds(sec).map((k) => h("button", { type: "button", class: "btn sm", onclick: () => addBlock(sec, k) }, icon("plus"), `Add ${ED_ADD[k]}`)))));
    dropTarget(card, "section", secs, i);
    return card;
  }

  function topCard() {
    const rows = doc.top.filter((ln) => ln.kind !== "blank").map((ln) => {
      if (ln.locked) {
        return h("div", { class: "ed-line ed-locked", "data-uid": ln.uid }, icon("lock"),
          h("div", { class: "grow" }, h("div", { class: "small" }, ln.text),
            h("div", { class: "tiny muted" }, "Contact details contain links, so edit them in Word to keep the links working.")));
      }
      const big = ln.kind === "name";
      return h("div", { class: "ed-line", "data-uid": ln.uid },
        h("label", { class: "field grow" }, h("span", { class: "tiny muted" }, big ? "Name" : ln.kind === "headline" ? "Headline (the line recruiters read first)" : "Line"),
          input(ln.fields, "text", { ph: big ? "Your name" : "Headline", cls: big ? "ed-name" : "ed-strong", max: 200 })));
    });
    return h("section", { class: "card ed-sec ed-top" }, h("div", { class: "ed-sec-head" }, h("span", { class: "eyebrow", style: { margin: 0 } }, "Top of the page")), h("div", { class: "stack tight" }, rows));
  }

  function addSection() {
    const header = newLine("section_header", null, { text: "NEW SECTION" });
    mutate(() => doc.sections.push({ header, tail: [], blocks: [], end: [] }), header.uid);
    requestAnimationFrame(() => editorEl.querySelector(`[data-uid="${header.uid}"] .ed-in`)?.select());
  }

  const editorEl = h("div", { class: "stack ed-doc" });
  function drawEditor() {
    editorEl.replaceChildren(topCard(), doc.sections.map((s, i) => sectionCard(s, i)),
      h("button", { type: "button", class: "btn ghost ed-add-sec", onclick: addSection }, icon("plus"), "Add section"));
  }

  // ---------- fixes (one click, undoable) ----------
  const allLines = () => edLines(doc).filter((ln) => ln.fields && !ln.locked);
  const bullets = () => doc.sections.flatMap((s) => s.blocks.flatMap((b) => [...(b.head.kind === "bullet" ? [b.head] : []), ...b.bullets]));
  function fixTidy() { for (const ln of allLines()) for (const k of Object.keys(ln.fields)) ln.fields[k] = String(ln.fields[k]).replace(/[ \t]+/g, " ").replace(/\s*,\s*/g, k === "value" ? ", " : "$&").trim(); }
  function fixPeriods() {
    const bs = bullets().filter((b) => (b.fields.text || "").trim());
    const dots = bs.filter((b) => b.fields.text.trim().endsWith(".")).length;
    const want = dots * 2 >= bs.length;
    for (const b of bs) { const t = b.fields.text.trim().replace(/\.+$/, ""); b.fields.text = want ? t + "." : t; }
  }
  function fixCapitalize(uid) { for (const b of bullets()) if (!uid || b.uid === uid) b.fields.text = (b.fields.text || "").replace(/^\s*([a-z])/, (m, c) => c.toUpperCase()); }
  const FIXES = { tidy: ["Tidy spaces", () => fixTidy()], periods: ["Make consistent", () => fixPeriods()], capitalize: ["Capitalise", (uid) => fixCapitalize(uid)] };
  function cleanAll() { mutate(() => { fixTidy(); fixPeriods(); fixCapitalize(); }); toast("Cleaned up spacing, capitals and bullet endings. Undo if you don't like it.", "ok", 3500); }

  // ---------- right panel: match, checks, outline, page view ----------
  const statusEl = h("div", { class: "ed-status" });
  const matchEl = h("div", {});
  const issuesEl = h("div", { class: "stack tight" });
  const outlineEl = h("div", { class: "ed-outline" });
  const paperEl = h("div", { class: "paper", "aria-label": "Page view of the resume" });
  let tab = store.get("edit.tab", "checks");
  const tabs = h("div", { class: "seg", role: "tablist" });
  const panes = { checks: h("div", { class: "stack" }), page: h("div", { class: "paper-wrap" }, paperEl) };

  function drawTabs() {
    tabs.replaceChildren(...[["checks", "Checks"], ["page", "Page view"]].map(([id, label]) => h("button", { type: "button", role: "tab", "aria-pressed": String(tab === id),
      onclick: () => { tab = id; store.set("edit.tab", id); drawTabs(); if (id === "page") drawPaper(); } }, label,
      id === "checks" && checks.issues.length ? h("span", { class: "n" }, checks.issues.length) : null)));
    panes.checks.hidden = tab !== "checks"; panes.page.hidden = tab !== "page";
  }

  function drawStatus() {
    const dirty = isDirty();
    statusEl.className = `ed-status ${saving ? "saving" : dirty ? "dirty" : "clean"}`;
    statusEl.replaceChildren(h("span", { class: "dot" }), saving ? "Saving..." : dirty ? "Unsaved changes (kept as a draft)" : "All changes saved");
    undoBtn.disabled = !past.length; redoBtn.disabled = !future.length;
    saveBtn.disabled = saving || !dirty; revertBtn.disabled = !dirty;
  }

  function drawMatch() {
    if (checks.score == null) {
      matchEl.replaceChildren();
      return;
    }
    const tailored = parseFloat(d.match_after), orig = parseFloat(d.match_before);
    const delta = isFinite(tailored) ? Math.round((checks.score - tailored) * 10) / 10 : 0;
    const bar = h("div", { class: "bar ok" }, h("span", { style: { width: `${checks.score}%` } }));
    const req = checks.terms.filter((t) => t.kind !== "keyword");
    const missingOk = req.filter((t) => !t.found && (t.kb_status === "evidence" || t.kb_status === "note"));
    const missingNo = req.filter((t) => !t.found && !(t.kb_status === "evidence" || t.kb_status === "note"));
    const found = checks.terms.filter((t) => t.found);
    matchEl.replaceChildren(h("div", { class: "card" },
      h("div", { class: "row between" }, h("h3", {}, "Keyword match"),
        h("div", { class: "row", style: { gap: "6px" } }, h("b", { class: "ed-score" }, `${checks.score}%`),
          delta ? h("span", { class: `badge ${delta > 0 ? "ok" : "bad"}` }, `${delta > 0 ? "+" : ""}${delta}`) : null)),
      bar,
      h("p", { class: "tiny muted", style: { margin: "6px 0 12px" } }, `Original resume ${isFinite(orig) ? orig : "?"}% · when saved ${isFinite(tailored) ? tailored : "?"}% · now ${checks.score}%`),
      missingOk.length ? h("div", { class: "stack tight", style: { marginBottom: "10px" } }, h("div", { class: "tiny ed-lbl" }, "Missing, but your knowledge base backs it. Add if it fits:"),
        h("div", { class: "chips" }, missingOk.map((t) => h("span", { class: "chip warn", title: t.kind }, t.term)))) : null,
      missingNo.length ? h("div", { class: "stack tight", style: { marginBottom: "10px" } }, h("div", { class: "tiny ed-lbl" }, "Missing and not in your knowledge base. Don't add:"),
        h("div", { class: "chips" }, missingNo.map((t) => h("span", { class: "chip idle strike", title: t.kb_status === "not_used" ? "You marked it NOT USED" : "No record" }, t.term)))) : null,
      found.length ? h("details", {}, h("summary", { class: "tiny ed-lbl" }, `On the resume (${found.length})`), h("div", { class: "chips", style: { marginTop: "8px" } }, found.map((t) => h("span", { class: "chip ok" }, t.term)))) : null));
    requestAnimationFrame(() => requestAnimationFrame(() => { bar.firstChild.style.width = `${checks.score}%`; }));
  }

  function drawIssues() {
    const ICON = { bad: "alert", warn: "alert", info: "info" };
    issuesEl.replaceChildren(checks.issues.length ? checks.issues.map((it, i) => h("div", { class: `ed-issue ${it.level}`, style: { "--i": i } },
      icon(ICON[it.level] || "info"),
      h("div", { class: "grow small" }, it.msg),
      it.fix && FIXES[it.fix] ? h("button", { type: "button", class: "btn sm", onclick: () => { mutate(() => FIXES[it.fix][1](it.ref)); } }, FIXES[it.fix][0]) : null,
      it.ref ? h("button", { type: "button", class: "icon-btn", title: "Show me", "aria-label": "Show me", onclick: () => flash(it.ref) }, icon("eye")) : null))
      : h("div", { class: "ed-allgood" }, icon("check"), "No problems found."));
    drawTabs();
  }

  function drawOutline() {
    outlineEl.replaceChildren(...doc.sections.map((s) => h("button", { type: "button", class: "ed-out", onclick: () => flash(s.header.uid) },
      h("span", {}, s.header.fields.text || "(untitled)"),
      h("span", { class: "tiny muted" }, `${s.blocks.length} · ${s.blocks.reduce((n, b) => n + b.bullets.length, 0)} bullets`))));
  }

  function drawPaper() {
    drawOutline();
    if (tab !== "page") return;
    const top = doc.top.filter((l) => l.kind !== "blank");
    paperEl.replaceChildren(
      top.map((l) => h("div", { class: `p-${l.kind}` }, edText(l))),
      doc.sections.map((s) => h("div", { class: "p-sec" }, h("div", { class: "p-title" }, s.header.fields.text),
        s.blocks.map((b) => {
          const l = b.head, f = l.fields;
          if (l.kind === "skill_line") return h("div", { class: "p-skill" }, h("b", {}, `${f.label}: `), f.value);
          if (l.kind === "bullet") return h("ul", {}, h("li", {}, f.text));
          if (ED_HEADER[l.kind]) return h("div", { class: "p-entry" }, h("div", { class: "p-eh" }, h("b", {}, f.main), h("i", {}, f.detail)),
            b.bullets.length ? h("ul", {}, b.bullets.map((x) => h("li", { class: (x.fields.text || "").length > BULLET_MAX ? "long" : "" }, x.fields.text))) : null);
          return h("div", {}, f.text);
        }))));
  }

  async function runChecks() {
    const seq = ++checkSeq;
    try {
      const res = await api(`/api/resumes/${enc}/check`, { method: "POST", body: { structure: doc }, retries: 0, timeout: 15000 });
      if (seq !== checkSeq) return;
      checks = res; drawMatch(); drawIssues();
    } catch { /* checks are advisory: keep the last result */ }
  }

  // ---------- save / preview / versions ----------
  const conflictEl = h("div", {});
  async function save() {
    if (!isDirty() || saving) return;
    await runChecks();
    const blocking = checks.issues.filter((i) => i.level === "bad");
    if (blocking.length) { toast(blocking[0].msg, "bad"); if (blocking[0].ref) flash(blocking[0].ref); return; }
    saving = true; drawStatus();
    try {
      const res = await api(`/api/resumes/${enc}/save`, { method: "POST", body: { structure: doc, token }, timeout: 180000 });
      applyServer(res);
      store.del(draftKey);
      const bits = ["Saved"];
      if (res.pdf_updated) bits.push("PDF updated");
      else if (!d.base && res.word) bits.push("PDF not updated (is it open in another program?)");
      if (res.pages) bits.push(`${res.pages} page${res.pages > 1 ? "s" : ""}`);
      toast(bits.join(" · "), res.pages > 2 ? "warn" : "ok");
      if (res.pages > 2) toast("The resume is now longer than 2 pages. Consider trimming a bullet or two.", "warn", 7000);
    } catch (e) {
      if (e.status === 409) {
        conflictEl.replaceChildren(h("div", { class: "callout bad", role: "alert" }, h("h3", {}, icon("alert"), "Not saved"), h("p", { class: "small" }, e.message),
          h("div", { class: "row", style: { marginTop: "10px" } }, h("button", { class: "btn sm", onclick: () => { store.set(draftKey, { token, doc, at: Date.now() }); rerender(); } }, icon("refresh"), "Reload (keeps your edits as a draft)"))));
      }
      toast(e.message, "bad", 7000);
    } finally { saving = false; drawStatus(); }
  }
  function applyServer(res) {
    doc = edTag(res.structure); token = doc.token; saved = JSON.stringify(doc);
    past.length = 0; future.length = 0;
    checks = res.checks || checks; versions = res.versions || versions; pages = res.pages ?? pages;
    if (checks.score != null) d.match_after = checks.score;
    conflictEl.replaceChildren();
    drawEditor(); drawMatch(); drawIssues(); drawStatus(); drawPaper(); drawPages();
  }
  const pagesEl = h("span", { class: "badge" });
  function drawPages() { pagesEl.textContent = pages ? `${pages} page${pages > 1 ? "s" : ""}` : "Pages: preview to count"; pagesEl.className = `badge ${pages > 2 ? "warn" : pages ? "ok" : ""}`; }

  async function preview(btn) {
    await busy(btn, async () => {
      const win = window.open("", "_blank");
      win?.document.write("<p style='font:16px system-ui;padding:24px'>Rendering the preview in Word...</p>");
      try {
        const res = await api(`/api/resumes/${enc}/preview`, { method: "POST", body: { structure: doc }, timeout: 180000 });
        pages = res.pages; drawPages();
        if (res.has_pdf) {
          const url = `/api/resumes/${enc}/preview.pdf?t=${Date.now()}`;
          if (win) win.location.href = url; else toast(h("span", {}, "Preview ready: ", h("a", { href: url, target: "_blank", rel: "noopener" }, "open PDF")), "ok", 8000);
        } else { win?.close(); toast(res.note || "Couldn't render a PDF preview.", "warn"); }
      } catch (e) { win?.close(); throw e; }
    });
  }

  function versionsDrawer() {
    const close = () => { scrim.remove(); dr.remove(); document.removeEventListener("keydown", esc); };
    const esc = (e) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", esc);
    const scrim = h("div", { class: "scrim", onclick: close });
    const list = versions.length ? h("div", { class: "stack tight" }, versions.map((v, i) => {
      const b = h("button", { class: "btn sm" }, icon("refresh"), "Restore");
      b.onclick = () => busy(b, async () => {
        if (!confirm(`Restore the version saved ${v.saved}?${isDirty() ? " Your unsaved edits will be dropped." : ""} The current file is kept as a version too.`)) return;
        const res = await api(`/api/resumes/${enc}/restore`, { method: "POST", body: { id: v.id }, timeout: 180000 });
        store.del(draftKey); applyServer(res); close(); toast(`Restored the version from ${v.saved}.`, "ok");
      });
      return h("div", { class: "ed-version", style: { "--i": i } }, icon("clock"), h("div", { class: "grow" }, h("div", { class: "small" }, v.saved), h("div", { class: "tiny muted" }, v.id.includes("before_restore") ? "Kept automatically before a restore" : "Before a save")), b);
    })) : empty("clock", "No earlier versions yet", "Each time you save, the previous file is kept here.");
    const dr = h("aside", { class: "drawer", role: "dialog", "aria-label": "Earlier versions" },
      h("div", { class: "row between", style: { marginBottom: "6px" } }, h("h2", {}, "Earlier versions"), h("button", { class: "icon-btn", "aria-label": "Close", onclick: close }, icon("x"))),
      h("p", { class: "small muted", style: { marginBottom: "16px" } }, "The last 30 versions are kept in a hidden .versions folder next to the resume."), list);
    document.body.append(scrim, dr);
    dr.querySelector("button")?.focus();
  }

  // ---------- page ----------
  const undoBtn = h("button", { type: "button", class: "btn ghost", title: "Undo (Ctrl+Z)", onclick: undo }, icon("undo"), h("span", { class: "btn-label" }, "Undo"));
  const redoBtn = h("button", { type: "button", class: "btn ghost", title: "Redo (Ctrl+Y)", onclick: redo }, icon("redo"), h("span", { class: "btn-label" }, "Redo"));
  const revertBtn = h("button", { type: "button", class: "btn ghost danger", onclick: () => { if (confirm("Throw away all unsaved edits?")) { pushHist(); restoreSnap(saved); store.del(draftKey); } } }, h("span", { class: "btn-label" }, "Discard"));
  const saveBtn = h("button", { type: "button", class: "btn primary", title: "Save (Ctrl+S)" }, icon("check"), h("span", { class: "btn-label" }, "Save"));
  saveBtn.onclick = () => busy(saveBtn, save);
  const previewBtn = h("button", { type: "button", class: "btn", title: "Render a PDF of your unsaved edits in Word" }, icon("eye"), h("span", { class: "btn-label" }, "Preview PDF"));
  previewBtn.onclick = () => preview(previewBtn);
  const cleanBtn = h("button", { type: "button", class: "btn sm", onclick: cleanAll, title: "Tidy spaces, capitalise bullets and make bullet endings consistent" }, icon("spark"), "Clean up formatting");

  const onKey = (e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    const k = e.key.toLowerCase();
    if (k === "s") { e.preventDefault(); saveBtn.click(); }
    const inField = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName || "");
    if (k === "z" && !inField) { e.preventDefault(); e.shiftKey ? redo() : undo(); }
    if (k === "y" && !inField) { e.preventDefault(); redo(); }
  };
  const onLeave = (e) => { if (isDirty()) { store.set(draftKey, { token, doc, at: Date.now() }); e.preventDefault(); e.returnValue = ""; } };
  document.addEventListener("keydown", onKey);
  window.addEventListener("beforeunload", onLeave);
  onCleanup(() => {
    document.removeEventListener("keydown", onKey); window.removeEventListener("beforeunload", onLeave);
    clearTimeout(checkT); clearTimeout(paperT); clearTimeout(typingT);
    clearTimeout(draftT);
    if (isDirty()) { store.set(draftKey, { token, doc, at: Date.now() }); toast("Your unsaved resume edits are kept as a draft.", "info", 3500); }
  });

  // a draft from an earlier visit (or from before a refresh)
  const draftEl = h("div", {});
  const draft = store.get(draftKey);
  if (draft?.doc && JSON.stringify(draft.doc) !== saved) {
    const when = new Date(draft.at || Date.now()).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const stale = draft.token !== token;
    draftEl.append(h("div", { class: `callout ${stale ? "bad" : "warn"} ed-draft`, role: "status" },
      h("h3", {}, icon("clock"), `You have unsaved edits from ${when}`),
      h("p", { class: "small" }, stale ? "The file changed since then (saved again or edited in Word). Restoring puts your draft text on top of the new file; check it before saving." : "Restore them to keep working where you left off."),
      h("div", { class: "row", style: { marginTop: "10px" } },
        h("button", { class: "btn sm primary", onclick: () => { pushHist(); doc = edTag(draft.doc); doc.token = token; drawEditor(); changed({ now: true }); draftEl.replaceChildren(); toast("Draft restored.", "ok", 2000); } }, "Restore draft"),
        h("button", { class: "btn sm ghost", onclick: () => { store.del(draftKey); draftEl.replaceChildren(); } }, "Discard draft"))));
  } else if (draft) store.del(draftKey);

  const openWord = !d.base ? h("button", { class: "btn", title: "Open the .docx in Word", onclick: (e) => busy(e.currentTarget, () => api("/api/open", { method: "POST", body: { folder: key, name: doc.file } })) }, icon("file"), h("span", { class: "btn-label" }, "Open in Word")) : null;
  const versionsBtn = h("button", { class: "btn", onclick: versionsDrawer }, icon("clock"), h("span", { class: "btn-label" }, "Versions"));
  const pdfLink = d.pdf ? h("a", { class: "btn", href: d.pdf, target: "_blank", rel: "noopener", title: "The last saved PDF" }, icon("file"), h("span", { class: "btn-label" }, "Saved PDF")) : null;

  drawEditor(); drawMatch(); drawIssues(); drawStatus(); drawPages(); drawTabs();
  panes.checks.replaceChildren(
    h("div", { class: "card" }, h("div", { class: "row between", style: { marginBottom: "10px" } }, h("h3", {}, "Checks"), cleanBtn), issuesEl),
    h("div", { class: "card" }, h("h3", { style: { marginBottom: "10px" } }, "Outline"), outlineEl));
  drawOutline();
  if (doc.has_tables) toast("This resume uses tables; the editor can't change it. Edit it in Word.", "warn", 8000);

  return h("div", {},
    pageHead(d.base ? "Resume editor · base resume" : "Resume editor", d.title, d.base ? d.sub : d.sub,
      h("a", { class: "btn ghost", href: "#/editor" }, icon("back"), h("span", { class: "btn-label" }, "All resumes")), versionsBtn, pdfLink, openWord),
    draftEl, conflictEl,
    h("div", { class: "split-review ed-split" },
      h("div", { class: "stack" }, h("p", { class: "tiny muted ed-tips" }, "Tips: Enter adds a bullet below, Backspace on an empty bullet deletes it, Alt+Up/Down moves it, drag the dots to reorder, Ctrl+S saves."), editorEl),
      h("div", { class: "stack sticky ed-side" }, h("div", { class: "card ed-statuscard" }, h("div", { class: "row between" }, statusEl, pagesEl)), matchEl, tabs, panes.checks, panes.page)),
    h("div", { class: "actionbar" }, h("div", { class: "grow small muted" }, d.base ? "Saving the base resume changes future tailoring only." : "Saving updates the .docx and re-renders the PDF. The previous file is kept under Versions."),
      undoBtn, redoBtn, revertBtn, previewBtn, saveBtn));
}

// ============ JOB SCOUT ============
const VERDICT = {
  strong: { label: "Strong match", tone: "ok" }, good: { label: "Good match", tone: "info" },
  stretch: { label: "Stretch", tone: "warn" }, skip: { label: "Skip", tone: "bad" },
};

function chipInput(values, placeholder, onChange) {
  const wrap = h("div", { class: "chip-input" });
  const input = h("input", { placeholder, "aria-label": placeholder, onkeydown: (e) => {
    if ((e.key === "Enter" || e.key === ",") && input.value.trim()) { e.preventDefault(); values.push(input.value.trim()); input.value = ""; draw(); onChange(values); }
    if (e.key === "Backspace" && !input.value && values.length) { values.pop(); draw(); onChange(values); }
  }, onblur: () => { if (input.value.trim()) { values.push(input.value.trim()); input.value = ""; draw(); onChange(values); } } });
  function draw() {
    wrap.replaceChildren(...values.map((v, i) => h("span", { class: "chip brand" }, v || "Anywhere",
      h("button", { class: "chip-x", type: "button", "aria-label": `Remove ${v}`, onclick: () => { values.splice(i, 1); draw(); onChange(values); } }, icon("x")))), input);
  }
  draw();
  wrap.addEventListener("click", (e) => { if (e.target === wrap) input.focus(); });
  return wrap;
}

function scoreRing(score, tone) {
  const r = 26, c = 2 * Math.PI * r;
  const el = h("div", { class: `score-ring ${tone}` },
    h("div", { svg: `<svg viewBox="0 0 64 64"><circle class="t" cx="32" cy="32" r="${r}"/><circle class="f" cx="32" cy="32" r="${r}" stroke-dasharray="${c}" stroke-dashoffset="${c}"/></svg>` }),
    h("b", {}, "0"));
  requestAnimationFrame(() => requestAnimationFrame(() => {
    const f = el.querySelector(".f"); if (f) f.style.strokeDashoffset = c * (1 - score / 100);
    countUp(el.querySelector("b"), score, { dur: 1000 });
  }));
  return el;
}

function jobCard(j, i, onChange) {
  const a = j.assessment, r = j.reading, v = VERDICT[a.verdict] || VERDICT.skip;
  const bars = [["Skills (from your KB)", a.parts.skills], ["Experience", a.parts.experience], ["Role fit", a.parts.role],
    ["Location", a.parts.location], ["Legitimacy", a.parts.legitimacy]];
  const tailorBtn = h("button", { class: "btn primary sm", onclick: () => {
    store.set("tailor.form", { jd: j.description || "", company: r.company, role: r.title, url: j.url });
    forget("tailor");
    location.hash = "#/tailor";
    toast(`Job description loaded. Click "Tailor my resume" to start.`, "ok");
  } }, icon("wand"), h("span", { class: "btn-label" }, "Tailor resume"));
  const dismiss = h("button", { class: "btn ghost sm", onclick: () => busy(dismiss, async () => {
    await api(`/api/seen/${j.id}/dismiss`, { method: "POST", body: { dismissed: !j.dismissed } });
    j.dismissed = !j.dismissed; onChange();
  }) }, h("span", { class: "btn-label" }, j.dismissed ? "Undo not interested" : "Not interested"));
  return h("article", { class: `card job-card ${j.dismissed ? "dismissed" : ""}`, style: { "--i": i } },
    h("div", { class: "job-top" },
      scoreRing(a.score, v.tone),
      h("div", { class: "grow stack tight" },
        h("div", { class: "row", style: { gap: "8px" } }, h("span", { class: `badge ${v.tone}` }, v.label),
          r.legitimacy !== "ok" ? h("span", { class: `badge ${r.legitimacy === "suspicious" ? "bad" : "warn"}` }, r.legitimacy) : null,
          r.easy_apply ? h("span", { class: "badge" }, "Easy Apply") : null,
          j.via === "click" ? h("span", { class: "badge", title: "The agent clicked this card" }, icon("cursor"), "clicked") : null),
        h("h3", { class: "job-title" }, r.title),
        h("div", { class: "small muted" }, [r.company, r.location, r.work_mode, r.posted, r.applicants].filter(Boolean).join(" · ")),
        r.summary ? h("p", { class: "small", style: { marginTop: "2px" } }, r.summary) : null)),
    h("div", { class: "job-grid" },
      h("div", { class: "stack tight" }, bars.map(([label, val]) => h("div", { class: "mini-bars" },
        h("div", { class: "lbl" }, h("span", {}, label), h("span", {}, `${Math.round(val * 100)}%`)),
        (() => { const b = h("div", { class: `bar ${val >= 0.7 ? "ok" : ""}` }, h("span")); requestAnimationFrame(() => requestAnimationFrame(() => { b.firstChild.style.width = `${val * 100}%`; })); return b; })()))),
      h("div", { class: "stack tight" },
        a.coverage.matched.length ? h("div", { class: "chips" }, a.coverage.matched.map((s, k) => h("span", { class: "chip ok", style: { "--i": k } }, s))) : null,
        a.coverage.noted.length ? h("div", { class: "chips" }, a.coverage.noted.map((s) => h("span", { class: "chip warn", title: "Only a note in your KB" }, s))) : null,
        a.coverage.missing.length ? h("div", { class: "chips" }, a.coverage.missing.map((m) => h("span", { class: "chip outline-bad", title: m.importance }, m.name, m.importance === "required" ? h("span", { class: "d" }) : null))) : null)),
    h("div", { class: "grid cols-2 keep-1", style: { gap: "12px" } },
      h("ul", { class: "why-list ok" }, a.reasons.map((x) => h("li", {}, x))),
      a.concerns.length ? h("ul", { class: "why-list bad" }, a.concerns.map((x) => h("li", {}, x))) : h("div")),
    h("details", { class: "jd-details" }, h("summary", {}, "Job description & what the agent saw"),
      j.shot ? h("img", { class: "shot", src: j.shot, alt: `Screenshot of ${r.title}`, loading: "lazy" }) : null,
      h("pre", { class: "page-text" }, j.description || "")),
    h("div", { class: "row", style: { justifyContent: "flex-end" } }, dismiss,
      h("a", { class: "btn sm", href: j.url, target: "_blank", rel: "noopener" }, icon("link"), "Open on LinkedIn"), tailorBtn));
}

async function viewScout(alive) {
  const [defaults, past] = await Promise.all([api("/api/scout/defaults"), api("/api/scans")]);
  if (!alive()) return h("div");
  const panel = h("div", {});
  let unsub = null, rendered = 0, lastStatus = null;
  onCleanup(() => unsub?.());

  function route() {
    unsub?.(); unsub = null;
    const w = watcher("scout");
    if (!w) {
      const showId = store.get("scout.show");
      return showId ? drawResults(showId) : drawForm();
    }
    lastStatus = null;
    unsub = w.on(() => {
      const st = w.expired ? "expired" : w.snap?.status || "running";
      if (st === "running" && lastStatus === "running") return updateRunning(w);
      lastStatus = st; drawJob(w);
    });
    drawJob(w);
  }

  function drawForm() {
    const saved = store.get("scout.form", null) || { keywords: defaults.keywords, locations: defaults.locations, days: defaults.days, max_jobs: defaults.max_jobs, include_seen: false };
    if (!saved.recentFirst) { saved.days = 1; saved.recentFirst = true; store.set("scout.form", saved); } // default moved to past 24 h
    const save = () => store.set("scout.form", saved);
    const days = h("div", { class: "seg" }, [[1, "Past 24 h"], [7, "Past week"], [30, "Past month"]].map(([d, l]) =>
      h("button", { type: "button", "aria-pressed": String(saved.days === d), onclick: (e) => {
        saved.days = d; save(); days.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false")); e.currentTarget.setAttribute("aria-pressed", "true"); } }, l)));
    const count = h("b", {}, String(saved.max_jobs));
    const eta = h("span", { class: "hint" });
    const setEta = () => { eta.textContent = `About ${Math.max(1, Math.round((saved.max_jobs * 20) / 60))} min at human pace · uses ${saved.max_jobs + 1}+ of today's page budget`; };
    setEta();
    const slider = h("input", { type: "range", min: 1, max: defaults.max_allowed, value: saved.max_jobs, class: "range", "aria-label": "Jobs to read",
      oninput: (e) => { saved.max_jobs = +e.target.value; count.textContent = saved.max_jobs; setEta(); save(); } });
    const seen = h("label", { class: "switch" }, h("input", { type: "checkbox", checked: saved.include_seen, onchange: (e) => { saved.include_seen = e.target.checked; save(); } }),
      h("span", { class: "track" }), h("span", {}, "Include jobs I've already seen"));
    const go = h("button", { class: "btn primary lg", onclick: () => busy(go, async () => {
      if (!saved.keywords.length) throw new Error("Add at least one search term.");
      const snap = await api("/api/scout/start", { method: "POST", body: { ...saved, locations: saved.locations.length ? saved.locations : [""] }, timeout: 40000 });
      store.del("scout.show"); rendered = 0; startWatch("scout", snap); route();
    }) }, icon("radar"), h("span", { class: "btn-label" }, "Start scouting"));

    panel.replaceChildren(h("div", { class: "split-review" },
      h("div", { class: "card pad-lg stack", style: { gap: "18px" } },
        h("div", { class: "field" }, h("label", {}, "Search for"), chipInput(saved.keywords, "Add a role and press Enter", save)),
        h("div", { class: "field" }, h("label", {}, "Locations"), chipInput(saved.locations, "Add a city (empty = anywhere)", save)),
        h("div", { class: "field" }, h("label", {}, "Posted"), days),
        h("div", { class: "field" }, h("label", {}, "Jobs to read: ", count), slider, eta),
        seen,
        h("div", { class: "row between" }, h("span", { class: "hint" }, "Chrome must be open and signed in (LinkedIn screen)."), go)),
      h("aside", { class: "card stack sticky" },
        h("h2", {}, "What the agent does"),
        h("ol", { class: "stack tight small", style: { paddingLeft: "18px", margin: 0 } },
          h("li", {}, "Opens your LinkedIn job search in its Chrome window."),
          h("li", {}, "Moves its cursor to each job card and clicks it, then expands “… more” to read the full post."),
          h("li", {}, "Gemini extracts skills, years and company signals, and judges role fit and legitimacy."),
          h("li", {}, "Code scores every job against your knowledge base: real evidence only.")),
        h("div", { class: "callout" }, h("p", { class: "small" }, h("b", {}, "Never clicks "), "Apply, Easy Apply, Save, Message, Connect or Follow. A guard checks the exact element under the cursor before every click.")),
        past.length ? h("div", { class: "stack tight" }, h("h3", {}, "Previous scans"),
          h("div", { class: "list" }, past.slice(0, 6).map((s) => h("button", { class: "past-scan", onclick: () => { store.set("scout.show", s.id); route(); } },
            h("span", { class: "grow" }, h("b", {}, (s.queries || []).map((q) => q.keywords).filter((x, i, a) => a.indexOf(x) === i).join(", ") || "Scan"),
              h("span", { class: "tiny muted", style: { display: "block" } }, fmtScanDate(s.started))),
            h("span", { class: "chip ok" }, `${s.strong + s.good} good+`), h("span", { class: "tiny muted" }, `${s.count} jobs`))))) : null)));
  }

  let runEls = null;
  function drawRunning(w) {
    const shot = h("img", { class: "agent-shot", alt: "What the agent sees", hidden: true });
    const shotEmpty = h("div", { class: "agent-shot-empty" }, h("div", { class: "orb" }), h("span", { class: "small muted" }, "Waiting for the first page..."));
    const action = h("div", { class: "agent-action" });
    const bar = h("div", { class: "bar" }, h("span"));
    const counter = h("span", { class: "small muted" });
    const feed = h("div", { class: "feed" });
    const results = h("div", { class: "stack tight" });
    const stop = h("button", { class: "btn danger sm", onclick: () => busy(stop, async () => { await api(`/api/jobs/${w.id}/cancel`, { method: "POST" }); toast("Stopping after the current job.", "warn"); }) }, icon("stop"), h("span", { class: "btn-label" }, "Stop"));
    runEls = { shot, shotEmpty, action, bar, counter, feed, results, rendered: 0 };
    panel.replaceChildren(h("div", { class: "scout-live" },
      h("div", { class: "card stack" },
        h("div", { class: "row between" }, h("div", { class: "row" }, h("span", { class: "live-dot" }), h("h2", {}, "Agent view")), stop),
        h("div", { class: "agent-frame" }, shot, shotEmpty, action),
        h("div", { class: "stack tight" }, h("div", { class: "row between" }, counter), bar)),
      h("div", { class: "stack", style: { gap: "16px" } },
        h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Judged so far")), results),
        h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Activity")), feed))));
    updateRunning(w);
  }
  function updateRunning(w) {
    if (!runEls || !panel.contains(runEls.feed)) return drawRunning(w);
    const prog = w.events.filter((e) => e.type === "progress");
    for (const e of prog.slice(runEls.rendered)) {
      const warn = e.level === "warn", ok = e.level === "ok";
      runEls.feed.append(h("div", { class: `ev ${warn ? "warn" : ok ? "ok" : ""}` }, h("time", {}, new Date(e.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })),
        h("span", { class: "ic" }, icon(warn ? "alert" : ok ? "check" : e.stage === "open_job" ? "cursor" : "spark")), h("span", {}, e.message)));
      if (e.shot) {
        const src = e.shot + "?t=" + e.seq;
        const img = runEls.shot;
        img.onload = () => { img.hidden = false; runEls.shotEmpty.hidden = true; img.classList.remove("swap"); void img.offsetWidth; img.classList.add("swap"); };
        img.src = src;
      }
      if (e.stage === "assessed") {
        const v = VERDICT[e.verdict] || VERDICT.skip;
        runEls.results.prepend(h("div", { class: "mini-result" }, h("span", { class: `badge ${v.tone}` }, v.label),
          h("span", { class: "grow small" }, h("b", {}, e.title), " · ", e.company), h("b", { class: "mono" }, Math.round(e.score))));
      }
    }
    runEls.rendered = prog.length;
    runEls.feed.scrollTop = runEls.feed.scrollHeight;
    const last = prog[prog.length - 1];
    const open = [...prog].reverse().find((e) => e.stage === "open_job");
    runEls.action.replaceChildren(icon(last?.stage === "open_job" ? "cursor" : "spark"), h("span", {}, last?.message || "Starting Chrome..."));
    if (open) { runEls.counter.textContent = `Job ${open.n} of ${open.total}`; runEls.bar.firstChild.style.width = `${(100 * (open.n - 1)) / open.total}%`; }
    else runEls.counter.textContent = "Searching...";
  }

  function drawJob(w) {
    if (w.expired) { toast(w.expired, "warn"); forget("scout"); return drawForm(); }
    const s = w.snap;
    if (!s || s.status === "running") { if (!runEls || !panel.contains(runEls.feed)) runEls = null; return runEls ? updateRunning(w) : drawRunning(w); }
    if (s.status === "error") { forget("scout"); toast(s.error, "bad", 8000); return drawForm(); }
    if (s.status === "done") {
      const id = s.result?.scan_id || s.meta?.scan_id;
      forget("scout");
      if (s.result?.stop_reason) toast(s.result.stop_reason, "warn", 8000);
      store.set("scout.show", id);
      return drawResults(id);
    }
  }

  async function drawResults(id) {
    panel.replaceChildren(skeletonPage());
    let data;
    try { data = await api(`/api/scans/${id}`); } catch (e) { store.del("scout.show"); toast(e.message, "warn"); return drawForm(); }
    let filter = store.get("scout.filter", "all");
    const list = h("div", { class: "stack", style: { gap: "16px" } });
    const counts = data.jobs.reduce((acc, j) => (acc[j.assessment.verdict] = (acc[j.assessment.verdict] || 0) + 1, acc), {});
    const seg = h("div", { class: "seg" });
    const drawSeg = () => seg.replaceChildren(...[["all", "All", data.jobs.length], ...Object.entries(VERDICT).map(([k, v]) => [k, v.label, counts[k] || 0])]
      .map(([k, label, n]) => h("button", { type: "button", "aria-pressed": String(filter === k), onclick: () => { filter = k; store.set("scout.filter", k); drawSeg(); drawList(); } }, label, h("span", { class: "n" }, n))));
    const drawList = () => {
      const jobsShown = data.jobs.filter((j) => filter === "all" || j.assessment.verdict === filter);
      list.replaceChildren(...(jobsShown.length ? jobsShown.map((j, i) => jobCard(j, i, drawList)) : [h("div", { class: "card" }, empty("radar", "Nothing here", "No jobs with this verdict in this scan."))]));
    };
    drawSeg(); drawList();
    const again = h("button", { class: "btn primary", onclick: () => { store.del("scout.show"); drawForm(); } }, icon("radar"), h("span", { class: "btn-label" }, "New scan"));
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card pad-lg hero" }, h("div", { class: "row between", style: { gap: "20px" } },
        h("div", { class: "stack tight" }, h("div", { class: "eyebrow" }, `Scan · ${fmtScanDate(data.started)}`),
          h("h2", { style: { fontSize: "1.4rem" } }, `${data.jobs.length} jobs judged`),
          h("p", { class: "muted small" }, (data.queries || []).map((q) => q.keywords + (q.location ? ` in ${q.location}` : "")).join(" · ")),
          data.failed?.length ? h("p", { class: "small", style: { color: "var(--warn)" } }, `${data.failed.length} couldn't be read`) : null,
          data.skipped_seen ? h("p", { class: "tiny muted" }, `${data.skipped_seen} already-seen jobs skipped`) : null),
        h("div", { class: "row" }, Object.entries(VERDICT).map(([k, v], i) => h("div", { class: `verdict-tile ${v.tone}`, style: { "--i": i } }, h("b", {}, counts[k] || 0), h("span", {}, v.label)))),
        again)),
      seg, list));
  }

  route();
  return h("div", {}, svgDefs(),
    pageHead("Agentic search", "Job Scout", "The agent browses LinkedIn jobs with its cursor, reads each post in full, and judges it against your knowledge base."),
    panel);
}
const fmtScanDate = (s) => {
  const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})/.exec(s || "");
  return m ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5]).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : s || "";
};

// ============ AUTOPILOT (full pipeline) ============
const PHASES = [["scout", "Scout jobs"], ["pick", "You pick"], ["tailor", "Tailor + you approve"], ["outreach", "Outreach"], ["done", "Summary"]];

async function viewAutopilot(alive) {
  const [defaults, runs, li] = await Promise.all([api("/api/scout/defaults"), api("/api/runs"), api("/api/linkedin/status", { timeout: 35000 })]);
  if (!alive()) return h("div");
  const panel = h("div", {});
  let unsub = null, lastKey = null, runEls = null;
  onCleanup(() => unsub?.());

  function route() {
    unsub?.(); unsub = null;
    const w = watcher("pipeline");
    if (!w) { const id = store.get("pipeline.show"); return id ? drawSummary(id) : drawSetup(); }
    lastKey = null;
    unsub = w.on(() => {
      const s = w.snap;
      const key = w.expired ? "expired" : `${s?.status}:${s?.interrupt?.kind || ""}:${s?.interrupt?.n || ""}:${s?.interrupt?.data?.score_after ?? ""}`;
      if (key === lastKey && s?.status === "running") return updateRunning(w);
      lastKey = key; drawJob(w);
    });
    drawJob(w);
  }

  function phaseOf(w) {
    let ph = "scout";
    for (const e of w.events) if (e.type === "progress" && e.phase) ph = e.phase;
    const k = w.snap?.interrupt?.kind;
    if (k === "pick") ph = "pick";
    if (k === "review_resume") ph = "tailor";
    return ph;
  }
  function phaseBar(w) {
    const cur = PHASES.findIndex(([k]) => k === phaseOf(w));
    return h("div", { class: "steps" }, PHASES.map(([, label], i) => h("div", { class: `step ${i < cur ? "done" : i === cur ? "active" : ""}` },
      h("div", { class: "bubble" }, i < cur ? icon("check") : String(i + 1)), h("div", { class: "lbl" }, label))));
  }

  function drawSetup() {
    const saved = store.get("pipeline.form", null) || { keywords: defaults.keywords, locations: defaults.locations, days: defaults.days ?? 1, max_jobs: 10,
      include_seen: false, tailor: true, outreach: true, expected_picks: 3 };
    if (!saved.recentFirst) { saved.days = 1; saved.recentFirst = true; store.set("pipeline.form", saved); } // default moved to past 24 h
    const save = () => { store.set("pipeline.form", saved); budget(); };
    const left = li.usage ? li.usage.cap - li.usage.pages : 0;
    const est = h("div", { class: "budget" });
    const budget = () => {
      const need = saved.keywords.length * Math.max(1, saved.locations.length) + saved.max_jobs + (saved.outreach ? saved.expected_picks * 3 : 0);
      est.replaceChildren(h("div", { class: "row between small" }, h("span", {}, "LinkedIn pages this run will use (about)"), h("b", { class: need > left ? "over" : "" }, `${need} of ${left} left today`)),
        h("div", { class: "bar" }, h("span", { style: { width: `${Math.min(100, (100 * need) / Math.max(1, left))}%`, background: need > left ? "var(--bad)" : "" } })),
        h("span", { class: "hint" }, `About ${Math.round((saved.max_jobs * 20 + saved.expected_picks * (saved.tailor ? 120 : 0) + saved.expected_picks * (saved.outreach ? 80 : 0)) / 60)} min of agent time, plus your reviews.`));
    };
    const toggle = (key, label, sub) => h("label", { class: "switch", style: { alignItems: "flex-start" } },
      h("input", { type: "checkbox", checked: saved[key], onchange: (e) => { saved[key] = e.target.checked; save(); } }), h("span", { class: "track" }),
      h("span", {}, h("b", { style: { color: "var(--ink)" } }, label), h("br"), h("span", { class: "tiny" }, sub)));
    const days = h("div", { class: "seg" }, [[1, "Past 24 h"], [7, "Past week"], [30, "Past month"]].map(([d, l]) =>
      h("button", { type: "button", "aria-pressed": String(saved.days === d), onclick: (e) => {
        saved.days = d; save(); days.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false")); e.currentTarget.setAttribute("aria-pressed", "true"); } }, l)));
    const count = h("b", {}, String(saved.max_jobs));
    const slider = h("input", { type: "range", class: "range", min: 1, max: defaults.max_allowed, value: saved.max_jobs, "aria-label": "Jobs to read",
      oninput: (e) => { saved.max_jobs = +e.target.value; count.textContent = saved.max_jobs; save(); } });
    const go = h("button", { class: "btn primary lg", onclick: () => busy(go, async () => {
      if (!saved.keywords.length) throw new Error("Add at least one search term.");
      const snap = await api("/api/pipeline/start", { method: "POST", body: { ...saved, locations: saved.locations.length ? saved.locations : [""] }, timeout: 40000 });
      store.del("pipeline.show"); startWatch("pipeline", snap); route();
    }) }, icon("play"), h("span", { class: "btn-label" }, "Start autopilot"));
    budget();
    panel.replaceChildren(
      li.state !== "signed_in" ? h("div", { class: "callout warn", style: { marginBottom: "16px" } }, h("h3", {}, icon("lock"), "LinkedIn isn't connected"),
        h("p", { class: "small" }, "Open the ", h("a", { href: "#/linkedin" }, "LinkedIn screen"), ", open Chrome and sign in first.")) : null,
      h("div", { class: "split-review" },
        h("div", { class: "card pad-lg stack", style: { gap: "18px" } },
          h("div", { class: "field" }, h("label", {}, "Search for"), chipInput(saved.keywords, "Add a role and press Enter", save)),
          h("div", { class: "field" }, h("label", {}, "Locations"), chipInput(saved.locations, "Add a city (empty = anywhere)", save)),
          h("div", { class: "field" }, h("label", {}, "Posted"), days),
          h("div", { class: "field" }, h("label", {}, "Jobs to read: ", count), slider),
          h("div", { class: "grid cols-2 keep-1" },
            toggle("tailor", "Tailor a resume for each job you pick", "You approve every resume before it's saved"),
            toggle("outreach", "Find people and draft messages", "About 3 pages per job; you send the messages")),
          est,
          h("div", { class: "row between" }, h("span", { class: "hint" }, "The run pauses for you twice: to pick jobs, and to approve each resume."), go)),
        h("aside", { class: "card stack sticky" },
          h("h2", {}, "One run, start to finish"),
          h("ol", { class: "timeline-mini" },
            h("li", {}, h("b", {}, "Scout. "), "The agent reads new jobs with its cursor and judges each against your knowledge base."),
            h("li", { class: "you" }, h("b", {}, "You pick. "), "Strong and good matches are pre-selected; change anything."),
            h("li", {}, h("b", {}, "Tailor. "), "A truthful resume per job, fact-checked against your knowledge base."),
            h("li", { class: "you" }, h("b", {}, "You approve. "), "Approve, ask for changes, or skip each resume."),
            h("li", {}, h("b", {}, "Outreach. "), "People to contact and drafted messages for each saved resume."),
            h("li", {}, h("b", {}, "Summary. "), "Where to apply and who to message. You do the applying and sending.")),
          runs.length ? h("div", { class: "stack tight" }, h("h3", {}, "Previous runs"), h("div", { class: "list" }, runs.slice(0, 6).map((r) =>
            h("button", { class: "past-scan", onclick: () => { store.set("pipeline.show", r.id); route(); } },
              h("span", { class: "grow" }, h("b", {}, fmtScanDate(r.id)), h("span", { class: "tiny muted", style: { display: "block" } }, `${r.judged} jobs judged`)),
              h("span", { class: "chip ok" }, `${r.resumes} resumes`), h("span", { class: "chip brand" }, `${r.people} people`))))) : null)));
  }

  function drawRunning(w) {
    const shot = h("img", { class: "agent-shot", alt: "What the agent sees", hidden: true });
    const shotEmpty = h("div", { class: "agent-shot-empty" }, h("div", { class: "orb" }), h("span", { class: "small muted" }, "Starting..."));
    const action = h("div", { class: "agent-action" });
    const feed = h("div", { class: "feed" });
    const bar = h("div", {});
    const stop = h("button", { class: "btn danger sm", onclick: () => busy(stop, async () => { await api(`/api/jobs/${w.id}/cancel`, { method: "POST" }); toast("Stopping after the current step.", "warn"); }) },
      icon("stop"), h("span", { class: "btn-label" }, "Stop"));
    runEls = { shot, shotEmpty, action, feed, bar, rendered: 0 };
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card" }, bar),
      h("div", { class: "scout-live" },
        h("div", { class: "card stack" }, h("div", { class: "row between" }, h("div", { class: "row" }, h("span", { class: "live-dot" }), h("h2", {}, "Agent view")), stop),
          h("div", { class: "agent-frame" }, shot, shotEmpty, action)),
        h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Activity")), feed))));
    updateRunning(w);
  }
  function updateRunning(w) {
    if (!runEls || !panel.contains(runEls.feed)) return drawRunning(w);
    runEls.bar.replaceChildren(phaseBar(w));
    const prog = w.events.filter((e) => e.type === "progress");
    for (const e of prog.slice(runEls.rendered)) {
      const warn = e.level === "warn", ok = e.level === "ok", phase = e.stage === "phase" || e.stage === "job";
      runEls.feed.append(h("div", { class: `ev ${warn ? "warn" : ok ? "ok" : ""} ${phase ? "phase" : ""}` },
        h("time", {}, new Date(e.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })),
        h("span", { class: "ic" }, icon(warn ? "alert" : ok ? "check" : phase ? "play" : "spark")), h("span", {}, e.message)));
      if (e.shot) {
        const img = runEls.shot;
        img.onload = () => { img.hidden = false; runEls.shotEmpty.hidden = true; img.classList.remove("swap"); void img.offsetWidth; img.classList.add("swap"); };
        img.src = e.shot + "?t=" + e.seq;
      }
    }
    runEls.rendered = prog.length;
    runEls.feed.scrollTop = runEls.feed.scrollHeight;
    const last = prog[prog.length - 1];
    runEls.action.replaceChildren(icon("spark"), h("span", {}, last?.message || "Starting..."));
  }

  function drawPick(w, intr) {
    const chosen = new Set(intr.jobs.filter((j) => ["strong", "good"].includes(j.verdict)).map((j) => j.id));
    const cont = h("button", { class: "btn primary", onclick: () => busy(cont, async () => {
      if (!chosen.size) throw new Error("Pick at least one job, or choose Stop.");
      await w.resume(JSON.stringify({ action: "pick", ids: [...chosen] }));
    }) }, h("span", { class: "btn-label" }, "Continue"));
    const label = () => { cont.querySelector(".btn-label").textContent = `Continue with ${chosen.size} job${chosen.size === 1 ? "" : "s"}`;
      const need = chosen.size * (intr.pages_per_job || 0); note.textContent = need ? `Outreach will use about ${need} of your ${intr.pages_left} pages left today.` : ""; };
    const note = h("span", { class: "hint" });
    const stop = h("button", { class: "btn ghost danger", onclick: () => busy(stop, () => w.resume(JSON.stringify({ action: "stop" }))) }, h("span", { class: "btn-label" }, "Stop here"));
    const rows = intr.jobs.map((j, i) => {
      const v = VERDICT[j.verdict] || VERDICT.skip;
      const cb = h("input", { type: "checkbox", checked: chosen.has(j.id), onchange: (e) => { e.target.checked ? chosen.add(j.id) : chosen.delete(j.id); row.classList.toggle("done", e.target.checked); label(); } });
      const row = h("label", { class: `pick-row ${chosen.has(j.id) ? "done" : ""}`, style: { "--i": i } }, cb, h("span", { class: "check-box" }, icon("check")),
        scoreRing(j.score, v.tone),
        h("div", { class: "grow stack tight" },
          h("div", { class: "row", style: { gap: "8px" } }, h("span", { class: `badge ${v.tone}` }, v.label), h("b", {}, j.title)),
          h("span", { class: "small muted" }, [j.company, j.location].filter(Boolean).join(" · ")),
          h("span", { class: "tiny" }, (j.reasons || []).slice(0, 2).join(" · ")),
          (j.concerns || []).length ? h("span", { class: "tiny", style: { color: "var(--bad)" } }, j.concerns.slice(0, 2).join(" · ")) : null),
        h("a", { class: "icon-btn", href: j.url, target: "_blank", rel: "noopener", title: "Open on LinkedIn", onclick: (e) => e.stopPropagation() }, icon("link")));
      return row;
    });
    label();
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card" }, phaseBar(w)),
      h("div", { class: "card stack" },
        h("div", { class: "card-head" }, h("div", {}, h("div", { class: "eyebrow" }, "Checkpoint 1"), h("h2", {}, `${intr.jobs.length} jobs judged. Which ones do you want to pursue?`),
          h("p", {}, "Strong and good matches are pre-selected. Each picked job gets a tailored resume for you to approve."))),
        h("div", { class: "stack tight" }, rows),
        h("div", { class: "actionbar" }, h("div", { class: "grow" }, note), stop, cont))));
  }

  function drawReview(w, intr) {
    const d = intr.data;
    const delta = Math.round((d.score_after - d.score_before) * 10) / 10;
    const fb = h("textarea", { class: "textarea", placeholder: "What should change? e.g. 'keep the NER project', 'mention Guardian Chatbot'", style: { minHeight: "80px" } });
    const fbWrap = h("div", { class: "stack tight", hidden: true }, fb, h("div", { class: "row", style: { justifyContent: "flex-end" } },
      (() => { const b = h("button", { class: "btn primary sm", onclick: () => busy(b, async () => {
        if (!fb.value.trim()) { fb.classList.add("invalid"); throw new Error("Describe what should change."); }
        await w.resume(JSON.stringify({ action: "feedback", text: fb.value.trim() }));
      }) }, h("span", { class: "btn-label" }, "Re-plan with this")); return b; })()));
    const approve = h("button", { class: "btn ok", onclick: () => busy(approve, () => w.resume(JSON.stringify({ action: "approve" }))) }, icon("check"), h("span", { class: "btn-label" }, "Approve & continue"));
    const skip = h("button", { class: "btn", onclick: () => busy(skip, () => w.resume(JSON.stringify({ action: "skip" }))) }, h("span", { class: "btn-label" }, "Skip this job"));
    const stop = h("button", { class: "btn ghost danger", onclick: () => busy(stop, async () => { if (confirm("Stop the run? Resumes already approved stay saved.")) await w.resume(JSON.stringify({ action: "stop" })); }) }, h("span", { class: "btn-label" }, "Stop"));
    const changes = h("button", { class: "btn", onclick: () => { fbWrap.hidden = false; fb.focus(); } }, "Request changes");
    const newly = (d.terms || []).filter((t) => !t.before && t.after);
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card" }, phaseBar(w)),
      h("div", { class: "card pad-lg hero" }, h("div", { class: "row between", style: { gap: "20px" } },
        h("div", { class: "stack tight grow" }, h("div", { class: "eyebrow" }, `Checkpoint 2 · resume ${intr.n} of ${intr.total}`),
          h("h1", {}, d.role), h("div", { class: "row muted" }, h("b", { style: { color: "var(--ink)" } }, d.company), d.location ? h("span", {}, "· " + d.location) : null),
          h("div", { class: "row" }, h("span", { class: "badge brand" }, `${d.edits.length} edits`),
            d.pages ? h("span", { class: "badge ok" }, `${d.pages} pages`) : null,
            d.has_pdf ? h("a", { class: "btn sm ghost", href: `/api/pipeline/${w.id}/draft.pdf`, target: "_blank", rel: "noopener" }, icon("eye"), "Preview PDF") : null),
          newly.length ? h("div", { class: "chips" }, newly.map((t, i) => h("span", { class: "chip ok new", style: { "--i": i } }, t.term))) : null),
        h("div", { class: "stack tight", style: { alignItems: "center" } }, gauge(d.score_before, d.score_after),
          h("span", { class: `delta ${delta < 0 ? "neg" : ""}` }, `${delta >= 0 ? "+" : ""}${delta} pts keyword match`)))),
      (d.unbacked || []).length ? h("div", { class: "callout warn" }, h("h3", {}, icon("alert"), "Still on the resume without evidence"),
        h("div", { class: "chips" }, d.unbacked.map((x) => h("span", { class: "chip outline-bad" }, x)))) : null,
      h("div", { class: "stack" }, d.edits.map(diffCard)),
      h("div", { class: "actionbar" }, h("div", { class: "grow small muted" }, "Approving saves the .docx and .pdf, then drafts outreach."), stop, skip, changes, approve),
      fbWrap));
  }

  function drawJob(w) {
    if (w.expired) { toast(w.expired, "warn"); forget("pipeline"); return drawSetup(); }
    const s = w.snap;
    if (!s || s.status === "running") { if (runEls && !panel.contains(runEls.feed)) runEls = null; return runEls ? updateRunning(w) : drawRunning(w); }
    runEls = null;
    if (s.status === "waiting" && s.interrupt?.kind === "pick") return drawPick(w, s.interrupt);
    if (s.status === "waiting" && s.interrupt?.kind === "review_resume") return drawReview(w, s.interrupt);
    forget("pipeline");
    if (s.status === "error") { toast(s.error, "bad", 9000); return drawSetup(); }
    store.set("pipeline.show", s.result?.run_id || s.meta?.run_id);
    return drawSummary(s.result?.run_id || s.meta?.run_id);
  }

  async function drawSummary(id) {
    panel.replaceChildren(skeletonPage());
    let r;
    try { r = await api(`/api/runs/${id}`); } catch (e) { store.del("pipeline.show"); toast(e.message, "warn"); return drawSetup(); }
    const resumes = r.jobs.filter((j) => j.resume), people = r.jobs.reduce((a, j) => a + (j.contacts || 0), 0);
    const again = h("button", { class: "btn primary", onclick: () => { store.del("pipeline.show"); drawSetup(); } }, icon("play"), h("span", { class: "btn-label" }, "New run"));
    const todo = r.jobs.map((j, i) => {
      const f = j.resume ? encodeURIComponent(j.resume) : null;
      const pdf = (j.files || []).find((x) => x.endsWith(".pdf"));
      return h("article", { class: "card todo-card", style: { "--i": i } },
        h("div", { class: "row between", style: { alignItems: "flex-start" } },
          h("div", { class: "stack tight" }, h("h3", {}, j.title || "Job"), h("span", { class: "small muted" }, j.company || "")),
          j.resume ? h("span", { class: "badge ok" }, "Resume saved") : j.skipped ? h("span", { class: "badge" }, "Skipped") : h("span", { class: "badge warn" }, "Not done")),
        j.tailor_error ? h("p", { class: "small", style: { color: "var(--bad)" } }, `Tailoring failed: ${j.tailor_error}`) : null,
        j.outreach_error ? h("p", { class: "small", style: { color: "var(--bad)" } }, `Outreach failed: ${j.outreach_error}`) : null,
        j.score ? h("span", { class: "metric" }, `match ${j.score[0]}% → ${j.score[1]}%`) : null,
        h("ol", { class: "todo-steps small" },
          j.resume ? h("li", {}, "Check the resume: ", pdf ? h("a", { href: `/api/files/${f}/${encodeURIComponent(pdf)}`, target: "_blank", rel: "noopener" }, "open PDF") : "in applications/", " or ", h("a", { href: `#/editor/${f}` }, "edit it"), ".") : null,
          j.resume && j.url ? h("li", {}, "Apply on ", h("a", { href: j.url, target: "_blank", rel: "noopener" }, "LinkedIn"), ", then mark it applied in ", h("a", { href: "#/applications" }, "Applications"), ".") : null,
          j.outreach ? h("li", {}, `Send connection notes to ${j.contacts} people: `, h("a", { href: "#/outreach", onclick: () => store.set("outreach.show", j.outreach) }, "open messages"), ".") : null));
    });
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      h("div", { class: "card pad-lg hero" }, h("div", { class: "row between", style: { gap: "20px" } },
        h("div", { class: "stack tight" }, h("div", { class: "eyebrow" }, `Autopilot run · ${fmtScanDate(r.id)}`), h("h2", { style: { fontSize: "1.4rem" } }, r.stopped ? "Run stopped" : "Run complete"),
          h("p", { class: "small muted" }, "The agent did the reading and drafting. Applying and sending is up to you.")),
        h("div", { class: "row" }, [[r.jobs_judged, "jobs judged", "brand"], [resumes.length, "resumes saved", "ok"], [people, "people to message", "warn"]]
          .map(([n, l, tone], i) => h("div", { class: `verdict-tile ${tone}`, style: { "--i": i } }, h("b", {}, n), h("span", {}, l)))),
        again)),
      r.jobs.length ? h("div", { class: "grid cols-2 keep-1" }, todo) : h("div", { class: "card" }, empty("radar", "No jobs pursued", "Nothing was picked in this run.",
        r.scan_id ? h("a", { class: "btn sm", href: "#/scout", onclick: () => store.set("scout.show", r.scan_id) }, "See the judged jobs") : null))));
  }

  route();
  return h("div", {}, svgDefs(), pageHead("Step 7", "Autopilot", "Scout, tailor and outreach in one run. It pauses for you to pick jobs and approve every resume."), panel);
}

// ============ OUTREACH ============
const KIND = { hiring_team: ["Hiring team", "ok"], hiring_manager: ["Team lead", "brand"], recruiter: ["Recruiter", "warn"],
  peer: ["Engineer", ""], other: ["Works there", ""] };
const O_STATUS = { to_send: "To send", sent: "Sent", accepted: "Accepted", replied: "Replied", no_reply: "No reply", skip: "Skip" };
const initials = (n) => (n || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");

async function viewOutreach(alive) {
  const [targets, history] = await Promise.all([api("/api/outreach/targets"), api("/api/outreach")]);
  if (!alive()) return h("div");
  const panel = h("div", {});
  let unsub = null, lastStatus = null, runEls = null;
  onCleanup(() => unsub?.());

  function route() {
    unsub?.(); unsub = null;
    const w = watcher("outreach");
    if (!w) { const id = store.get("outreach.show"); return id ? drawResult(id) : drawPick(); }
    lastStatus = null;
    unsub = w.on(() => {
      const st = w.expired ? "expired" : w.snap?.status || "running";
      if (st === "running" && lastStatus === "running") return updateRunning(w);
      lastStatus = st; drawJob(w);
    });
    drawJob(w);
  }

  async function start(btn, body) {
    await busy(btn, async () => {
      const snap = await api("/api/outreach/start", { method: "POST", body, timeout: 40000 });
      store.del("outreach.show"); startWatch("outreach", snap); route();
    });
  }

  function personCard() {
    const f = store.get("outreach.person", null) || { urls: "", purpose: "referral", job: "", note: "" };
    const keep = () => store.set("outreach.person", f);
    const urls = h("textarea", { class: "input", rows: 3, placeholder: "https://www.linkedin.com/in/name/\nOne link per line, up to 5",
      "aria-label": "LinkedIn profile links", oninput: (e) => { f.urls = e.target.value; keep(); cost(); } }, f.urls);
    const purposes = [["referral", "Referral"], ["job_inquiry", "Role / team"], ["alumni", "Alumni"], ["networking", "Networking"], ["advice", "Advice"]];
    const purpose = h("div", { class: "seg wrap" }, purposes.map(([k, l]) => h("button", { type: "button", "aria-pressed": String(f.purpose === k),
      onclick: (e) => { f.purpose = k; keep(); purpose.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false")); e.currentTarget.setAttribute("aria-pressed", "true"); } }, l)));
    const job = h("select", { class: "input", "aria-label": "Job (optional)", onchange: (e) => { f.job = e.target.value; keep(); } },
      h("option", { value: "" }, "No specific job"),
      targets.map((t, i) => h("option", { value: String(i), ...(f.job === String(i) ? { selected: true } : {}) }, `${t.role} at ${t.company}`)));
    const note = h("input", { class: "input", placeholder: "Optional: anything to mention (e.g. 'I applied last week')", value: f.note,
      "aria-label": "Note for the drafts", oninput: (e) => { f.note = e.target.value; keep(); } });
    const hint = h("span", { class: "hint" });
    const list = () => f.urls.split(/[\s,]+/).map((u) => u.trim()).filter(Boolean);
    const cost = () => { const n = list().length; hint.textContent = n ? `${n} ${n === 1 ? "person" : "people"} · about ${n * 3} LinkedIn pages` : "Reads each profile plus their full Experience and Education pages."; };
    cost();
    const go = h("button", { class: "btn primary", onclick: () => busy(go, async () => {
      const u = list();
      if (!u.length) { urls.classList.add("invalid"); throw new Error("Paste at least one LinkedIn profile link."); }
      if (u.length > 5) throw new Error("Up to 5 people per run.");
      const t = f.job !== "" ? targets[+f.job] : null;
      const body = { urls: u, purpose: f.purpose, note: f.note.trim(),
        ...(t ? { company: t.company, role: t.role, job_id: t.job_id, url: t.url, description: t.description || "" } : {}) };
      const snap = await api("/api/outreach/person/start", { method: "POST", body, timeout: 40000 });
      store.del("outreach.show"); startWatch("outreach", snap); route();
    }) }, icon("user"), h("span", { class: "btn-label" }, "Read profiles & draft"));
    return h("div", { class: "card stack" },
      h("div", { class: "card-head" }, h("div", {}, h("h2", {}, "Message a person"),
        h("p", {}, "Paste profile links. The agent reads their career, education and experience, finds real common ground, and drafts a note for each."))),
      h("div", { class: "field" }, h("label", {}, "Profile links"), urls),
      h("div", { class: "field" }, h("label", {}, "Why you're reaching out"), purpose),
      h("div", { class: "grid cols-2 keep-1" }, h("div", { class: "field" }, h("label", {}, "For a job (optional)"), job),
        h("div", { class: "field" }, h("label", {}, "Note (optional)"), note)),
      h("div", { class: "row between" }, hint, go));
  }

  function drawPick() {
    const company = h("input", { class: "input", placeholder: "Company", "aria-label": "Company" });
    const role = h("input", { class: "input", placeholder: "Role", "aria-label": "Role" });
    const manual = h("button", { class: "btn", onclick: () => {
      if (company.value.trim().length < 2 || role.value.trim().length < 2) { toast("Enter a company and a role.", "warn"); return; }
      start(manual, { company: company.value.trim(), role: role.value.trim() });
    } }, h("span", { class: "btn-label" }, "Find people"));
    panel.replaceChildren(h("div", { class: "split-review" },
      h("div", { class: "stack", style: { gap: "16px" } }, personCard(),
      h("div", { class: "card stack" },
        h("div", { class: "card-head" }, h("div", {}, h("h2", {}, "Or pick a job"), h("p", {}, "From your Job Scout results and applications. Best matches first."))),
        targets.length ? h("div", { class: "list" }, targets.map((t, i) => {
          const b = h("button", { class: "btn primary sm", onclick: () => start(b, { company: t.company, role: t.role, job_id: t.job_id, url: t.url, description: t.description || "" }) },
            icon("send"), h("span", { class: "btn-label" }, "Find people"));
          const v = VERDICT[t.verdict];
          return h("div", { class: "item", style: { animation: "rise .35s var(--ease) both", animationDelay: `${i * 40}ms` } },
            v ? h("span", { class: `badge ${v.tone}` }, v.label) : h("span", { class: "badge" }, (t.verdict || "").replace("_", " ")),
            h("div", { class: "grow" }, h("b", {}, t.role), h("div", { class: "small muted" }, t.company)), b);
        })) : empty("radar", "No jobs yet", "Run Job Scout first, or enter a company below.", h("a", { class: "btn sm primary", href: "#/scout" }, "Open Job Scout")),
        h("div", { class: "row", style: { marginTop: "6px" } }, h("div", { class: "grow" }, company), h("div", { class: "grow" }, role), manual))),
      h("aside", { class: "card stack sticky" },
        h("h2", {}, "How it works"),
        h("ol", { class: "stack tight small", style: { paddingLeft: "18px", margin: 0 } },
          h("li", {}, h("b", {}, "One person: "), "paste their profile link. Drafts use their real background and what you share, nothing invented about either of you."),
          h("li", {}, h("b", {}, "A job: "), "reads the job post (hiring team, alumni) and runs 1-2 people searches."),
          h("li", {}, "Ranks who to contact: hiring team, then alumni, then team leads and engineers, then recruiters."),
          h("li", {}, "Drafts a short connection note and a follow-up for each, using only true facts from your knowledge base."),
          h("li", {}, "You copy, adjust and send. The agent never clicks Connect or Message.")),
        h("div", { class: "callout" }, h("p", { class: "small" }, h("b", {}, "Tip: "), "send 3-5 thoughtful requests per job, not 20. Follow up once after a week.")),
        history.length ? h("div", { class: "stack tight" }, h("h3", {}, "Previous outreach"), h("div", { class: "list" }, history.slice(0, 8).map((x) =>
          h("button", { class: "past-scan", onclick: () => { store.set("outreach.show", x.id); route(); } },
            h("span", { class: "grow" }, h("b", {}, x.mode === "person" ? (x.people || []).join(", ") || "No one" : x.company),
              h("span", { class: "tiny muted", style: { display: "block" } }, x.mode === "person" ? `Message a person · ${x.role}` : x.role)),
            h("span", { class: "chip ok" }, `${x.sent}/${x.contacts} sent`))))) : null)));
  }

  function drawRunning(w) {
    const shot = h("img", { class: "agent-shot", alt: "What the agent sees", hidden: true });
    const shotEmpty = h("div", { class: "agent-shot-empty" }, h("div", { class: "orb" }), h("span", { class: "small muted" }, "Opening LinkedIn..."));
    const action = h("div", { class: "agent-action" });
    const feed = h("div", { class: "feed" });
    runEls = { shot, shotEmpty, action, feed, rendered: 0 };
    panel.replaceChildren(h("div", { class: "scout-live" },
      h("div", { class: "card stack" }, h("div", { class: "row" }, h("span", { class: "live-dot" }), h("h2", {}, "Agent view")),
        h("div", { class: "agent-frame" }, shot, shotEmpty, action)),
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Activity")), feed)));
    updateRunning(w);
  }
  function updateRunning(w) {
    if (!runEls || !panel.contains(runEls.feed)) return drawRunning(w);
    const prog = w.events.filter((e) => e.type === "progress");
    for (const e of prog.slice(runEls.rendered)) {
      const warn = e.level === "warn", ok = e.level === "ok";
      runEls.feed.append(h("div", { class: `ev ${warn ? "warn" : ok ? "ok" : ""}` },
        h("time", {}, new Date(e.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })),
        h("span", { class: "ic" }, icon(warn ? "alert" : ok ? "check" : "spark")), h("span", {}, e.message)));
      if (e.shot) {
        const img = runEls.shot;
        img.onload = () => { img.hidden = false; runEls.shotEmpty.hidden = true; img.classList.remove("swap"); void img.offsetWidth; img.classList.add("swap"); };
        img.src = e.shot + "?t=" + e.seq;
      }
    }
    runEls.rendered = prog.length;
    runEls.feed.scrollTop = runEls.feed.scrollHeight;
    const last = prog[prog.length - 1];
    runEls.action.replaceChildren(icon("spark"), h("span", {}, last?.message || "Starting..."));
  }
  function drawJob(w) {
    if (w.expired) { toast(w.expired, "warn"); forget("outreach"); return drawPick(); }
    const s = w.snap;
    if (!s || s.status === "running") { if (runEls && !panel.contains(runEls.feed)) runEls = null; return runEls ? updateRunning(w) : drawRunning(w); }
    forget("outreach");
    if (s.status === "error") { toast(s.error, "bad", 9000); return drawPick(); }
    const id = s.result?.oid || s.meta?.oid;
    store.set("outreach.show", id);
    return drawResult(id);
  }

  function contactCard(rec, c, i) {
    const d = c.draft || { connection_note: "", message: "" };
    const [kindLabel, tone] = KIND[c.kind] || KIND.other;
    let tab = d.connection_note ? "note" : "message";
    const body = h("div", {});
    const counter = (text, limit) => h("span", { class: `tiny mono ${text.length > limit ? "over" : "muted"}` }, `${text.length}/${limit}`);
    const drawBody = () => {
      const text = tab === "note" ? d.connection_note : d.message;
      body.replaceChildren(h("div", { class: "draft-box" }, h("p", { class: "pre-wrap" }, text || "(no draft)"),
        h("div", { class: "row between" }, counter(text || "", tab === "note" ? 200 : 700), copyBtn(text || "", tab === "note" ? "Copy note" : "Copy message"))));
    };
    const connected = !!(c.degree && c.degree.startsWith("1") && !d.connection_note);
    const tabs = h("div", { class: "seg" }, (connected ? [["message", "Message (already connected)"]] : [["note", "Connection note"], ["message", "Follow-up message"]]).map(([k, l]) =>
      h("button", { type: "button", "aria-pressed": String(tab === k), onclick: (e) => { tab = k; tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", "false")); e.currentTarget.setAttribute("aria-pressed", "true"); drawBody(); } }, l)));
    drawBody();
    const status = h("select", { class: `status-select ost-${c.status}`, "aria-label": `Status for ${c.name}`, onchange: async (e) => {
      const prev = c.status, next = e.target.value;
      status.className = `status-select ost-${next}`;
      try { await api(`/api/outreach/${rec.id}/contacts/${i}/status`, { method: "POST", body: { status: next } }); c.status = next; toast(`${c.name}: ${O_STATUS[next]}`, "ok", 1600); }
      catch (err) { toast(err.message, "bad"); e.target.value = prev; status.className = `status-select ost-${prev}`; }
    } }, Object.entries(O_STATUS).map(([k, l]) => h("option", { value: k, ...(k === c.status ? { selected: true } : {}) }, l)));
    const instr = h("input", { class: "input", placeholder: "Rewrite: e.g. 'mention my Guardian Chatbot', 'more casual', 'shorter'",
      onkeydown: (e) => { if (e.key === "Enter") rw.click(); } });
    const rw = h("button", { class: "btn sm", onclick: () => busy(rw, async () => {
      if (instr.value.trim().length < 3) { instr.classList.add("invalid"); throw new Error("Say how to change it."); }
      const updated = await api(`/api/outreach/${rec.id}/contacts/${i}/rewrite`, { method: "POST", body: { instruction: instr.value.trim() }, timeout: 200000 });
      Object.assign(c, updated); Object.assign(d, updated.draft || {}); instr.value = ""; drawBody(); toast("Rewritten.", "ok", 1500);
      card.classList.remove("flash"); void card.offsetWidth; card.classList.add("flash");
    }) }, icon("refresh"), h("span", { class: "btn-label" }, "Rewrite"));
    const card = h("article", { class: "card contact-card", style: { "--i": i } },
      h("div", { class: "row", style: { gap: "14px", alignItems: "flex-start" } },
        h("div", { class: `avatar ${tone}` }, initials(c.name)),
        h("div", { class: "grow stack tight" },
          h("div", { class: "row", style: { gap: "8px" } }, h("h3", {}, c.name),
            h("span", { class: `badge ${tone}` }, kindLabel), c.alumni ? h("span", { class: "badge ok" }, "Alumni") : null,
            c.degree ? h("span", { class: "badge" }, c.degree) : null),
          h("span", { class: "small muted" }, c.headline || ""),
          h("span", { class: "tiny" }, icon("info"), " ", c.common ? "" : c.why, [d.angle ? `angle: ${d.angle}` : "", d.ask ? `ask: ${d.ask}` : ""].filter(Boolean).join(" · ").replace(/^(.)/, c.common ? "$1" : " · $1"))),
        h("div", { class: "stack tight", style: { alignItems: "flex-end" } }, status,
          c.profile_url ? h("a", { class: "btn sm ghost", href: c.profile_url, target: "_blank", rel: "noopener" }, icon("link"), "Open profile") : null)),
      c.common ? h("div", { class: "chips" }, c.common.length ? c.common.map((x) => h("span", { class: `chip ${x.type === "school" || x.type === "company" ? "ok" : ""}` }, x.text))
        : h("span", { class: "chip" }, "No direct overlap: the draft leans on their work and your purpose")) : null,
      tabs, body,
      (d.profile_facts || []).length ? h("div", { class: "tiny muted" }, h("b", {}, "From their profile: "), d.profile_facts.map((q) => `“${q}”`).join(" · ")) : null,
      (c.problems || []).length ? h("div", { class: "chips" }, c.problems.map((p) => h("span", { class: "chip outline-bad" }, icon("alert"), p))) : null,
      h("div", { class: "row" }, h("div", { class: "grow" }, instr), rw));
    return card;
  }

  async function drawResult(id) {
    panel.replaceChildren(skeletonPage());
    let rec;
    try { rec = await api(`/api/outreach/${id}`); } catch (e) { store.del("outreach.show"); toast(e.message, "warn"); return drawPick(); }
    const back = h("button", { class: "btn", onclick: () => { store.del("outreach.show"); drawPick(); } }, icon("back"), h("span", { class: "btn-label" }, rec.mode === "person" ? "Back" : "Other jobs"));
    panel.replaceChildren(h("div", { class: "stack", style: { gap: "16px" } },
      h("div", { class: "card pad-lg hero" }, h("div", { class: "row between", style: { gap: "16px" } },
        h("div", { class: "stack tight" }, h("div", { class: "eyebrow" }, `Outreach · ${fmtScanDate(rec.id)}`),
          h("h2", { style: { fontSize: "1.4rem" } }, rec.mode === "person" ? `Messages for ${rec.contacts.map((c) => c.name.split(" ")[0]).join(", ") || "no one"}` : `${rec.job.role} at ${rec.job.company}`),
          rec.mode === "person" ? h("p", { class: "small" }, rec.job.url || rec.job.description ? `For ${rec.job.role} at ${rec.job.company}` : rec.job.role) : null,
          h("p", { class: "small muted" }, `${rec.contacts.length} people · notes under 200 characters fit LinkedIn's free limit · nothing is sent for you`)),
        h("div", { class: "row" }, rec.job.url ? h("a", { class: "btn ghost", href: rec.job.url, target: "_blank", rel: "noopener" }, icon("link"), "Job post") : null, back))),
      rec.contacts.length ? rec.contacts.map((c, i) => contactCard(rec, c, i))
        : h("div", { class: "card" }, rec.mode === "person" ? empty("user", "Couldn't read these profiles", "Check the links and that the agent's Chrome is signed in.") : empty("user", "No one found", "LinkedIn showed nobody at this company for these searches. Try the company's page or a different role keyword."))));
  }

  route();
  return h("div", {}, pageHead("Step 6", "Outreach", "Find the right people for a job and get human, truthful messages to send yourself."), panel);
}

// ============ PROFILE AUDIT ============
const SECTION_LABEL = { headline: "Headline", about: "About", experience: "Experience", skills: "Skills",
  consistency: "Consistency", completeness: "Completeness" };
const IMPACT_TONE = { high: "bad", medium: "warn", low: "brand" };

async function copyText(text, what = "Copied") {
  try { await navigator.clipboard.writeText(text); toast(`${what} to clipboard.`, "ok", 1800); }
  catch { toast("Couldn't copy. Select the text and copy it manually.", "warn"); }
}
function copyBtn(text, label = "Copy") {
  return h("button", { class: "btn sm", type: "button", onclick: () => copyText(text) }, icon("copy"), label);
}
async function importToKb(text) {
  const snap = await api("/api/intake/start", { method: "POST", body: { answer: text.slice(0, 7900) } });
  store.set("interview.selected", "__free");
  startWatch("intake", snap);
  location.hash = "#/interview";
  toast("Gemini is structuring it. Review and save it in the Interview.", "ok");
}

async function viewProfile(alive) {
  const past = await api("/api/audits");
  if (!alive()) return h("div");
  const panel = h("div", {});
  let unsub = null, lastStatus = null;
  onCleanup(() => unsub?.());
  const STEPS_A = ["Read profile", "Understand", "Compare", "Advise"];
  const STAGE_A = { read: 0, read_page: 0, read_failed: 0, parse: 1, parse_done: 2, compare: 2, compare_done: 3, advise: 3, advise_done: 4, saved: 4 };

  function route() {
    unsub?.(); unsub = null;
    const w = watcher("audit");
    if (!w) {
      const id = store.get("audit.show") || past[0]?.id;
      return id ? drawResult(id) : drawStart();
    }
    lastStatus = null;
    unsub = w.on(() => {
      const st = w.expired ? "expired" : w.snap?.status || "running";
      if (st === "running" && lastStatus === "running") return updateRunning(w);
      lastStatus = st; drawJob(w);
    });
    drawJob(w);
  }

  function startButton(label = "Audit my profile") {
    const b = h("button", { class: "btn primary lg", onclick: () => busy(b, async () => {
      const snap = await api("/api/audit/start", { method: "POST", timeout: 40000 });
      store.del("audit.show"); startWatch("audit", snap); route();
    }) }, icon("user"), h("span", { class: "btn-label" }, label));
    return b;
  }

  function drawStart() {
    panel.replaceChildren(h("div", { class: "split-review" },
      h("div", { class: "card pad-lg stack", style: { gap: "16px" } },
        h("h2", { style: { fontSize: "1.3rem" } }, "How recruiters see you"),
        h("p", { class: "muted" }, "The agent opens your profile and its full Experience, Skills, Certifications and Projects pages, then compares everything with your knowledge base and with the skills employers asked for in your Job Scout scans."),
        h("ul", { class: "safety-list" },
          h("li", {}, icon("eye"), h("span", {}, h("b", {}, "Reads only. "), "It never edits your profile; you copy the suggestions you like.")),
          h("li", {}, icon("shield"), h("span", {}, h("b", {}, "Truthful. "), "Rewrites use only your knowledge base. Anything it can't back is flagged.")),
          h("li", {}, icon("lock"), h("span", {}, h("b", {}, "Private. "), "Other people shown on LinkedIn's sidebar are cut out before anything is saved or sent to Gemini.")),
          h("li", {}, icon("clock"), h("span", {}, h("b", {}, "About 2 minutes. "), "5 LinkedIn pages at human pace, then Gemini."))),
        h("div", {}, startButton())),
      h("aside", { class: "card stack sticky" }, h("h2", {}, "Previous audits"),
        past.length ? h("div", { class: "list" }, past.map((a) => h("button", { class: "past-scan", onclick: () => { store.set("audit.show", a.id); route(); } },
          h("span", { class: "grow" }, h("b", {}, fmtScanDate(a.id)), h("span", { class: "tiny muted", style: { display: "block" } }, a.created)),
          h("span", { class: `chip ${a.overall >= 75 ? "ok" : a.overall >= 55 ? "warn" : "bad"}` }, `${a.overall}/100`))))
          : h("p", { class: "small muted" }, "None yet."))));
  }

  let runEls = null;
  function drawRunning(w) {
    const shot = h("img", { class: "agent-shot", alt: "What the agent sees", hidden: true });
    const shotEmpty = h("div", { class: "agent-shot-empty" }, h("div", { class: "orb" }), h("span", { class: "small muted" }, "Opening your profile..."));
    const action = h("div", { class: "agent-action" });
    const steps = h("div", {});
    const feed = h("div", { class: "feed" });
    runEls = { shot, shotEmpty, action, steps, feed, rendered: 0 };
    panel.replaceChildren(h("div", { class: "scout-live" },
      h("div", { class: "card stack" }, h("div", { class: "row" }, h("span", { class: "live-dot" }), h("h2", {}, "Agent view")),
        h("div", { class: "agent-frame" }, shot, shotEmpty, action), steps),
      h("div", { class: "card" }, h("div", { class: "card-head" }, h("h3", {}, "Activity")), feed)));
    updateRunning(w);
  }
  function updateRunning(w) {
    if (!runEls || !panel.contains(runEls.feed)) return drawRunning(w);
    const prog = w.events.filter((e) => e.type === "progress");
    for (const e of prog.slice(runEls.rendered)) {
      const warn = e.level === "warn", ok = e.level === "ok";
      runEls.feed.append(h("div", { class: `ev ${warn ? "warn" : ok ? "ok" : ""}` },
        h("time", {}, new Date(e.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })),
        h("span", { class: "ic" }, icon(warn ? "alert" : ok ? "check" : "spark")), h("span", {}, e.message)));
      if (e.shot) {
        const img = runEls.shot;
        img.onload = () => { img.hidden = false; runEls.shotEmpty.hidden = true; img.classList.remove("swap"); void img.offsetWidth; img.classList.add("swap"); };
        img.src = e.shot + "?t=" + e.seq;
      }
    }
    runEls.rendered = prog.length;
    runEls.feed.scrollTop = runEls.feed.scrollHeight;
    let cur = 0;
    for (const e of prog) if (e.stage in STAGE_A) cur = STAGE_A[e.stage];
    runEls.steps.replaceChildren(h("div", { class: "steps" }, STEPS_A.map((label, i) => h("div", {
      class: `step ${i < cur ? "done" : i === cur ? "active" : ""}` },
      h("div", { class: "bubble" }, i < cur ? icon("check") : String(i + 1)), h("div", { class: "lbl" }, label)))));
    const last = prog[prog.length - 1];
    runEls.action.replaceChildren(icon("spark"), h("span", {}, last?.message || "Starting..."));
  }
  function drawJob(w) {
    if (w.expired) { toast(w.expired, "warn"); forget("audit"); return drawStart(); }
    const s = w.snap;
    if (!s || s.status === "running") { if (runEls && !panel.contains(runEls.feed)) runEls = null; return runEls ? updateRunning(w) : drawRunning(w); }
    forget("audit");
    if (s.status === "error") { toast(s.error, "bad", 9000); return drawStart(); }
    store.set("audit.show", s.result?.audit_id || s.meta?.audit_id);
    return drawResult(s.result?.audit_id || s.meta?.audit_id);
  }

  async function drawResult(id) {
    panel.replaceChildren(skeletonPage());
    let a;
    try { a = await api(`/api/audits/${id}`); } catch (e) { store.del("audit.show"); toast(e.message, "warn"); return drawStart(); }
    const f = a.findings, adv = a.advice, snap = a.snapshot;
    const doneKey = `audit.done.${a.id}`;
    const done = new Set(store.get(doneKey, []));

    const sectionBars = h("div", { class: "stack tight", style: { minWidth: "260px", flex: "1 1 280px" } },
      Object.entries(f.scores).map(([k, v]) => h("div", { class: "mini-bars" },
        h("div", { class: "lbl" }, h("span", {}, SECTION_LABEL[k] || k), h("span", {}, `${v}`)),
        (() => { const b = h("div", { class: `bar ${v >= 75 ? "ok" : ""}` }, h("span")); requestAnimationFrame(() => requestAnimationFrame(() => { b.firstChild.style.width = `${v}%`; })); return b; })())));

    const actions = h("div", { class: "stack tight" }, (adv.actions || []).map((x, i) => {
      const cb = h("input", { type: "checkbox", checked: done.has(i), onchange: (e) => {
        e.target.checked ? done.add(i) : done.delete(i); store.set(doneKey, [...done]); row.classList.toggle("done", e.target.checked);
        if (e.target.checked) toast("Nice. One less thing.", "ok", 1500);
      } });
      const row = h("label", { class: `action-row ${done.has(i) ? "done" : ""}`, style: { "--i": i } }, cb,
        h("span", { class: "check-box" }, icon("check")),
        h("div", { class: "grow stack tight" },
          h("div", { class: "row", style: { gap: "8px" } }, h("span", { class: `badge ${IMPACT_TONE[x.impact] || ""}` }, `${x.impact} impact`),
            h("span", { class: "badge" }, x.section), h("b", { class: "action-title" }, x.title)),
          h("span", { class: "small muted" }, x.why), h("span", { class: "small" }, x.how)));
      return row;
    }));

    const warnChips = (list) => (list && list.length) ? h("div", { class: "chips" }, list.map((w) => h("span", { class: "chip outline-bad" }, icon("alert"), w))) : null;
    const headline = h("div", { class: "stack" },
      h("div", { class: "now-box" }, h("span", { class: "tiny muted" }, `Now · ${(snap.headline || "").length} characters`), h("p", {}, snap.headline || "(empty)")),
      (adv.headline_options || []).map((t, i) => h("div", { class: `option-box ${(adv.warnings?.headline?.[i] || []).length ? "flagged" : ""}`, style: { "--i": i } },
        h("div", { class: "row between" }, h("span", { class: "tiny muted" }, `Option ${i + 1} · ${t.length} characters`), copyBtn(t)),
        h("p", {}, t), warnChips(adv.warnings?.headline?.[i]))));

    const about = h("div", { class: "grid cols-2 keep-1" },
      h("div", { class: "now-box" }, h("span", { class: "tiny muted" }, `Now · ${(snap.about || "").length} characters`), h("p", { class: "pre-wrap" }, snap.about || "(empty)")),
      h("div", { class: "option-box" }, h("div", { class: "row between" }, h("span", { class: "tiny muted" }, `Suggested · ${(adv.about_rewrite || "").length} characters`), copyBtn(adv.about_rewrite || "")),
        h("p", { class: "pre-wrap" }, adv.about_rewrite || ""), warnChips(adv.warnings?.about)));

    const e = f.experience;
    const consistency = h("div", { class: "stack tight" },
      e.mismatches.map((m) => h("div", { class: "callout bad" }, h("h3", {}, icon("alert"), m.company), h("p", { class: "small" }, m.issue || ""),
        h("dl", { class: "kv small", style: { marginTop: "8px" } }, h("dt", {}, "Resume / KB"), h("dd", {}, m.kb), h("dt", {}, "LinkedIn"), h("dd", {}, m.linkedin)))),
      e.missing_on_linkedin.map((m) => h("div", { class: "callout warn" }, h("h3", {}, icon("info"), `Not on LinkedIn: ${m.title} at ${m.company}`),
        h("p", { class: "small" }, `${m.start} → ${m.end}. It's in your knowledge base; consider adding it to LinkedIn.`))),
      f.skills.conflicts.map((c) => h("div", { class: "callout bad" }, h("h3", {}, icon("alert"), `Conflict: ${c.skill}`),
        h("p", { class: "small" }, "Your knowledge base says you never used it, but LinkedIn claims it",
          c.linkedin_evidence.length ? ` (${c.linkedin_evidence.join("; ")})` : "", ". Decide which is true: confirm the work in the Interview, or remove it from LinkedIn."))),
      !e.mismatches.length && !e.missing_on_linkedin.length && !f.skills.conflicts.length ? h("p", { class: "muted small" }, "Your LinkedIn and knowledge base tell the same story.") : null);

    const demandRows = (f.demand || []).slice(0, 12);
    const maxJobs = Math.max(1, ...demandRows.map((d) => d.jobs));
    const demand = demandRows.length ? h("div", { class: "stack tight" }, demandRows.map((d, i) => h("div", { class: "demand-row", style: { "--i": i } },
      h("span", { class: "demand-name" }, d.skill),
      (() => { const b = h("div", { class: "bar grow" }, h("span")); requestAnimationFrame(() => requestAnimationFrame(() => { b.firstChild.style.width = `${(100 * d.jobs) / maxJobs}%`; })); return b; })(),
      h("span", { class: "tiny muted mono" }, `${d.jobs} job${d.jobs > 1 ? "s" : ""}`),
      h("span", { class: `chip ${d.kb === "evidence" ? "ok" : d.kb === "note" ? "warn" : "outline-bad"}` }, d.kb === "evidence" ? "you: backed" : d.kb === "note" ? "you: note" : "you: gap"),
      h("span", { class: `chip ${d.on_linkedin ? "ok" : "idle"}` }, d.on_linkedin ? "on LinkedIn" : "not on LinkedIn"))))
      : h("p", { class: "small muted" }, "Run a Job Scout scan to see which skills employers ask for.");

    const unbacked = f.skills.unbacked_on_linkedin || [];
    const skills = h("div", { class: "grid cols-2 keep-1" },
      h("div", { class: "stack tight" }, h("h3", {}, `Add to LinkedIn (${f.skills.add_backed.length})`), h("p", { class: "tiny muted" }, "Backed by real work in your knowledge base, missing from your Skills section. Most in-demand first."),
        h("div", { class: "chips" }, f.skills.add_backed.map((s, i) => h("span", { class: "chip ok", style: { "--i": i } }, icon("plus"), s))),
        f.skills.add_backed.length ? copyBtn(f.skills.add_backed.join(", "), "Copy list") : null),
      h("div", { class: "stack tight" }, h("h3", {}, `On LinkedIn, not in your knowledge base (${unbacked.length})`),
        h("p", { class: "tiny muted" }, "Amber: a LinkedIn project or role mentions it (confirm it into your KB). Red: no evidence anywhere."),
        h("div", { class: "chips" }, unbacked.map((c, i) => h("span", { class: `chip ${c.state === "not_used" ? "bad strike" : c.linkedin_evidence.length ? "warn" : "outline-bad"}`, style: { "--i": i },
          title: c.linkedin_evidence.join("; ") || "no evidence found" }, c.skill)))));

    const liOnly = [
      ...e.linkedin_only.map((x) => ({ kind: "experience", name: `${x.title} at ${x.company}`, sub: `${x.start || ""} → ${x.end || ""}`,
        text: `From my LinkedIn profile (experience): ${x.title} at ${x.company}, ${x.employment_type || ""}, ${x.start || "?"} to ${x.end || "?"}. ${x.description || ""} Skills: ${(x.skills || []).join(", ")}` })),
      ...f.projects.linkedin_only.map((p) => ({ kind: "project", name: p.name, sub: p.dates || "",
        text: `From my LinkedIn profile (project): ${p.name} (${p.dates || "no dates"}). ${p.description || ""} Skills: ${(p.skills || []).join(", ")}` })),
      ...f.certifications.linkedin_only.map((c) => ({ kind: "certification", name: c.name, sub: [c.issuer, c.issued].filter(Boolean).join(" · "),
        text: `From my LinkedIn profile (certification): ${c.name}, issued by ${c.issuer || "?"} ${c.issued || ""}.` })),
    ];
    const imports = liOnly.length ? h("div", { class: "list" }, liOnly.map((x) => {
      const b = h("button", { class: "btn sm", onclick: () => busy(b, () => importToKb(x.text)) }, icon("plus"), h("span", { class: "btn-label" }, "Add to knowledge base"));
      return h("div", { class: "item" }, h("span", { class: "badge" }, x.kind), h("div", { class: "grow" }, h("b", {}, x.name), h("div", { class: "tiny muted" }, x.sub)), b);
    })) : h("p", { class: "small muted" }, "Everything on LinkedIn is already in your knowledge base.");

    const exp = (adv.experience_suggestions || []).length ? h("div", { class: "stack" }, adv.experience_suggestions.map((x, i) => h("div", { class: "option-box", style: { "--i": i } },
      h("div", { class: "row between" }, h("b", {}, `${x.title} · ${x.company}`), copyBtn(x.bullets.map((b) => "• " + b).join("\n"))),
      h("ul", { class: "small", style: { margin: "6px 0 0", paddingLeft: "18px" } }, x.bullets.map((b) => h("li", {}, b))),
      h("div", { class: "row", style: { gap: "6px", marginTop: "6px" } }, h("span", { class: "tiny muted" }, "Backed by"), x.cited_ids.map((c) => h("span", { class: "cite" }, c))),
      warnChips(adv.warnings?.experience?.[i])))) : null;

    const section = (title, sub, body, ic) => h("section", { class: "card stack" },
      h("div", { class: "card-head" }, h("div", {}, h("h2", { class: "row", style: { gap: "8px" } }, icon(ic), title), sub ? h("p", {}, sub) : null)), body);

    panel.replaceChildren(h("div", { class: "stack", style: { gap: "18px" } },
      svgDefs(),
      h("div", { class: "card pad-lg hero" }, h("div", { class: "row", style: { gap: "28px", alignItems: "center" } },
        (() => { const r = ring(f.overall / 100, `${f.overall}`, "profile score"); r.style.setProperty("--size", "140px"); return r; })(),
        h("div", { class: "stack tight", style: { flex: "1 1 220px" } }, h("div", { class: "eyebrow" }, `Audit · ${fmtScanDate(a.id)}`),
          h("h2", { style: { fontSize: "1.4rem" } }, snap.name || "Your profile"), h("p", { class: "small muted" }, snap.headline || ""),
          a.rescored_from ? h("span", { class: "badge brand" }, "re-scored against your updated knowledge base") : null,
          h("div", { class: "row", style: { marginTop: "8px" } }, startButton("Re-run audit"),
            (() => { const b = h("button", { class: "btn", title: "Uses the profile already read: no LinkedIn pages", onclick: () => busy(b, async () => {
              const snap = await api(`/api/audits/${a.id}/rescore`, { method: "POST" });
              store.del("audit.show"); startWatch("audit", snap); route();
            }) }, icon("refresh"), h("span", { class: "btn-label" }, "Re-score")); return b; })(),
            h("button", { class: "btn ghost", onclick: () => { store.del("audit.show"); drawStart(); } }, "History"))),
        sectionBars)),
      section("Top actions", "Do these first. Tick them off as you go.", actions, "spark"),
      section("Consistency", "Your resume, knowledge base and LinkedIn must tell the same story. Recruiters and background checks notice.", consistency, "shield"),
      section("Headline", "Recruiters search on these words. Under 220 characters, target role first.", headline, "user"),
      section("About", "", about, "book"),
      exp ? section("Experience bullets", "Rewritten from your knowledge base, with the facts they cite. Check each bullet sits under the right role.", exp, "brief") : null,
      section("Skills", "", skills, "shield"),
      section("What employers ask for", "Skills most requested across the jobs your Job Scout judged.", demand, "radar"),
      section("On LinkedIn, missing from your knowledge base", "Confirm these so resumes and advice can use them. Each opens the Interview review; nothing is saved without you.", imports, "plus")));
  }

  route();
  return h("div", {}, pageHead("Step 4", "Profile audit", "How your LinkedIn profile reads to recruiters, checked against your knowledge base and what employers ask for."), panel);
}

// ============ LINKEDIN ============
const LI_STATES = {
  chrome_missing: { step: 0, tone: "bad", icon: "alert", title: "Chrome not found" },
  closed: { step: 0, tone: "idle", icon: "globe", title: "Chrome is closed" },
  signed_out: { step: 1, tone: "warn", icon: "lock", title: "Sign in to LinkedIn" },
  verification: { step: 1, tone: "warn", icon: "shield", title: "LinkedIn wants to verify it's you" },
  signed_in: { step: 3, tone: "ok", icon: "check", title: "Connected to LinkedIn" },
};
const LI_PRESETS = [["My profile", "https://www.linkedin.com/in/me/"], ["Feed", "https://www.linkedin.com/feed/"],
  ["Jobs", "https://www.linkedin.com/jobs/"]];

async function viewLinkedIn(alive) {
  let status = await api("/api/linkedin/status", { timeout: 35000 });
  if (!alive()) return h("div");
  const statusCard = h("div", { class: "card pad-lg" });
  const readCard = h("div", { class: "card stack" });
  const safety = h("aside", { class: "card stack sticky" });
  let inflight = false;
  let lastState = null;

  function drawStatus() {
    const s = LI_STATES[status.state] || LI_STATES.closed;
    const steps = ["Open Chrome", "Sign in", "Ready to read"];
    const actions = [];
    if (status.state === "closed") {
      const b = h("button", { class: "btn primary lg", onclick: () => run(b, "/api/linkedin/launch", "Chrome opened. Sign in to LinkedIn there if asked.") },
        icon("globe"), h("span", { class: "btn-label" }, "Open Chrome"));
      actions.push(b);
    }
    if (status.state === "signed_out" || status.state === "verification") {
      const b = h("button", { class: "btn primary", onclick: () => run(b, "/api/linkedin/check") }, icon("refresh"), h("span", { class: "btn-label" }, "Check sign-in"));
      const f = h("button", { class: "btn", onclick: () => run(f, "/api/linkedin/launch") }, h("span", { class: "btn-label" }, "Show Chrome window"));
      actions.push(f, b);
    }
    if (status.state === "signed_in") {
      const f = h("button", { class: "btn", onclick: () => run(f, "/api/linkedin/launch") }, h("span", { class: "btn-label" }, "Show Chrome window"));
      actions.push(f);
    }
    const help = {
      closed: "The agent uses its own Chrome window with a separate profile. Your everyday Chrome isn't touched.",
      signed_out: "A Chrome window opened on LinkedIn. Sign in there yourself (the agent never sees your password). You only need to do this once; the session is remembered.",
      verification: "Complete LinkedIn's security check in the Chrome window, then click Check sign-in.",
      signed_in: "The agent can now read LinkedIn pages for you. It never clicks Apply, Connect or Send.",
      chrome_missing: "Install Google Chrome, or set JOBAGENT_CHROME in .env to the path of chrome.exe.",
    }[status.state];
    statusCard.replaceChildren(h("div", { class: "row", style: { gap: "22px", alignItems: "flex-start" } },
      h("div", { class: `li-badge ${s.tone}${status.state === "signed_in" && lastState !== "signed_in" ? " celebrate" : ""}` }, icon(s.icon)),
      h("div", { class: "stack grow", style: { gap: "10px" } },
        h("h2", { style: { fontSize: "1.3rem" } }, s.title),
        h("p", { class: "muted" }, help),
        h("div", { class: "steps", style: { margin: "10px 0 4px" } }, steps.map((label, i) => h("div", {
          class: `step ${i < s.step ? "done" : i === s.step && status.state !== "chrome_missing" ? "active" : ""}` },
          h("div", { class: "bubble" }, i < s.step ? icon("check") : String(i + 1)), h("div", { class: "lbl" }, label)))),
        actions.length ? h("div", { class: "row", style: { marginTop: "6px" } }, actions) : null)));
    lastState = status.state;
    drawRead();
    drawSafety();
  }

  let result = null;
  const url = h("input", { class: "input", type: "url", id: "li-url", value: store.get("li.url", "https://www.linkedin.com/in/me/"),
    placeholder: "https://www.linkedin.com/...", "aria-label": "LinkedIn URL",
    oninput: () => { store.set("li.url", url.value); url.classList.remove("invalid"); },
    onkeydown: (e) => { if (e.key === "Enter") readBtn.click(); } });
  const readBtn = h("button", { class: "btn primary", onclick: () => busy(readBtn, async () => {
    const u = url.value.trim();
    if (!/^https:\/\/([a-z0-9-]+\.)*linkedin\.com(\/|$)/i.test(u)) { url.classList.add("invalid"); throw new Error("Enter an https://www.linkedin.com/... address."); }
    inflight = true; result = "loading"; drawRead();
    try { result = await api("/api/linkedin/read", { method: "POST", body: { url: u }, timeout: 190000 }); }
    catch (e) { result = { error: e.message }; }
    finally { inflight = false; }
    drawRead();
    refresh();
  }) }, icon("eye"), h("span", { class: "btn-label" }, "Read page"));

  function drawRead() {
    const ready = status.state === "signed_in";
    readBtn.disabled = !ready;
    let out = null;
    if (result === "loading") {
      out = h("div", { class: "thinking", style: { padding: "26px 10px" } }, h("div", { class: "orb" }),
        h("h3", {}, "Reading at human pace..."),
        h("p", { class: "small muted" }, `Waiting ${status.pace?.[0] ?? 4}-${status.pace?.[1] ?? 9} s, loading, then scrolling slowly so lazy content appears.`),
        h("div", { class: "indeterminate", style: { width: "100%", maxWidth: "420px" } }));
    } else if (result?.error) {
      out = h("div", { class: "callout bad" }, h("h3", {}, icon("alert"), "Couldn't read that page"), h("p", { class: "small" }, result.error));
    } else if (result) {
      const copy = h("button", { class: "btn sm", onclick: async () => {
        try { await navigator.clipboard.writeText(result.text); toast("Copied.", "ok", 1500); } catch { toast("Copy failed.", "bad"); }
      } }, icon("copy"), "Copy text");
      out = h("div", { class: "stack", style: { animation: "rise .4s var(--ease)" } },
        h("div", { class: "row between" }, h("div", { class: "stack tight" }, h("h3", {}, result.title || "(no title)"),
          h("span", { class: "tiny muted mono" }, result.final_url)), copy),
        h("div", { class: "row" }, h("span", { class: "badge brand" }, `${result.chars.toLocaleString()} characters`),
          h("span", { class: "badge" }, `${result.seconds} s`), h("span", { class: "badge" }, `${result.headings.length} headings`)),
        result.headings.length ? h("div", { class: "chips" }, result.headings.slice(0, 30).map((t, i) => h("span", { class: "chip", style: { "--i": i } }, t))) : null,
        h("pre", { class: "page-text" }, result.text.slice(0, 20000)));
    }
    readCard.replaceChildren(
      h("div", { class: "card-head" }, h("div", {}, h("h2", {}, "Read a page"),
        h("p", {}, ready ? "Test what the agent sees. Steps 4 and 5 use this to audit your profile and scan jobs." : "Available once you're signed in."))),
      h("div", { class: "chips" }, LI_PRESETS.map(([label, u]) => h("button", { class: "chip brand", type: "button", disabled: !ready,
        onclick: () => { url.value = u; store.set("li.url", u); } }, label))),
      h("div", { class: "row" }, h("div", { class: "grow" }, url), readBtn),
      out);
  }

  function drawSafety() {
    const u = status.usage || { pages: 0, cap: 120 };
    safety.replaceChildren(
      h("h2", {}, "Account safety"),
      h("div", { class: "stack tight" },
        h("div", { class: "row between small" }, h("span", {}, "Pages read today"), h("b", {}, `${u.pages} / ${u.cap}`)),
        h("div", { class: "bar" }, h("span", { style: { width: `${Math.min(100, (100 * u.pages) / Math.max(1, u.cap))}%` } }))),
      h("ul", { class: "safety-list" },
        h("li", {}, icon("eye"), h("span", {}, h("b", {}, "Read-only. "), "The agent has no code to click, type or send. Applying, connecting and messaging stay with you.")),
        h("li", {}, icon("lock"), h("span", {}, h("b", {}, "No password stored. "), "You sign in yourself in the agent's Chrome window.")),
        h("li", {}, icon("clock"), h("span", {}, h("b", {}, "Human pace. "), `${status.pace?.[0] ?? 4}-${status.pace?.[1] ?? 9} s between pages, max ${u.cap} pages a day.`)),
        h("li", {}, icon("globe"), h("span", {}, h("b", {}, "Separate profile. "), "Stored in ", h("code", {}, "browser_profile/"), ", apart from your everyday Chrome."))));
  }

  async function run(btn, path, okMsg) {
    await busy(btn, async () => {
      status = await api(path, { method: "POST", timeout: 130000 });
      if (okMsg && status.state !== "closed") toast(okMsg, "ok");
      if (status.state === "signed_in") toast("Signed in to LinkedIn.", "ok");
      drawStatus();
    });
  }
  async function refresh() {
    if (inflight) return;
    try { const s = await api("/api/linkedin/status", { retries: 0, timeout: 35000 });
      const changed = s.state !== status.state; status = s; if (changed) drawStatus(); else drawSafety();
    } catch {}
  }
  const timer = setInterval(refresh, 4000);
  onCleanup(() => clearInterval(timer));

  drawStatus();
  return h("div", {},
    pageHead("Step 3 · Browser", "LinkedIn", "The agent opens its own Chrome window, checks whether you're signed in, and reads pages. It only reads."),
    h("div", { class: "split-review" }, h("div", { class: "stack", style: { gap: "18px" } }, statusCard, readCard), safety));
}

// ============ boot ============
function initTheme() {
  const btn = $("#theme-btn");
  const isDark = () => (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
  const paint = () => { btn.replaceChildren(icon(isDark() ? "sun" : "moon")); btn.setAttribute("aria-label", isDark() ? "Switch to light mode" : "Switch to dark mode"); };
  btn.addEventListener("click", () => {
    const next = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("ja.theme", next); } catch {}
    paint();
  });
  paint();
}
async function health() {
  const pill = $("#model-pill");
  try {
    const hs = await api("/api/health", { retries: 0, timeout: 6000 });
    pill.className = `model-pill ${hs.has_key ? "ok" : "bad"}`;
    pill.querySelector(".label").textContent = hs.has_key ? `${hs.fast_model} · ${hs.model}` : "No API key";
    $("#key-banner").hidden = hs.has_key;
  } catch {
    pill.className = "model-pill bad";
    pill.querySelector(".label").textContent = "Offline";
  }
}
window.addEventListener("error", (e) => { console.error(e.error || e.message); toast("Something went wrong on this page. Try again or refresh.", "bad"); });
window.addEventListener("unhandledrejection", (e) => { console.error(e.reason); toast(e.reason?.message || "Unexpected error.", "bad"); });
window.addEventListener("hashchange", navigate);
window.addEventListener("online", health);

buildNav();
initTheme();
health();
setInterval(health, 15000);
navigate();
