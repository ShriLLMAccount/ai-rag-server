// Small DOM helpers. All text is inserted with textContent unless explicitly rendered by markdown.js.
import { ConnectionError } from "./api.js";
import { comeBack, describe } from "./focus.js";

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "checked") el.checked = !!v;
    else if (k === "html") throw new Error("raw html is not allowed here");
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat(Infinity)) {
    if (c === undefined || c === null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

const drawings = new WeakMap();
/** For a view that loads data before it draws: returns a function that tells whether that is still wanted, or the view was
 * left or drawn again meanwhile. */
export function drawing(view) {
  const id = {};
  drawings.set(view, id);
  return () => view.isConnected && drawings.get(view) === id;
}

/** Replace the content of an element. Unlike ``append``, this leaves out null and false instead of writing them. */
export function fill(el, ...children) { clear(el).append(...h("div", {}, ...children).childNodes); return el; }

export function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

export function toast(message, kind = "info", ms = 5000) {
  const box = document.getElementById("toasts");
  const t = h("div", { class: `toast ${kind}` }, message);
  box.append(t);
  if (box.children.length > 3) box.firstChild.remove();
  setTimeout(() => t.remove(), ms);
}

export function errorToast(e) {
  console.error(e);
  toast(e && e.message ? e.message : String(e), "error", 8000);
}

/** What a screen reader says once, without anything being shown: for example an answer that is complete. */
export function announce(text) {
  const el = document.getElementById("said");
  el.textContent = "";
  setTimeout(() => { el.textContent = text.length > 3000 ? `${text.slice(0, 3000)} …` : text; }, 100);
}

/** Something could not be loaded: say so where it would stand, with a way to try again. It must not look as if there were nothing. Without a
 * connection it is tried again by itself. */
export function failed(el, e, again, what = "This page") {
  console.error(e);
  let timer = 0;
  const go = () => { clearTimeout(timer); window.removeEventListener("online", go); if (box.isConnected) again(); };
  const box = h("div", { class: "warn-box failed", role: "alert" }, h("p", {}, `${what} could not be loaded. ${e && e.message ? e.message : e}`), h("button", { onclick: go }, "Try again"));
  fill(el, box);
  if (e instanceof ConnectionError || (e && e.away)) { timer = setTimeout(go, 5000); window.addEventListener("online", go); }
}

/** What is wrong with a form stands under the field that is meant, which gets the focus, or else beside the button, until the form is sent again. */
export function complaint() {
  const home = h("div"), box = h("div", { class: "complaint", role: "alert", id: `c${Math.random().toString(36).slice(2)}` });
  let marked = null;
  const say = (message, field = null) => {
    if (marked) { marked.removeAttribute("aria-invalid"); marked.removeAttribute("aria-describedby"); marked = null; }
    fill(box, message ? h("p", { class: "warn-box error" }, message) : null);
    if (!message) return;
    if (field) (field.closest("label") || field).after(box); else home.append(box);
    if (field) { marked = field; field.setAttribute("aria-invalid", "true"); field.setAttribute("aria-describedby", box.id); field.focus(); }
    else box.scrollIntoView({ block: "nearest" });
  };
  home.append(box);
  return { el: home, say, clear: () => say("") };
}

const typed = new Map();
/** A field whose text is still there when somebody comes back to the page, until it was sent or the page is loaded anew. */
export function kept(key, el) {
  if (typed.has(key)) el.value = typed.get(key);
  el.addEventListener("input", () => typed.set(key, el.value));
  return el;
}
/** Sent, or another person signs in: everything whose key begins like this is gone. */
export function drop(prefix = "") { for (const k of [...typed.keys()]) if (k.startsWith(prefix)) typed.delete(k); }

/** Copy text. A browser allows that only on a safe address; over plain http the text is shown, chosen, for the person to copy. */
export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast("Copied"); return true; } catch { /* no safe address, or not allowed */ }
  const area = h("textarea", { rows: 10, readonly: true, class: "mono", "aria-label": "Text to copy", value: text });
  setTimeout(() => { area.focus(); area.select(); });
  await modal("Copy this text", h("div", {}, h("p", { class: "muted small" }, "The browser does not let this page copy, because its address is not a safe one (https or this computer). The text is chosen: press Ctrl+C, or ⌘C on a Mac."), area));
  return false;
}

/** ``actions``: buttons with a label. One with ``run`` does something first; the dialog, with everything typed into it, stays open until that
 * succeeded (it returns true). */
