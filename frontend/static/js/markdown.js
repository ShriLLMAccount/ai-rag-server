// Safe Markdown renderer: builds DOM nodes directly (never innerHTML), so model output and
// retrieved documents cannot inject markup or scripts. Supports the common subset used by LLMs.
import { highlightInto } from "./highlight.js";
import { formula } from "./math.js";

const SAFE_URL = /^(https?:\/\/|mailto:|#)/i;

function text(t) { return document.createTextNode(t); }

function el(tag, cls) { const e = document.createElement(tag); if (cls) e.className = cls; return e; }

// Citations the server checked are replaced by these private-use characters around their index in `ctx.marks`, so that
// each one is drawn with its own result, and nothing else is drawn as a citation.
const MARK = /\uE000(\d+)\uE001/;

// $...$ only where it is a formula and not a price: nothing blank inside the signs, and no digit behind the second one.
const INLINE = [
  { re: /`([^`\n]+)`/, make: (m, ctx) => { const c = el("code"); c.textContent = unmark(m[1], ctx); return c; } },
  { re: /\\\((.+?)\\\)/, make: (m, ctx) => math(m[1], false, m[0], ctx) },
  { re: /\$\$([^$\n]+)\$\$/, make: (m, ctx) => math(m[1], false, m[0], ctx) },
  { re: /(?<![\\$\w])\$(?![\s$])([^$\n]*[^$\s\\])\$(?![\w$])/, make: (m, ctx) => math(m[1], false, m[0], ctx) },
  { re: MARK, make: (m, ctx) => marked(ctx.marks[Number(m[1])], ctx) },
  { re: /\*\*([^*\n][^*]*?)\*\*/, make: (m, ctx) => wrap("strong", m[1], ctx) },
  { re: /__([^_\n][^_]*?)__/, make: (m, ctx) => wrap("strong", m[1], ctx) },
  { re: /(?<![\w*])\*([^*\n]+)\*(?![\w*])/, make: (m, ctx) => wrap("em", m[1], ctx) },
  { re: /(?<![\w_])_([^_\n]+)_(?![\w_])/, make: (m, ctx) => wrap("em", m[1], ctx) },
  { re: /~~([^~\n]+)~~/, make: (m, ctx) => wrap("del", m[1], ctx) },
  { re: /\[([^\]\n]+)\]\(([^)\s]+)\)/, make: (m, ctx) => link(m[1], m[2], ctx) },
  { re: /\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\()/, make: (m, ctx) => citations(m[1], ctx) },
];

function math(src, display, whole, ctx) {
  const e = formula(unmark(src, ctx), display);
  if (e) return e;
  if (!display && !/\\[A-Za-z]|[\^_]/.test(src)) return text(unmark(whole, ctx)); // two prices in one sentence
  const c = el("code", "tex");
  c.textContent = unmark(whole, ctx);
  c.title = "This formula is shown as it was written";
  return c;
}

function wrap(tag, inner, ctx) { const e = el(tag); renderInline(inner, e, ctx); return e; }

function link(label, rawUrl, ctx) {
  const url = unmark(rawUrl, ctx);
  if (!SAFE_URL.test(url)) {
    const frag = document.createDocumentFragment();
    renderInline(label, frag, ctx);
    frag.append(text(` (${url})`));
    return frag;
  }
  const a = el("a");
  a.href = url;
  a.rel = "noopener noreferrer nofollow";
  if (!url.startsWith("#")) a.target = "_blank";
  renderInline(label, a, ctx);
  return a;
}

const CITE_TITLES = {
  confirmed: "The source states this", unconfirmed: "The source was provided, but it was not confirmed that it states this",
  invalid: "The model named a source that does not exist",
};

/** Replace the checked citations (`[number, state, start, end]`, offsets in code points) by placeholders. */
function withMarks(src, ctx) {
  const chars = Array.from(src.replace(/[\uE000\uE001]/g, "\uFFFD"));
  const marks = [];
  let out = "";
  let pos = 0;
  for (const [n, state, start, end] of ctx.citationStates) {
    const last = marks.at(-1);
    if (last && last.start === start) { last.items.push([n, state]); continue; } // [1, 2]
    if (start < pos || end > chars.length) continue;
    out += `${chars.slice(pos, start).join("")}\uE000${marks.length}\uE001`;
    marks.push({ start, items: [[n, state]], raw: chars.slice(start, end).join("") });
    pos = end;
  }
  return { text: out + chars.slice(pos).join(""), marks };
}

/** Inside code and addresses a marker is just text. */
function unmark(s, ctx) {
  return ctx && ctx.marks ? s.replace(new RegExp(MARK, "g"), (_, i) => ctx.marks[Number(i)].raw) : s;
}

function marked(mark, ctx) {
  const frag = document.createDocumentFragment();
  for (const [n, state] of mark.items) frag.append(citation(n, ctx, state));
  return frag;
}

function citations(list, ctx) {
  if (ctx && ctx.marks) return text(`[${list}]`); // the server did not read this as a citation, for example `row[1]`
  const frag = document.createDocumentFragment();
  for (const n of list.split(/\s*[,;]\s*/)) frag.append(citation(n, ctx));
  return frag;
}

/** `state`: whether this occurrence was confirmed; undefined while streaming and for answers that were never checked. */
function citation(n, ctx, state) {
  if (!ctx || !ctx.onCitation) return text(`[${n}]`);
  const b = el("button", state ? `cite ${state}` : "cite");
  b.type = "button";
  b.textContent = `[${n}]`;
  b.title = `Source ${n}. ${CITE_TITLES[state] || "Not checked"}`;
  b.addEventListener("click", () => ctx.onCitation(Number(n)));
  return b;
}

export function renderInline(src, parent, ctx) {
  let rest = src;
  while (rest.length) {
    let best = null;
    for (const tok of INLINE) {
      const m = tok.re.exec(rest);
      if (m && (best === null || m.index < best.m.index)) best = { m, tok };
    }
    if (!best) { parent.append(text(rest)); break; }
    if (best.m.index > 0) parent.append(text(rest.slice(0, best.m.index)));
    parent.append(best.tok.make(best.m, ctx));
    rest = rest.slice(best.m.index + best.m[0].length);
  }
}

function isTableSep(line) { return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/.test(line); }

function splitRow(line) {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|")) s = s.slice(0, -1);
  return s.split("|").map((c) => c.trim());
}

export function renderMarkdown(source, context = {}) {
  let src = String(source || "");
  let ctx = context;
  if (ctx.citationStates && !ctx.marks) {
    const m = withMarks(src, ctx);
    src = m.text;
    ctx = { ...ctx, marks: m.marks };
  }
  const frag = document.createDocumentFragment();
  const lines = src.replace(/\r\n?/g, "\n").split("\n");
  let i = 0;
  let para = [];
  const flushPara = () => {
    if (!para.length) return;
    const p = el("p");
    para.forEach((ln, idx) => { if (idx) p.append(el("br")); renderInline(ln, p, ctx); });
    frag.append(p);
    para = [];
  };
  while (i < lines.length) {
    const line = lines[i];
    const fence = /^\s*(```+|~~~+)\s*([\w+#.-]*)/.exec(line);
    if (fence) {
      flushPara();
      const marker = fence[1];
      const lang = fence[2] || "";
      const body = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(marker)) { body.push(lines[i]); i++; }
      i++; // closing fence (or EOF while streaming)
      frag.append(codeBlock(unmark(body.join("\n"), ctx), lang, ctx));
      continue;
    }
    const tex = /^\s*(\$\$|\\\[)(.*)$/.exec(line);
    if (tex) {
      const end = tex[1] === "$$" ? "$$" : "\\]";
      const body = [tex[2]];
      let j = i;
      while (!body.at(-1).includes(end) && j + 1 < lines.length && j - i < 60 && lines[j + 1].trim()) body.push(lines[++j]);
      const at = body.at(-1).indexOf(end);
      if (at >= 0 && !body.at(-1).slice(at + 2).trim()) {
        flushPara();
        body[body.length - 1] = body.at(-1).slice(0, at);
        const box = el("div", "formula");
        box.append(math(body.join("\n"), true, lines.slice(i, j + 1).join("\n"), ctx));
        frag.append(box);
        i = j + 1;
        continue;
      }
    }
    const hd = /^(#{1,6})\s+(.*)$/.exec(line);
    if (hd) {
      flushPara();
      const e = el(`h${Math.min(6, hd[1].length + 2)}`);
      renderInline(hd[2], e, ctx);
      frag.append(e);
      i++;
      continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flushPara(); frag.append(el("hr")); i++; continue; }
    if (/^\s*>/.test(line) && (ctx.depth || 0) < 20) { // a line of three thousand signs would end the drawing of the whole conversation
      flushPara();
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) { q.push(lines[i].replace(/^\s*>\s?/, "")); i++; }
      const bq = el("blockquote");
      bq.append(renderMarkdown(q.join("\n"), { ...ctx, depth: (ctx.depth || 0) + 1 }));
      frag.append(bq);
      continue;
    }
    const li = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/.exec(line);
    if (li) {
      flushPara();
      const ordered = /\d/.test(li[2]);
      const list = el(ordered ? "ol" : "ul");
      while (i < lines.length) {
        const m = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/.exec(lines[i]);
        if (!m || /\d/.test(m[2]) !== ordered) break;
        const item = el("li");
        const task = /^\[([ xX])\]\s+(.*)$/.exec(m[3]);
        if (task) {
          const cb = el("input");
          cb.type = "checkbox"; cb.disabled = true; cb.checked = task[1] !== " ";
          item.append(cb, text(" "));
          renderInline(task[2], item, ctx);
        } else {
          renderInline(m[3], item, ctx);
        }
        i++;
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^(\s*)([-*+]|\d{1,9}[.)])\s+/.test(lines[i])) {
          item.append(el("br"));
          renderInline(lines[i].trim(), item, ctx);
          i++;
        }
        list.append(item);
      }
      frag.append(list);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      flushPara();
      const table = el("table");
      const thead = el("thead");
      const tr = el("tr");
      for (const c of splitRow(line)) { const th = el("th"); renderInline(c, th, ctx); tr.append(th); }
      thead.append(tr);
      table.append(thead);
      const tbody = el("tbody");
      i += 2;
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        const r = el("tr");
        for (const c of splitRow(lines[i])) { const td = el("td"); renderInline(c, td, ctx); r.append(td); }
        tbody.append(r);
        i++;
      }
      table.append(tbody);
      const wrapDiv = el("div", "table-wrap");
      wrapDiv.append(table);
      frag.append(wrapDiv);
      continue;
    }
    if (!line.trim()) { flushPara(); i++; continue; }
    para.push(line);
    i++;
  }
  flushPara();
  return frag;
}

function codeBlock(code, lang, ctx) {
  const wrapEl = el("div", "codeblock");
  const bar = el("div", "codebar");
  const label = el("span", "muted");
  label.textContent = lang || "text";
  const copy = el("button", "link");
  copy.type = "button";
  copy.textContent = "Copy";
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(code); copy.textContent = "Copied"; } catch { copy.textContent = "Copy failed"; }
    setTimeout(() => { copy.textContent = "Copy"; }, 1500);
  });
  bar.append(label, copy);
  if (ctx && ctx.codeActions) for (const a of ctx.codeActions(code, lang)) bar.append(a);
  const pre = el("pre");
  const c = el("code");
  highlightInto(c, code, lang);
  pre.append(c);
  wrapEl.append(bar, pre);
  return wrapEl;
}
