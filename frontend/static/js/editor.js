// The text editor of the code view: a plain text field, so that keyboards, screen readers and phones work as everywhere, with
// line numbers and colours behind it, find and replace, and an undo of its own that also covers changes made by a button.
import { highlightInto } from "./highlight.js";
import { h, toast } from "./ui.js";

const LINE = 19.5;
const COMMENT = { python: "#", bash: "#", yaml: "#", toml: "#", sql: "--", js: "//", ts: "//", go: "//", rust: "//", java: "//", c: "//" };
const COLOURS_UP_TO = 300_000; // characters; longer files are shown without colours
const JOIN_MS = 1200;

/** What differs between two texts, as one replacement: `[at, removed, inserted]`. */
export function change(a, b) {
  let at = 0;
  const most = Math.min(a.length, b.length);
  while (at < most && a[at] === b[at]) at++;
  let end = 0;
  while (end < most - at && a[a.length - 1 - end] === b[b.length - 1 - end]) end++;
  return [at, a.slice(at, a.length - end), b.slice(at, b.length - end)];
}

/** Steps back and forth through the changes of one file. Lives with the file, not with the field that shows it. */
export class History {
  constructor() { this.back = []; this.forth = []; this.size = 0; }

  add(before, after, selBefore, selAfter, joins = false) {
    const [at, del, ins] = change(before, after);
    if (!del && !ins) return;
    this.forth = [];
    const last = this.back.at(-1), t = Date.now();
    if (joins && last && last.joins && t - last.t < JOIN_MS && !del && !last.del && last.at + last.ins.length === at && !/\n/.test(ins)) {
      last.ins += ins;
      last.after = selAfter;
      last.t = t;
      return;
    }
    this.back.push({ at, del, ins, before: selBefore, after: selAfter, t, joins });
    this.size += del.length + ins.length;
    while (this.size > 20_000_000 || this.back.length > 2000) { const old = this.back.shift(); this.size -= old.del.length + old.ins.length; }
  }

  /** The text one step back or forth and where the cursor was, or null. */
  step(text, forth) {
    const s = (forth ? this.forth : this.back).pop();
    if (!s) return null;
    (forth ? this.back : this.forth).push(s);
    s.joins = false;
    const [gone, come] = forth ? [s.del, s.ins] : [s.ins, s.del];
    return { text: text.slice(0, s.at) + come + text.slice(s.at + gone.length), sel: forth ? s.after : s.before };
  }
}

export class Editor {
  /** ``file``: {path, text, top, left, history}; its text is kept up to date. ``onChange`` is called after every change. */
  constructor(file, lang, { onChange, onSave, readOnly = false }) {
    Object.assign(this, { file, lang, onChange });
    file.history = file.history || new History();
    this.gutter = h("pre", { class: "gutter", "aria-hidden": "true" });
    this.colours = h("pre", { class: "highlight-layer", "aria-hidden": "true" }, h("code"));
    const ta = this.field = h("textarea", { class: "editor", spellcheck: "false", wrap: "off", autocapitalize: "off", autocomplete: "off", "aria-label": `Editor for ${file.path}`, value: file.text });
    ta.readOnly = readOnly;
    this.where = h("span", { class: "muted small", "aria-label": "Position" });
    this.el = h("div", { class: "editor-pane" }, this.findBar(), h("div", { class: "editor-grid" }, this.gutter, h("div", { class: "editor-stack" }, this.colours, ta)));
    this.lines = 0;
    this.before = [0, 0];
    ta.addEventListener("beforeinput", (e) => {
      if (e.inputType === "historyUndo" || e.inputType === "historyRedo") { e.preventDefault(); this.undo(e.inputType === "historyRedo"); return; }
      this.before = [ta.selectionStart, ta.selectionEnd];
    });
    ta.addEventListener("input", (e) => {
      file.history.add(file.text, ta.value, this.before, [ta.selectionStart, ta.selectionEnd], e.inputType === "insertText");
      this.changed();
    });
    ta.addEventListener("scroll", () => { this.gutter.scrollTop = file.top = ta.scrollTop; this.colours.scrollTop = ta.scrollTop; this.colours.scrollLeft = file.left = ta.scrollLeft; });
    ta.addEventListener("select", () => this.showWhere());
    for (const ev of ["keyup", "click", "focus"]) ta.addEventListener(ev, () => this.showWhere());
    this.el.addEventListener("keydown", (e) => {
      const ctrl = (e.ctrlKey || e.metaKey) && !e.altKey, key = e.key.toLowerCase();
      if (ctrl && key === "s") { e.preventDefault(); onSave(); }
      else if (ctrl && key === "f") { e.preventDefault(); this.openFind(); }
      else if (ctrl && key === "h") { e.preventDefault(); this.openFind(true); }
      else if (ctrl && key === "g") { e.preventDefault(); this.askLine(); }
      else if (e.key === "F3") { e.preventDefault(); this.next(e.shiftKey ? -1 : 1); }
      else if (e.target !== ta) return;
      else if (ctrl && key === "z") { e.preventDefault(); this.undo(e.shiftKey); }
      else if (ctrl && key === "y") { e.preventDefault(); this.undo(true); }
      else if (ctrl && e.key === "/") { e.preventDefault(); this.comment(); }
      else if (e.key === "Tab" && !ctrl && !e.altKey && !ta.readOnly && !this.leaving) { e.preventDefault(); this.indent(e.shiftKey); }
      else if (e.key === "Enter" && !ctrl && !e.shiftKey && !e.isComposing && !ta.readOnly) this.newLine(e);
      // Whoever uses only the keyboard has to be able to leave the field: Escape, then Tab.
      this.leaving = e.key === "Escape";
    });
    this.draw();
  }

