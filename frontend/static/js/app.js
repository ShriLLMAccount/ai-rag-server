// Application shell: authentication, routing and the provider availability indicator.
import { get, post, setCsrf } from "./api.js";
import { clear, errorToast, h, modal, toast } from "./ui.js";

const routes = {
  chat: () => import("./chat.js"),
  code: () => import("./code.js"),
  reviews: () => import("./reviews.js"),
  admin: () => import("./admin.js"),
};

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
    state.user = null;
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

export async function refreshProviders() {
  try {
    state.providers = await get("/api/providers");
  } catch { state.providers = []; }
  const ind = document.getElementById("provider-indicator");
  clear(ind);
  for (const p of state.providers.filter((x) => x.enabled)) {
    const a = p.availability || {};
    const cls = a.circuit_open ? "down" : a.healthy === true ? "up" : a.healthy === false ? "down" : "unknown";
    ind.append(h("span", { class: `dot ${cls}`, title: `${p.display_name}: ${cls}${a.last_error ? " — " + a.last_error : ""}` }));
  }
  return state.providers;
}

export async function refreshProjects() {
  try { state.projects = await get("/api/projects"); } catch { state.projects = []; }
  return state.projects;
}

let running = null;
let again = false;

/** One navigation at a time: two that overlap would both clear the page first and then both fill it. */
function route() {
  if (running) { again = true; return running; }
  running = (async () => {
    try { do { again = false; await routeOnce(); } while (again); } finally { running = null; }
  })();
  return running;
}

async function routeOnce() {
  if (!state.user) return;
  const name = (location.hash.replace(/^#\/?/, "").split("/")[0]) || "chat";
  const loader = routes[name] || routes.chat;
  for (const a of document.querySelectorAll("#nav a")) a.classList.toggle("active", a.dataset.route === name);
  if (currentView && currentRoute === name && currentView.onRoute) {
    try { if (await currentView.onRoute(location.hash)) return; } catch (e) { errorToast(e); return; }
  }
  if (currentView && currentView.unmount) currentView.unmount();
  // Its own element: a view that is still loading when the user signs out must not add itself to the sign-in page.
  const view = h("div", { class: "view" });
  clear(document.getElementById("view")).append(view);
  try {
    const mod = await loader();
    currentView = mod;
    currentRoute = name;
    await mod.mount(view, location.hash);
  } catch (e) {
    errorToast(e);
  }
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

function start() {
  document.getElementById("topbar").hidden = false;
  document.getElementById("whoami").textContent = state.user.username + (state.user.is_admin ? " (admin)" : "");
  for (const a of document.querySelectorAll("[data-admin-only]")) a.hidden = !state.user.is_admin;
  refreshProviders();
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
  window.addEventListener("airag:unauthorized", async () => {
    if (reentering || !state.user) return;
    reentering = true;
    state.user = null;
    try { await enter(); } finally { reentering = false; }
  });
  document.getElementById("btn-logout").addEventListener("click", async () => {
    try { await post("/api/auth/logout"); } catch { /* ignore */ }
    state.user = null;
    location.hash = "";
    enter();
  });
  document.getElementById("btn-password").addEventListener("click", changePassword);
  setInterval(() => { if (state.user) refreshProviders(); }, 60_000);
  enter();
}

init();