export function modal(title, body, actions = [], { close: leaveLabel = "Close" } = {}) {
  return new Promise((resolve) => {
    const root = document.getElementById("modal-root");
    const opener = document.activeElement === document.body ? null : describe(document.activeElement);
    const gone = () => close(null); // the page behind has changed: Back, or another address
    const close = (v) => {
      window.removeEventListener("hashchange", gone);
      const inside = overlay.contains(document.activeElement) || document.activeElement === document.body;
      overlay.remove();
      if (inside) comeBack(opener); // somebody who uses the keyboard goes on where they were
      resolve(v);
    };
    const press = async (a, button) => {
      if (a.run) {
        button.disabled = true;
        try { if (!(await a.run())) return; } catch (e) { errorToast(e); return; } finally { button.disabled = false; }
        if (!overlay.isConnected) return; // closed meanwhile
      }
      close(a.value !== undefined ? a.value : a.label);
    };
    // What was typed is not thrown away by a click beside the dialog or a key, if the dialog is there to save it.
    const typed = new Set(); // what the page itself has filled in is no loss
    const edited = () => [...typed].some((t) => t.value !== before.get(t));
    const leave = async () => { if (!edited() || (await confirmDialog("Discard your text?", "What you wrote in this dialog is not saved.", "Discard", true))) close(null); };
    let pressed = null; // selecting text can end outside of the dialog: only a click that also began there counts
    const overlay = h("div", { class: "modal-overlay", onpointerdown: (e) => { pressed = e.target; },
      onmousedown: (e) => { if (e.target === overlay) e.preventDefault(); }, onclick: (e) => { if (e.target === overlay && pressed === overlay) leave(); } },
      h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": title },
        h("h2", {}, title),
        h("div", { class: "modal-body" }, body),
        h("div", { class: "modal-actions" },
          ...actions.map((a) => h("button", { class: a.class || "", onclick: (e) => press(a, e.currentTarget) }, a.label)),
          h("button", { class: "leave", onclick: leave }, leaveLabel))));
    const texts = actions.length ? "textarea, input:not([type=checkbox], [type=radio], [type=file], [type=password])" : "textarea";
    const before = new Map([...overlay.querySelectorAll(texts)].map((t) => [t, t.value]));
    overlay.addEventListener("input", (e) => { if (before.has(e.target)) typed.add(e.target); });
    overlay.addEventListener("keydown", (e) => {
      if (e.key === "Escape") leave();
      if (e.repeat && ["Enter", " "].includes(e.key) && e.target.localName === "button") e.preventDefault(); // the key that opened the dialog is still held down
      if (e.key !== "Tab") return;
      // The page behind is covered: the keyboard stays in the dialog.
      const all = [...overlay.querySelectorAll("a[href], button, input, select, textarea, summary")].filter((x) => !x.disabled && x.getClientRects().length);
      const end = e.shiftKey ? all[0] : all.at(-1);
      if (document.activeElement === end) { e.preventDefault(); (e.shiftKey ? all.at(-1) : all[0]).focus(); }
    });
    root.append(overlay);
    window.addEventListener("hashchange", gone);
    // What cannot be undone must not be one careless key away: there the way back is chosen first.
    const first = overlay.querySelector("input, textarea, select") || (actions.some((a) => (a.class || "").includes("danger")) ? overlay.querySelector(".leave") : overlay.querySelector("button"));
    first.focus();
  });
}

/** A button that opens a list of further actions. ``items``: `{label, run, danger}`, or null for one that does not apply. */
export function menu(label, items, { title = "More actions", align = "left" } = {}) {
  let list = null;
  const button = h("button", { class: "link menu-button", "aria-haspopup": "menu", "aria-expanded": "false", title, "aria-label": title, onclick: () => (list ? close(true) : open()) }, label);
  const box = h("span", { class: "menu-box" }, button);
  const outside = (e) => { if (!box.contains(e.target)) close(false); };
  function close(back) {
    if (!list) return;
    list.remove();
    list = null;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside, true);
    if (back && button.isConnected) button.focus();
  }
  function open() {
    list = h("div", { class: `menu ${align}`, role: "menu", onkeydown: (e) => {
      const all = [...list.children], at = all.indexOf(document.activeElement);
      if (e.key === "Escape") { e.stopPropagation(); close(true); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); all[(at + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length].focus(); }
      else if (e.key === "Tab") close(false);
    } }, items.filter(Boolean).map((i) => h("button", { class: i.danger ? "danger" : "", role: "menuitem", onclick: () => { close(true); i.run(); } }, i.label)));
    box.append(list);
    if (list.getBoundingClientRect().right > window.innerWidth - 4) list.classList.replace("left", "right");
    if (list.getBoundingClientRect().bottom > window.innerHeight - 4) list.classList.add("up");
    button.setAttribute("aria-expanded", "true");
    document.addEventListener("pointerdown", outside, true);
    list.firstElementChild.focus();
  }
  return box;
}

export async function confirmDialog(title, message, okLabel = "Confirm", danger = false) {
  const r = await modal(title, h("p", {}, message), [{ label: okLabel, value: true, class: danger ? "danger" : "primary" }], { close: danger ? "Go back" : "Close" });
  return r === true;
}

export async function prompt(title, label, initial = "", { multiline = false, type = "text" } = {}) {
  const input = multiline ? h("textarea", { rows: 6, value: initial }) : h("input", { type, value: initial });
  if (!multiline) input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); input.closest(".modal").querySelector(".modal-actions button").click(); } });
  const r = await modal(title, h("label", {}, label, input), [{ label: "OK", value: "ok", class: "primary" }]);
  return r === "ok" ? input.value : null;
}

export function fmtTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  return d.toLocaleString();
}

export function fmtBytes(n) {
  if (n === null || n === undefined) return "";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n.toFixed(i ? 1 : 0)} ${u[i]}`;
}

export function select(options, value, attrs = {}) {
  const s = h("select", attrs);
  for (const o of options) {
    const opt = h("option", { value: o.value }, o.label);
    if (o.value === value) opt.selected = true;
    if (o.disabled) opt.disabled = true;
    s.append(opt);
  }
  return s;
}

export function badge(text, kind = "") { return h("span", { class: `badge ${kind}` }, text); }

export function statusBadge(status) {
  const kind = { complete: "ok", completed: "ok", applied: "ok", healthy: "ok", active: "ok",
    error: "error", failed: "error", interrupted: "warn", cancelled: "warn", stale: "warn", paused: "warn",
    budget_exhausted: "warn", streaming: "info", running: "info", proposed: "info", pending: "info",
    pending_approval: "warn", queued: "info", rejected: "muted", reverted: "muted", timeout: "error", oom: "error" }[status] || "";
  return badge(String(status).replaceAll("_", " "), kind);
}

export const CLASSIFICATIONS = ["public", "private", "sensitive", "local_only"];