  /** After the element was put into the page: only then can it be scrolled. */
  shown() { [this.field.scrollTop, this.field.scrollLeft] = [this.file.top || 0, this.file.left || 0]; this.showWhere(); }

  set readOnly(v) { this.field.readOnly = v; }

  changed() { this.file.text = this.field.value; this.draw(); this.showWhere(); this.onChange(); }

  draw() {
    const text = this.field.value, n = text.split("\n").length;
    if (n !== this.lines) { this.lines = n; this.gutter.textContent = Array.from({ length: n }, (_, i) => i + 1).join("\n"); }
    const colour = () => {
      this.waiting = 0;
      const code = this.colours.firstChild, now = this.field.value;
      code.replaceChildren();
      if (now.length < COLOURS_UP_TO) highlightInto(code, now + "\n", this.lang); else code.textContent = now;
      this.mark();
    };
    // In a long file the colours follow when the keys rest for a moment; the letters themselves have to appear at once.
    clearTimeout(this.waiting);
    if (text.length < 20_000 || !this.file.typed) colour(); else { this.colours.firstChild.textContent = text; this.waiting = setTimeout(colour, 150); }
    this.file.typed = true;
  }

  /** Replace the text from here, for example by a button. It can be undone like something that was typed. */
  set(text, start, end = start) {
    const ta = this.field, before = [ta.selectionStart, ta.selectionEnd], top = ta.scrollTop;
    if (text === ta.value) { ta.setSelectionRange(start, end); return; }
    this.file.history.add(ta.value, text, before, [start, end]);
    ta.value = text;
    ta.setSelectionRange(start, end);
    ta.scrollTop = top;
    this.changed();
  }

  undo(forth = false) {
    if (this.field.readOnly) return;
    const r = this.file.history.step(this.field.value, forth);
    if (!r) return;
    this.field.value = r.text;
    this.field.setSelectionRange(...r.sel);
    this.changed();
    this.see(r.sel[0]);
  }

  /** The whole lines that are selected: `[from, to]`. */
  block() {
    const t = this.field.value, { selectionStart: a, selectionEnd: b } = this.field;
    const from = t.lastIndexOf("\n", a - 1) + 1, last = b > a && t[b - 1] === "\n" ? b - 1 : b, to = t.indexOf("\n", last);
    return [from, to < 0 ? t.length : to];
  }

  unit() { return /^\t/m.test(this.field.value) ? "\t" : /^ {2}\S/m.test(this.field.value) && !/^ {4}\S/m.test(this.field.value.replace(/^ {2}\S.*$/gm, "")) ? "  " : "    "; }

