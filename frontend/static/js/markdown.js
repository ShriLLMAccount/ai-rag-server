// Safe Markdown renderer: builds DOM nodes directly (never innerHTML), so model output and
// retrieved documents cannot inject markup or scripts. Supports the common subset used by LLMs.
import { highlightInto } from "./highlight.js";

const SAFE_URL = /^(https?:\/\/|mailto:|#)/i;

function text(t) { return document.createTextNode(t); }

function el(tag, cls) { const e = document.createElement(tag); if (cls) e.className = cls; return e; }

const INLINE = [
  { re: /`([^`\n]+)`/, make: (m) => { const c = el("code"); c.textContent = m[1]; return c; } },
  { re: /\*\*([^*\n][^*]*?)\*\*/, make: (m, ctx) => wrap("strong", m[1], ctx) },
  { re: /__([^_\n][^_]*?)__/, make: (m, ctx) => wrap("strong", m[1], ctx) },
  { re: /(?<![\w*])\*([^*\n]+)\*(?![\w*])/, make: (m, ctx) => wrap("em", m[1], ctx) },
  { re: /(?<![\w_])_([^_\n]+)_(?![\w_])/, make: (m, ctx) => wrap("em", m[1], ctx) },
  { re: /~~([^~\n]+)~~/, make: (m, ctx) => wrap("del", m[1], ctx) },
  { re: /\[([^\]\n]+)\]\(([^)\s]+)\)/, make: (m, ctx) => link(m[1], m[2], ctx) },
  { re: /\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\](?!\()/, make: (m, ctx) => citations(m[1], ctx) },
];

function wrap(tag, inner, ctx) { const e = el(tag); renderInline(inner, e, ctx); return e; }

function link(label, url, ctx) {
  if (!SAFE_URL.test(url)) return text(`${label} (${url})`);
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

function citations(list, ctx) {
  const frag = document.createDocumentFragment();
  for (const n of list.split(/\s*[,;]\s*/)) frag.append(citation(n, ctx));
  return frag;
}

function citation(n, ctx) {
  if (!ctx || !ctx.onCitation) return text(`[${n}]`);
  // Whether this occurrence was confirmed; undefined while streaming and for answers that were never checked.
  const state = ctx.citationState ? ctx.citationState(Number(n)) : undefined;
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

export function renderMarkdown(src, ctx = {}) {
  const frag = document.createDocumentFragment();
  const lines = String(src || "").replace(/\r\n?/g, "\n").split("\n");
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
      frag.append(codeBlock(body.join("\n"), lang, ctx));
      continue;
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
    if (/^\s*>/.test(line)) {
      flushPara();
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) { q.push(lines[i].replace(/^\s*>\s?/, "")); i++; }
      const bq = el("blockquote");
      bq.append(renderMarkdown(q.join("\n"), ctx));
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
