// Keeps the place of somebody who works with the keyboard. Parts of a page are drawn again whenever something has changed; the control that had
// the focus is then gone, and the browser would go on from the top of the page. Here the same control is looked for in what was drawn instead.
const PATIENCE_MS = 1500; // after this, the nearest part that is still there gets the focus

let last = null; // where the focus was: a description, because the element itself may be gone
let timer = 0;

const label = (el) => (el.labels && el.labels[0] ? [...el.labels[0].childNodes].filter((n) => !n.contains(el)).map((n) => n.textContent).join(" ").trim() : "");
const nameOf = (el) => el.dataset.key || el.getAttribute("aria-label") || label(el) || (el.localName === "select" ? "" : (el.textContent || "").trim().slice(0, 80)) || el.title || el.placeholder || "";
const kindOf = (el) => `${el.localName} ${el.type || ""} ${el.getAttribute("role") || ""}`;
const shown = (el) => el.getClientRects().length > 0;
const usable = (el) => shown(el) && !el.disabled;

/** What tells the row of a list from its neighbours: the name of what it shows, or else its first words. And the named parts that a control is in. */
const rowOf = (el) => { const r = el.closest("[data-row], tr, li, article, details, .provider-card, .card"); return r ? r.dataset.row || r.dataset.provider || r.dataset.service || r.dataset.id || r.id || r.getAttribute("aria-label") || (r.textContent || "").trim().slice(0, 40) : ""; };
function partsOf(el, root) {
  const names = [];
  for (let e = el.parentElement; e && e !== root; e = e.parentElement) if (e.hasAttribute("aria-label")) names.push(e.getAttribute("aria-label"));
  return names.join(" / ");
}
const alike = (root, d) => [...root.querySelectorAll(d.tag)].filter((x) => shown(x) && kindOf(x) === d.kind && nameOf(x) === d.name && partsOf(x, root) === d.parts);

export function describe(el) {
  const root = el && el.closest && el.closest(".modal, #view");
  if (!root) return null;
  const d = { el, root, tag: el.localName, kind: kindOf(el), name: nameOf(el), parts: partsOf(el, root), row: rowOf(el), chain: [], since: 0 };
  for (let e = el.parentElement; e && e !== root; e = e.parentElement) d.chain.push(e);
  const same = alike(root, d), near = same.filter((x) => rowOf(x) === d.row);
  return Object.assign(d, { nth: near.indexOf(el), near: near.length, count: same.length });
}

/** The same control in the new drawing. If that is not certain, none: a key pressed again must not hit "Reject" of another row, also not if it is
 * the only one that is left. A field or a link does nothing by itself, so for them the only one of its kind is enough. */
function find(d) {
  if (!d.root.isConnected || !d.name) return null;
  const all = alike(d.root, d), near = all.filter((x) => rowOf(x) === d.row);
  if (near.length === d.near) return near[d.nth] || null;
  return d.tag !== "button" && all.length === 1 && d.count < 2 ? all[0] : null;
}

function put(el, from) {
  el.focus({ preventScroll: true });
  if (from && from !== el && "selectionStart" in el && el.value === from.value) { try { el.setSelectionRange(from.selectionStart, from.selectionEnd); } catch { /* a field without a caret */ } }
}

function look() {
  const now = document.activeElement;
  if (!last || (now && now !== document.body)) return;
  if (last.el.isConnected && (last.el.disabled || !shown(last.el))) return; // it works on what was asked, and comes back or is replaced
  if (last.el.isConnected) { put(last.el); return; }
  const again = find(last);
  if (again && usable(again)) { put(again, last.el); return; }
  if (!last.since) { last.since = 1; clearTimeout(timer); timer = setTimeout(settle, PATIENCE_MS, last); }
}

/** The control does not exist any more, for example because the decision was taken: go on from where it was. */
function settle(d) {
  if (d !== last || (document.activeElement && document.activeElement !== document.body)) return;
  look();
  if (document.activeElement !== document.body || d.el.isConnected || !d.root.isConnected) return;
  const part = d.chain.find((e) => e.isConnected && shown(e)) || d.root;
  last = null;
  if (!part.hasAttribute("tabindex")) part.setAttribute("tabindex", "-1");
  part.focus({ preventScroll: true });
}

/** After a dialog was closed: back to what had opened it, also if that was drawn again meanwhile. */
export function comeBack(d) {
  if (!d) return;
  if (d.el.isConnected && usable(d.el)) { d.el.focus(); return; }
  last = d;
  look();
}

/** Another page is shown: nothing of the old one is looked for. */
export function forget() { last = null; clearTimeout(timer); }

/** Arrow keys in a row of tabs, or in anything else whose members have one role. The chosen one is the only stop for the Tab key. */
export function tabKeys(strip) {
  strip.addEventListener("keydown", (e) => {
    const all = [...strip.querySelectorAll("[role=tab]")], at = all.indexOf(e.target);
    const to = { ArrowRight: (at + 1) % all.length, ArrowLeft: (at + all.length - 1) % all.length, Home: 0, End: all.length - 1 }[e.key];
    if (at < 0 || to === undefined) return;
    e.preventDefault();
    all[to].focus();
    all[to].click();
  });
  return strip;
}

document.addEventListener("focusin", (e) => { last = describe(e.target); });
document.addEventListener("pointerdown", () => { last = null; }, true); // whoever clicks somewhere has left the place on purpose; a click on a control sets it again
new MutationObserver(look).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled", "hidden"] });