  indent(out) {
    const { selectionStart: a, selectionEnd: b, value: t } = this.field, unit = this.unit();
    if (!out && !t.slice(a, b).includes("\n")) { this.set(t.slice(0, a) + unit + t.slice(b), a + unit.length); return; }
    const [from, to] = this.block();
    const lines = t.slice(from, to).split("\n").map((x) => (out ? x.replace(/^(\t| {1,4})/, "") : x ? unit + x : x)).join("\n");
    this.set(t.slice(0, from) + lines + t.slice(to), from, from + lines.length);
  }

  comment() {
    const sign = COMMENT[this.lang];
    if (!sign || this.field.readOnly) return;
    const t = this.field.value, [from, to] = this.block(), all = t.slice(from, to).split("\n"), some = all.filter((x) => x.trim());
    const on = some.length && some.every((x) => x.trimStart().startsWith(sign));
    const at = Math.min(...some.map((x) => /^\s*/.exec(x)[0].length));
    const lines = all.map((x) => (!x.trim() ? x : on ? x.replace(new RegExp(`^(\\s*)${sign} ?`), "$1") : `${x.slice(0, at)}${sign} ${x.slice(at)}`)).join("\n");
    this.set(t.slice(0, from) + lines + t.slice(to), from, from + lines.length);
  }

