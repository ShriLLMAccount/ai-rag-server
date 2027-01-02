// Application shell: authentication, routing and the provider availability indicator.
import { ConnectionError, get, post, setSession } from "./api.js";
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

let shown = ""; // the person whose things this page has shown since it was loaded

/** Nothing of the one who was signed in stays in sight. What they had typed is kept for them, until somebody else signs in. */
function cover() {
  state.user = null; state.providers = []; state.projects = [];
  setSession(null);
  if (currentView && currentView.unmount) { try { currentView.unmount(); } catch (e) { console.error(e); } }
  currentView = null; currentRoute = null;
  document.getElementById("topbar").hidden = true;
  for (const id of ["view", "modal-root", "toasts", "said", "whoami", "provider-indicator"]) clear(document.getElementById(id));
  for (const id of ["agent-waiting", "tasks-waiting", "offline"]) document.getElementById(id).hidden = true;
  document.title = "ai-rag-server";
}

/** Another person: everything that this tab remembers goes, in its store and in memory, which only loading the page again empties for sure. */
function forgetEverything(hash = "") {
  cover();
  drop();
  sessionStorage.clear();
  window.dispatchEvent(new CustomEvent("airag:forget"));
  history.replaceState(null, "", `/${hash}`);
  location.reload();
}

/** ``null``: nobody is signed in. Throws if the server does not say. That is not the same: a page that then asked for a password would be wrong. */
async function askWho() {
  try { return await get("/api/auth/me", { allow401: true }); } catch (e) { if (e.status === 401) return null; throw e; }
}

/** Takes over who is signed in. Returns whether the page can go on: it cannot if it has shown the things of somebody else before, here or before it was loaded again. */
function signedIn(me) {
  const before = shown || sessionStorage.getItem("owner") || me.user.id;
  if (before !== me.user.id) { forgetEverything(); return false; }
  shown = me.user.id;
  try { sessionStorage.setItem("owner", shown); } catch { /* full: then this page alone knows it */ }
  setSession(me);
  state.user = me.user;
  return true;
}

const tabs = "BroadcastChannel" in window ? new BroadcastChannel("airag") : null;
const tellTabs = () => { if (tabs) tabs.postMessage("look who is signed in"); };

/** Somebody may have signed in or out in another tab, or have lost a right. Without an answer nothing changes. */
let looked = 0;
async function lookAgain(always = true) {
  if (!state.user || (!always && Date.now() - looked < 5000)) return;
  looked = Date.now();
  const was = state.user;
  let me;
  try { me = await get("/api/auth/me"); } catch { return; } // 401 and another person have announced themselves, see init
  if (state.user !== was) return;
  setSession(me);
  state.user = me.user;
  if (me.user.is_admin !== was.is_admin) { rights(); if (["admin", "evaluation"].includes(currentRoute)) location.hash = "#/chat"; }
}

const minutes = (s) => (s > 90 ? `${Math.ceil(s / 60)} minutes` : s ? "a minute" : "some minutes");
/** What is wrong with a sign-in. Whether a name exists is not said, and a server in trouble is not a wrong password. */
function whyNot(e) {
  if (e instanceof ConnectionError) return "No connection to AIRAG. Your password was not checked. Try again when it can be reached.";
  if (e.status === 401) return "This name and this password do not go together.";
  if (e.status === 429) return `Too many attempts. Try again in ${minutes(e.wait)}.`;
  if (e.code === "sign_in_held") return `${e.message[0].toUpperCase()}${e.message.slice(1)}.`;
  if (e.status === 422) return "A name has at most 64 characters, and a password at most 1024.";
  if (e.status === 403) return `Sign-in was refused: ${e.message}. Open AIRAG with the address that its administrator gave you.`;
  return "AIRAG cannot sign anybody in at the moment. That is not about your password: the server is in trouble. Try again soon, or tell the person who looks after it.";
}

function loginView(configured, why) {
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
  const button = h("button", { class: "primary", type: "submit" }, "Sign in");
  const form = h("form", { class: "card narrow", onsubmit: async (e) => {
    e.preventDefault();
    err.textContent = "";
    button.disabled = true; // checking a password takes a moment on purpose
    try {
      const r = await post("/api/auth/login", { username: user.value, password: pass.value }, { allow401: true });
      pass.value = "";
      tellTabs();
      if (signedIn(r)) start();
    } catch (ex) { err.textContent = whyNot(ex); } finally { button.disabled = false; }
  } },
  h("h1", {}, "Sign in"),
  why ? h("p", { class: "info-box", role: "status" }, why) : "",
  h("label", {}, "Username", user),
  h("label", {}, "Password", pass),
  err,
  button,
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
  } catch (e) { errorToast(e); return; }
  cover();
  tellTabs();
  enter("Your password was changed, and you were signed out everywhere. Sign in with the new one.");
}

