// Application shell: authentication, routing and the provider availability indicator.
import { get, post, setCsrf } from "./api.js";
import { forget } from "./focus.js";
import { clear, drop, errorToast, failed, h, modal, toast } from "./ui.js";

const routes = {
  start: () => import("./start.js"),
  chat: () => import("./chat.js"),
  documents: () => import("./documents.js"),
  code: () => import("./code.js"),
  agent: () => import("./agent.js"),
  reviews: () => import("./reviews.js"),
  tasks: () => import("./tasks.js"),
  evaluation: () => import("./evaluation.js"),
  admin: () => import("./admin.js"),
};
const NAMES = { start: "First steps", chat: "Chat", documents: "Documents", code: "Code", agent: "Agent", reviews: "Reviews", tasks: "Tasks", evaluation: "Evaluation", admin: "Administration" };

export const state = { user: null, providers: [], projects: [] };
let currentView = null;
let currentRoute = null;

async function loadSession() {
  try {
    const me = await get("/api/auth/me", { allow401: true });
    state.user = me.user;
    setCsrf(me.csrf_token);
    return true;
  } catch {
    state.user = null; state.providers = [];
    return false;
  }
}

function loginView(configured) {
  const view = clear(document.getElementById("view"));
  document.getElementById("topbar").hidden = true;
  if (!configured) {
    view.append(h("section", { class: "card narrow" },
      h("h1", {}, "Not configured"),
      h("p", {}, "No user account exists yet. Create the first administrator on the server:"),
      h("pre", {}, "airag user create --admin <username>"),
      h("p", { class: "muted" }, "There are no default credentials.")));
    return;
  }
  const user = h("input", { name: "username", autocomplete: "username", required: true, maxlength: 64 });
  const pass = h("input", { name: "password", type: "password", autocomplete: "current-password", required: true });
  const err = h("p", { class: "error", role: "alert" });
  const form = h("form", { class: "card narrow", onsubmit: async (e) => {
    e.preventDefault();
    err.textContent = "";
    try {
      const r = await post("/api/auth/login", { username: user.value, password: pass.value }, { allow401: true });
      setCsrf(r.csrf_token);
      state.user = r.user;
      pass.value = "";
      start();
    } catch (ex) {
      err.textContent = ex.status === 429 ? "Too many attempts. Try again later." : "Sign-in failed.";
    }
  } },
  h("h1", {}, "Sign in"),
  h("label", {}, "Username", user),
  h("label", {}, "Password", pass),
  err,
  h("button", { class: "primary", type: "submit" }, "Sign in"),
  h("p", { class: "muted small" }, "Experimental release candidate. Do not expose this service publicly."));
  view.append(form);
  user.focus();
}

const DOTS = { verified: "up", reachable: "reachable", rate_limited: "wait", quota: "wait", offline: "down", auth_failed: "down", no_credential: "down",
  charged: "down", unusable: "down", undecided: "wait" };
const MOST_DOTS = 12;

export async function refreshProviders() {
  try {
    state.providers = await get("/api/providers");
  } catch { /* what was known before is better than an empty choice */ }
  const ind = document.getElementById("provider-indicator");
  clear(ind);
  const on = state.providers.filter((x) => x.enabled), more = on.length - MOST_DOTS;
  for (const p of on.slice(0, MOST_DOTS)) {
    const s = p.status || { state: "unknown", label: "Not checked yet" };
    const text = `${p.display_name}: ${s.label}`;
    ind.append(h("span", { class: `dot ${DOTS[s.state] || "unknown"}`, role: "img", "aria-label": text, title: text }));
  }
  if (more > 0) ind.append(h("span", { class: "muted small" }, `+${more}`));
  return state.providers;
}

/** Offline mode is shown on every page: it explains why an answer from outside does not come. */
export async function refreshConnections() {
  try { state.connections = await get("/api/connections"); } catch { return; }
  const el = document.getElementById("offline");
  el.hidden = !state.connections.offline;
  el.title = state.connections.label;
}

/** Throws without a connection: a page that then said "No project yet" would be wrong. */
export async function refreshProjects() {
  state.projects = await get("/api/projects");
  return state.projects;
}

/** What waits for a decision, shown in the navigation on every page: runs of the agent, and everything together. */
export async function refreshAgentBadge() {
  const show = (id, n, words) => {
    const el = document.getElementById(id);
    el.hidden = !n;
    el.textContent = String(n);
    el.title = `${n} ${words}`;
  };
  try {
    const w = await get("/api/activity/waiting");
    show("agent-waiting", w.agent, "run(s) wait for you");
    show("tasks-waiting", w.all, "thing(s) wait for you");
  } catch { show("agent-waiting", 0, ""); show("tasks-waiting", 0, ""); }
}

const THEMES = ["", "light", "dark"];
function themeButton() {
  const btn = document.getElementById("btn-theme");
  const root = document.documentElement;
  const show = () => { btn.textContent = `Theme: ${root.dataset.theme || "auto"}`; };
  btn.addEventListener("click", () => {
    const next = THEMES[(THEMES.indexOf(root.dataset.theme || "") + 1) % THEMES.length];
    if (next) root.dataset.theme = next; else delete root.dataset.theme;
    try { localStorage.setItem("theme", next); } catch { /* not kept */ }
    show();
  });
  show();
}

let navigation = 0;

/** Show the view the address names. Navigations may overlap: the newest one wins, and an older one that is still waiting
 * for the server neither blocks it nor draws into it, because every view has an element of its own. */