  newLine(e) {
    const { selectionStart: a, selectionEnd: b, value: t } = this.field;
    const line = t.slice(t.lastIndexOf("\n", a - 1) + 1, a), pad = /^[ \t]*/.exec(line)[0] + (/[:{([]\s*$/.test(line) ? this.unit() : "");
    if (!pad) return;
    e.preventDefault();
    this.set(`${t.slice(0, a)}\n${pad}${t.slice(b)}`, a + 1 + pad.length);
    this.see(a + 1);
  }

  // -- places ---------------------------------------------------------------------------------------------------
  lineOf(at) { return this.field.value.slice(0, at).split("\n").length; }

  /** The selected lines `[first, last]`, or null if nothing is selected. */
  selectedLines() {
    const { selectionStart: a, selectionEnd: b, value: t } = this.field;
    return a === b ? null : [this.lineOf(a), this.lineOf(t[b - 1] === "\n" ? b - 1 : b)];
  }

  showWhere() {
    const { selectionStart: a, selectionEnd: b, value: t } = this.field;
    this.where.textContent = `Line ${this.lineOf(a)}, column ${a - t.lastIndexOf("\n", a - 1)}${b > a ? ` (${b - a} selected)` : ""}`;
  }

  see(at) {
    const y = (this.lineOf(at) - 1) * LINE, ta = this.field;
    if (y < ta.scrollTop + LINE || y > ta.scrollTop + ta.clientHeight - 3 * LINE) ta.scrollTop = Math.max(0, y - ta.clientHeight / 3);
  }

  goto(line) {
    const t = this.field.value, all = t.split("\n"), n = Math.max(1, Math.min(line, all.length));
    const from = all.slice(0, n - 1).join("\n").length + (n > 1 ? 1 : 0);
    this.field.focus();
    this.field.setSelectionRange(from, from + all[n - 1].length);
    this.see(from);
    this.showWhere();
  }

  async askLine() {
    const { prompt } = await import("./ui.js");
    const n = await prompt("Go to line", `Line (1 to ${this.lines})`, String(this.lineOf(this.field.selectionStart)), { type: "number" });
    if (n) this.goto(Number(n));
  }

  // -- find and replace -----------------------------------------------------------------------------------------
  findBar() {
    this.want = h("input", { type: "search", placeholder: "Find", "aria-label": "Find in this file", oninput: () => this.search(true) });
    this.instead = h("input", { type: "text", placeholder: "Replace with", "aria-label": "Replace with" });
    this.exact = h("input", { type: "checkbox", onchange: () => this.search(true) });
    this.pattern = h("input", { type: "checkbox", onchange: () => this.search(true) });
    this.found = h("span", { class: "small muted", role: "status" });
    this.want.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); this.next(e.shiftKey ? -1 : 1); } });
    this.instead.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); this.replace(); } });
    this.replacing = h("div", { class: "row wrap" }, this.instead, h("button", { onclick: () => this.replace() }, "Replace"), h("button", { onclick: () => this.replaceAll() }, "Replace all"));
    this.bar = h("div", { class: "find-bar", hidden: true, role: "search", onkeydown: (e) => { if (e.key === "Escape") { e.stopPropagation(); this.closeFind(); } } },
      h("div", { class: "row wrap" }, this.want, h("button", { title: "Previous (Shift+Enter)", "aria-label": "Previous", onclick: () => this.next(-1) }, "↑"), h("button", { title: "Next (Enter)", "aria-label": "Next", onclick: () => this.next(1) }, "↓"), this.found,
        h("label", { class: "inline small" }, this.exact, " Same case"), h("label", { class: "inline small" }, this.pattern, " Pattern"), h("span", { class: "spacer" }), h("button", { class: "link", onclick: () => this.closeFind() }, "Close")),
      this.replacing);
    this.hits = [];
    return this.bar;
  }

  openFind(replace = false) {
    const { selectionStart: a, selectionEnd: b, value: t } = this.field;
    const marked = t.slice(a, b);
    if (marked && !marked.includes("\n") && document.activeElement === this.field) this.want.value = marked;
    this.bar.hidden = false;
    this.replacing.hidden = this.field.readOnly;
    (replace && !this.field.readOnly && this.want.value ? this.instead : this.want).focus();
    this.want.select();
    this.search();
  }

  closeFind() { this.bar.hidden = true; this.hits = []; this.mark(); this.field.focus(); }

  expression() {
    const w = this.want.value;
    if (!w) return null;
    try { return new RegExp(this.pattern.checked ? w : w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), `gm${this.exact.checked ? "" : "i"}`); } catch { return undefined; }
  }

  search(move = false) {
    const re = this.expression();
    this.hits = [];
    if (re) for (const m of this.field.value.matchAll(re)) { if (m[0]) this.hits.push([m.index, m.index + m[0].length]); if (this.hits.length >= 10_000) break; }
    this.found.textContent = re === undefined ? "not a valid pattern" : !re ? "" : this.hits.length ? `${this.hits.length} found` : "nothing found";
    this.mark();
    if (move && this.hits.length) this.go(Math.max(0, this.hits.findIndex(([a]) => a >= this.field.selectionStart)), false);
  }

  go(i, focus = false) {
    const [a, b] = this.hits[i];
    this.field.setSelectionRange(a, b);
    this.see(a);
    this.found.textContent = `${i + 1} of ${this.hits.length}`;
    this.mark(i);
    if (focus) this.field.focus();
  }

  next(way) {
    if (this.bar.hidden) { this.openFind(); return; }
    this.search();
    if (!this.hits.length) return;
    const { selectionStart: a, selectionEnd: b } = this.field;
    const at = way > 0 ? this.hits.findIndex(([x]) => x >= b) : this.hits.findLastIndex(([, y]) => y <= a);
    this.go(at < 0 ? (way > 0 ? 0 : this.hits.length - 1) : at);
  }

  text(hit) { // $1 in a pattern stands for what its first bracket found
    const old = this.field.value.slice(...hit);
    if (!this.pattern.checked) return this.instead.value;
    const re = this.expression();
    re.lastIndex = 0;
    return old.replace(new RegExp(re.source, re.flags.replace("g", "")), this.instead.value);
  }

  replace() {
    if (this.field.readOnly) return;
    this.search();
    const { selectionStart: a, selectionEnd: b, value: t } = this.field, hit = this.hits.find(([x, y]) => x === a && y === b);
    if (hit) { const by = this.text(hit); this.set(t.slice(0, a) + by + t.slice(b), a, a + by.length); this.field.setSelectionRange(a + by.length, a + by.length); }
    this.next(1);
  }

  replaceAll() {
    if (this.field.readOnly) return;
    this.search();
    const t = this.field.value, n = this.hits.length;
    if (!n) return;
    let out = "", at = 0;
    for (const hit of this.hits) { out += t.slice(at, hit[0]) + this.text(hit); at = hit[1]; }
    this.set(out + t.slice(at), 0);
    this.search();
    toast(`${n} replaced. Undo brings them back.`, "ok");
  }

  /** Show all matches behind the text, where the browser can do that. */
  mark(current = -1) {
    if (!window.Highlight || !CSS.highlights) return;
    CSS.highlights.delete("found");
    CSS.highlights.delete("found-now");
    if (this.bar.hidden || !this.hits.length) return;
    const walk = document.createTreeWalker(this.colours.firstChild, NodeFilter.SHOW_TEXT), ranges = [], here = [];
    let node = walk.nextNode(), from = 0;
    this.hits.slice(0, 1000).forEach(([a, b], i) => {
      const r = document.createRange();
      const seek = (x, end) => { while (node && (end ? from + node.length < x : from + node.length <= x)) { from += node.length; node = walk.nextNode(); } return node ? [node, x - from] : null; };
      const s = seek(a, false);
      if (!s) return;
      r.setStart(...s);
      const e = seek(b, true);
      if (!e) return;
      r.setEnd(...e);
      (i === current ? here : ranges).push(r);
    });
    CSS.highlights.set("found", new window.Highlight(...ranges));
    CSS.highlights.set("found-now", new window.Highlight(...here));
  }
}