/** Somebody who has nothing yet is shown where to begin, not an empty chat. An address that names a page is left alone. */
async function firstVisit() {
  if (location.hash.replace(/^#\/?/, "")) return;
  try { if ((await get("/api/start")).fresh && !location.hash.replace(/^#\/?/, "")) history.replaceState(null, "", "#/start"); } catch { /* then the chat */ }
}

function rights() {
  document.getElementById("whoami").textContent = state.user.username + (state.user.is_admin ? " (admin)" : "");
  for (const a of document.querySelectorAll("[data-admin-only]")) a.hidden = !state.user.is_admin;
}

async function start() {
  document.getElementById("topbar").hidden = false;
  rights();
  refreshProviders();
  refreshConnections();
  refreshAgentBadge();
  await firstVisit();
  route();
}

let entering = 0;
/** Entry point after load, sign-out or an expired session. Safe to call repeatedly. */
async function enter(why = "") {
  const mine = ++entering;
  cover();
  let me, configured = true;
  try { me = await askWho(); } catch (e) {
    if (mine === entering) failed(document.getElementById("view"), e, () => enter(why), "AIRAG");
    return;
  }
  if (me === null) { try { configured = (await get("/api/auth/status")).configured; } catch { /* assume configured */ } }
  if (mine !== entering) return;
  if (me === null) loginView(configured, why); else if (signedIn(me)) start();
}

/** Only when the server has ended the session is anybody signed out. Until then the next person at this device could go on, so the page does not pretend. */
async function signOut(path) {
  try { await post(path); } catch (e) {
    if (e.status !== 401) {
      const again = await modal("You are still signed in", h("p", {}, `Signing out did not work: ${e.message} If you leave this device to somebody else now, they can go on with your account.`),
        [{ label: "Try again", value: "again", class: "primary" }], { close: "Stay signed in" });
      if (again === "again") await signOut(path);
      return;
    }
  }
  tellTabs();
  forgetEverything();
}

function init() {
  // One-time wiring of global listeners.
  window.addEventListener("hashchange", route);
  let noted = 0;
  window.addEventListener("airag:incomplete", () => { // what was asked for is done; the server could not write everything that belongs to it
    if (Date.now() - noted < 60000) return;
    noted = Date.now();
    toast("Done. But the server's storage does not take everything at present: the record of it in the audit log is added later. Tell the person who looks after the server.", "error", 10000);
  });
  window.addEventListener("airag:unauthorized", () => { if (state.user) enter("You are not signed in any more. Messages that were not sent and files that were not saved are still there when you sign in again."); });
  window.addEventListener("airag:other-user", () => { if (state.user) forgetEverything(); });
  if (tabs) tabs.onmessage = () => lookAgain();
  window.addEventListener("pageshow", (e) => { if (e.persisted) lookAgain(); }); // the browser has kept the page as it was, and somebody else may be signed in
  document.addEventListener("visibilitychange", () => { if (!document.hidden) lookAgain(false); });
  document.getElementById("btn-logout").addEventListener("click", () => { account.open = false; signOut("/api/auth/logout"); });
  document.getElementById("btn-logout-everywhere").addEventListener("click", () => { account.open = false; signOut("/api/auth/logout-everywhere"); });
  document.getElementById("btn-password").addEventListener("click", () => { account.open = false; changePassword(); });
  const account = document.getElementById("account");
  account.querySelector('a[href="#/start"]').addEventListener("click", () => { account.open = false; });
  document.addEventListener("pointerdown", (e) => { if (!account.contains(e.target)) account.open = false; }, true);
  account.addEventListener("keydown", (e) => { if (e.key === "Escape" && account.open) { account.open = false; account.firstElementChild.focus(); } });
  themeButton();
  setInterval(() => { if (state.user) { refreshProviders(); refreshConnections(); lookAgain(); } }, 60_000);
  setInterval(() => { if (state.user && !document.hidden) refreshAgentBadge(); }, 20_000);
  enter();
}

init();
