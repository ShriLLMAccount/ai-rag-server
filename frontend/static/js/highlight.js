// Minimal, dependency-free syntax highlighter. Produces <span> tokens via textContent only.
const KW = {
  python: "and as assert async await break class continue def del elif else except False finally for from global if import in is lambda None nonlocal not or pass raise return True try while with yield match case self",
  js: "await break case catch class const continue debugger default delete do else export extends false finally for function if import in instanceof let new null return super switch this throw true try typeof undefined var void while with yield async of",
  ts: "abstract any as async await boolean break case catch class const constructor continue declare default delete do else enum export extends false finally for from function if implements import in instanceof interface is keyof let namespace never new null number object private protected public readonly return string super switch symbol this throw true try type typeof undefined unknown var void while",
  go: "break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var nil true false",
  rust: "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
  java: "abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally float for if implements import instanceof int interface long native new null package private protected public return short static super switch synchronized this throw throws transient true false try void volatile while",
  c: "auto break case char const continue default do double else enum extern float for goto if inline int long register return short signed sizeof static struct switch typedef union unsigned void volatile while class namespace template typename public private protected virtual nullptr true false new delete",
  bash: "if then else elif fi for while do done case esac in function return local export readonly set unset echo exit",
  yaml: "true false null yes no on off",
  toml: "true false",
  sql: "select from where insert into values update set delete create table index view drop alter add join left right inner outer on group by order having limit offset as and or not null is in like primary key foreign references",
};
const ALIAS = { py: "python", javascript: "js", jsx: "js", mjs: "js", typescript: "ts", tsx: "ts", golang: "go", rs: "rust",
  cpp: "c", "c++": "c", h: "c", hpp: "c", cs: "java", kotlin: "java", sh: "bash", shell: "bash", zsh: "bash", console: "bash", yml: "yaml", ini: "toml", cfg: "toml" };
const SETS = {};
for (const [k, v] of Object.entries(KW)) SETS[k] = new Set(v.split(" "));

function lineComment(lang) {
  return { python: "#", bash: "#", yaml: "#", toml: "#", sql: "--" }[lang] || (lang ? "//" : null);
}

export function highlightInto(codeEl, code, langRaw) {
  const lang = ALIAS[(langRaw || "").toLowerCase()] || (langRaw || "").toLowerCase();
  const kws = SETS[lang];
  if (!kws && lang !== "json") { codeEl.textContent = code; return; }
  const lc = lineComment(lang);
  const blockC = ["js", "ts", "go", "rust", "java", "c", "sql"].includes(lang);
  const span = (cls, t) => { const s = document.createElement("span"); s.className = cls; s.textContent = t; return s; };
  let i = 0;
  let plain = "";
  const flush = () => { if (plain) { codeEl.append(document.createTextNode(plain)); plain = ""; } };
  const n = code.length;
  while (i < n) {
    const ch = code[i];
    if (lc && code.startsWith(lc, i)) {
      const end = code.indexOf("\n", i);
      const stop = end < 0 ? n : end;
      flush(); codeEl.append(span("tok-com", code.slice(i, stop))); i = stop; continue;
    }
    if (blockC && code.startsWith("/*", i)) {
      const end = code.indexOf("*/", i + 2);
      const stop = end < 0 ? n : end + 2;
      flush(); codeEl.append(span("tok-com", code.slice(i, stop))); i = stop; continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      const triple = lang === "python" && code.startsWith(ch.repeat(3), i);
      const q = triple ? ch.repeat(3) : ch;
      let j = i + q.length;
      while (j < n && !code.startsWith(q, j)) { if (code[j] === "\\") j++; if (!triple && q !== "`" && code[j] === "\n") break; j++; }
      j = Math.min(n, j + q.length);
      flush(); codeEl.append(span("tok-str", code.slice(i, j))); i = j; continue;
    }
    if (/[0-9]/.test(ch) && !/[\w]/.test(code[i - 1] || "")) {
      const m = /^(0x[0-9a-fA-F_]+|\d[\d_]*(\.\d+)?([eE][+-]?\d+)?)/.exec(code.slice(i, i + 40));
      if (m) { flush(); codeEl.append(span("tok-num", m[0])); i += m[0].length; continue; }
    }
    if (/[A-Za-z_$]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[\w$]/.test(code[j])) j++;
      const word = code.slice(i, j);
      const isKw = kws && (kws.has(word) || (lang === "sql" && kws.has(word.toLowerCase())));
      if (isKw) { flush(); codeEl.append(span("tok-kw", word)); }
      else if (code[j] === "(") { flush(); codeEl.append(span("tok-fn", word)); }
      else plain += word;
      i = j; continue;
    }
    plain += ch;
    i++;
  }
  flush();
}