/** The lines that differ between two texts, as a unified difference. Good enough for a look; the server makes its own for a decision. */
export function textDiff(path, a, b, context = 3) {
  if (a === b) return "";
  const x = a.split("\n"), y = b.split("\n");
  let top = 0, end = 0;
  while (top < x.length && top < y.length && x[top] === y[top]) top++;
  while (end < x.length - top && end < y.length - top && x[x.length - 1 - end] === y[y.length - 1 - end]) end++;
  const p = x.slice(top, x.length - end), q = y.slice(top, y.length - end), ops = [];
  if (p.length * q.length > 4_000_000) ops.push(...p.map((l) => ["-", l]), ...q.map((l) => ["+", l]));
  else { // the longest common part, by a table
    const w = q.length + 1, table = new Uint32Array((p.length + 1) * w);
    for (let i = p.length - 1; i >= 0; i--) for (let j = q.length - 1; j >= 0; j--) table[i * w + j] = p[i] === q[j] ? table[(i + 1) * w + j + 1] + 1 : Math.max(table[(i + 1) * w + j], table[i * w + j + 1]);
    let i = 0, j = 0;
    while (i < p.length || j < q.length) {
      if (i < p.length && j < q.length && p[i] === q[j]) { ops.push([" ", p[i]]); i++; j++; }
      else if (i < p.length && (j >= q.length || table[(i + 1) * w + j] >= table[i * w + j + 1])) ops.push(["-", p[i++]]);
      else ops.push(["+", q[j++]]);
    }
  }
  const all = [...x.slice(Math.max(0, top - context), top).map((l) => [" ", l]), ...ops, ...(end ? x.slice(x.length - end, x.length - end + context).map((l) => [" ", l]) : [])];
  const out = [`--- a/${path}`, `+++ b/${path}`];
  let la = Math.max(0, top - context) + 1, lb = la, hunk = [], quiet = 0;
  const flush = () => {
    const cut = hunk.slice(0, hunk.length - Math.max(0, quiet - context));
    const n = (s) => cut.filter(([k]) => k !== s).length;
    if (cut.some(([k]) => k !== " ")) out.push(`@@ -${hunk.la},${n("+")} +${hunk.lb},${n("-")} @@`, ...cut.map(([k, l]) => k + l));
    hunk = [];
    quiet = 0;
  };
  for (const [k, l] of all) {
    if (!hunk.length) [hunk.la, hunk.lb] = [la, lb];
    hunk.push([k, l]);
    quiet = k === " " ? quiet + 1 : 0;
    if (k !== "+") la++;
    if (k !== "-") lb++;
    if (quiet > 2 * context) { const [na, nb] = [la, lb], keep = hunk.slice(-context); flush(); hunk = keep; [hunk.la, hunk.lb] = [na - context, nb - context]; quiet = context; }
  }
  flush();
  return out.join("\n");
}