async function route() {
  if (!state.user) return;
  const mine = ++navigation;
  const asked = (location.hash.replace(/^#\/?/, "").split("/")[0]) || "chat", name = routes[asked] ? asked : "chat";
  const loader = routes[name];
  document.title = `${NAMES[name]} · ai-rag-server`;
  for (const a of document.querySelectorAll("#nav a")) {
    a.classList.toggle("active", a.dataset.route === name);
    if (a.dataset.route === name) { a.setAttribute("aria-current", "page"); a.scrollIntoView({ block: "nearest", inline: "nearest" }); } else a.removeAttribute("aria-current");
  }
  if (currentView && currentRoute === name && currentView.onRoute) {
    try { if (await currentView.onRoute(location.hash)) return; } catch (e) { errorToast(e); return; }
    if (mine !== navigation) return;
  }
  if (currentView && currentView.unmount) currentView.unmount();
  currentView = null;
  forget();
  const view = h("div", { class: "view" });
  clear(document.getElementById("view")).append(view);
  try {
    const mod = await loader();
    if (mine !== navigation || !view.isConnected) return;
    currentView = mod;
    currentRoute = name;
    await mod.mount(view, location.hash);
  } catch (e) {
    if (mine !== navigation || !view.isConnected) return;
    if (currentView && currentView.unmount) currentView.unmount();
    currentView = null;
    failed(view, e, route);
  }
  if (mine === navigation && view.isConnected) arrive(view, name, mine);
}

/** Every page has a heading, and somebody who came by a link goes on reading there: the link that had the focus belongs to another page. */
function arrive(view, name, mine) {
  let head = view.querySelector("h1");
  if (!head) { head = h("h1", { class: "sr-only" }, NAMES[name]); view.prepend(head); }
  const at = document.activeElement;
  if (mine === 1 || (at && view.contains(at)) || (at && at.closest(".modal"))) return;
  head.setAttribute("tabindex", "-1");
  head.focus({ preventScroll: true });
}

async function changePassword() {
  const cur = h("input", { type: "password", autocomplete: "current-password" });
  const nw = h("input", { type: "password", autocomplete: "new-password", minlength: 12 });
  const r = await modal("Change password", h("div", {}, h("label", {}, "Current password", cur),
    h("label", {}, "New password (at least 12 characters)", nw)), [{ label: "Change", value: "ok", class: "primary" }]);
  if (r !== "ok") return;
  try {
    await post("/api/auth/password", { current_password: cur.value, new_password: nw.value });
    toast("Password changed. Other sessions were signed out.", "ok");
  } catch (e) { errorToast(e); }
}

/** Somebody who has nothing yet is shown where to begin, not an empty chat. An address that names a page is left alone. */
async function firstVisit() {
  if (location.hash.replace(/^#\/?/, "")) return;
  try { if ((await get("/api/start")).fresh && !location.hash.replace(/^#\/?/, "")) history.replaceState(null, "", "#/start"); } catch { /* then the chat */ }
}

async function start() {
  document.getElementById("topbar").hidden = false;
  document.getElementById("whoami").textContent = state.user.username + (state.user.is_admin ? " (admin)" : "");
  for (const a of document.querySelectorAll("[data-admin-only]")) a.hidden = !state.user.is_admin;
  refreshProviders();
  refreshConnections();
  refreshAgentBadge();
  await firstVisit();
  route();
}

async function enter() {
  // Entry point after load, sign-out or an expired session. Safe to call repeatedly.
  if (currentView && currentView.unmount) currentView.unmount();
  currentView = null;
  currentRoute = null;
  if (await loadSession()) { start(); return; }
  let configured = true;
  try { configured = (await get("/api/auth/status")).configured; } catch { /* assume configured */ }
  loginView(configured);
}

function init() {
  // One-time wiring of global listeners.
  window.addEventListener("hashchange", route);
  let reentering = false;
  let noted = 0;
  window.addEventListener("airag:incomplete", () => { // what was asked for is done; the server could not write everything that belongs to it
    if (Date.now() - noted < 60000) return;
    noted = Date.now();
    toast("Done. But the server's storage does not take everything at present: the record of it in the audit log is added later. Tell the person who looks after the server.", "error", 10000);
  });
  window.addEventListener("airag:unauthorized", async () => {
    if (reentering || !state.user) return;
    reentering = true;
    state.user = null; state.providers = [];
    try { await enter(); } finally { reentering = false; }
  });
  document.getElementById("btn-logout").addEventListener("click", async () => {
    account.open = false;
    try { await post("/api/auth/logout"); } catch { /* ignore */ }
    state.user = null; state.providers = [];
    for (const k of Object.keys(sessionStorage)) if (/^(draft|unsaved):/.test(k)) sessionStorage.removeItem(k); // what was typed belongs to this user
    drop();
    location.hash = "";
    enter();
  });
  document.getElementById("btn-password").addEventListener("click", () => { account.open = false; changePassword(); });
  const account = document.getElementById("account");
  account.querySelector('a[href="#/start"]').addEventListener("click", () => { account.open = false; });
  document.addEventListener("pointerdown", (e) => { if (!account.contains(e.target)) account.open = false; }, true);
  account.addEventListener("keydown", (e) => { if (e.key === "Escape" && account.open) { account.open = false; account.firstElementChild.focus(); } });
  themeButton();
  setInterval(() => { if (state.user) { refreshProviders(); refreshConnections(); } }, 60_000);
  setInterval(() => { if (state.user && !document.hidden) refreshAgentBadge(); }, 20_000);
  enter();
}

init();
