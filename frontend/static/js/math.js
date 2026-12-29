// Formulas: a small part of TeX, drawn with MathML, which browsers know by themselves. Nodes are built one by one, never from
// text as markup. Whatever is not known here is shown as it was written: a formula that looks right but is not would be worse.
const NS = "http://www.w3.org/1998/Math/MathML";

const LETTERS = { alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ϵ", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ", vartheta: "ϑ", iota: "ι",
  kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", varpi: "ϖ", rho: "ρ", varrho: "ϱ", sigma: "σ", varsigma: "ς", tau: "τ", upsilon: "υ", phi: "ϕ",
  varphi: "φ", chi: "χ", psi: "ψ", omega: "ω", Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Upsilon: "Υ", Phi: "Φ", Psi: "Ψ",
  Omega: "Ω", infty: "∞", partial: "∂", nabla: "∇", ell: "ℓ", hbar: "ℏ", emptyset: "∅", varnothing: "∅", Re: "ℜ", Im: "ℑ", aleph: "ℵ", imath: "ı", jmath: "ȷ" };
const SIGNS = { cdot: "⋅", times: "×", div: "÷", pm: "±", mp: "∓", ast: "∗", star: "⋆", circ: "∘", bullet: "∙", oplus: "⊕", otimes: "⊗", odot: "⊙", leq: "≤", le: "≤",
  geq: "≥", ge: "≥", neq: "≠", ne: "≠", approx: "≈", equiv: "≡", sim: "∼", simeq: "≃", cong: "≅", propto: "∝", ll: "≪", gg: "≫", in: "∈", notin: "∉", ni: "∋",
  subset: "⊂", subseteq: "⊆", supset: "⊃", supseteq: "⊇", cup: "∪", cap: "∩", setminus: "∖", land: "∧", wedge: "∧", lor: "∨", vee: "∨", neg: "¬", lnot: "¬",
  forall: "∀", exists: "∃", nexists: "∄", to: "→", rightarrow: "→", leftarrow: "←", leftrightarrow: "↔", Rightarrow: "⇒", Leftarrow: "⇐", Leftrightarrow: "⇔",
  implies: "⟹", iff: "⟺", mapsto: "↦", longrightarrow: "⟶", uparrow: "↑", downarrow: "↓", perp: "⊥", parallel: "∥", mid: "∣", nmid: "∤", vdash: "⊢", models: "⊨",
  dots: "…", ldots: "…", cdots: "⋯", vdots: "⋮", ddots: "⋱", colon: ":", angle: "∠", triangle: "△", top: "⊤", bot: "⊥", prime: "′", dagger: "†",
  langle: "⟨", rangle: "⟩", lfloor: "⌊", rfloor: "⌋", lceil: "⌈", rceil: "⌉", lVert: "‖", rVert: "‖", Vert: "‖", lvert: "|", rvert: "|", vert: "|",
  "{": "{", "}": "}", "|": "‖", "%": "%", "&": "&", "#": "#", _: "_", $: "$" };
const BIG = { sum: "∑", prod: "∏", coprod: "∐", int: "∫", iint: "∬", iiint: "∭", oint: "∮", bigcup: "⋃", bigcap: "⋂", bigoplus: "⨁", bigotimes: "⨂" };
const NAMES = new Set(["sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "exp", "log", "ln", "lg", "det", "dim", "ker",
  "deg", "gcd", "hom", "arg", "Pr"]);
const LIMITS = new Set(["lim", "max", "min", "sup", "inf", "limsup", "liminf", "argmax", "argmin"]);
const SPACES = { ",": "0.17em", ":": "0.22em", ";": "0.28em", "!": "-0.17em", " ": "0.25em", quad: "1em", qquad: "2em" };
const ACCENTS = { hat: "^", widehat: "^", bar: "¯", overline: "¯", tilde: "~", widetilde: "~", vec: "→", dot: "˙", ddot: "¨" };
const BOXES = { matrix: ["", ""], pmatrix: ["(", ")"], bmatrix: ["[", "]"], Bmatrix: ["{", "}"], vmatrix: ["|", "|"], Vmatrix: ["‖", "‖"], cases: ["{", ""],
  aligned: ["", ""], align: ["", ""], "align*": ["", ""], gathered: ["", ""], array: ["", ""], smallmatrix: ["", ""] };
const STYLE = { mathbf: "bold", boldsymbol: "bold", bm: "bold", mathbb: "double", mathcal: "script", mathrm: "normal", operatorname: "normal", mathit: "", mathsf: "normal" };
const DOUBLE = { C: "ℂ", H: "ℍ", N: "ℕ", P: "ℙ", Q: "ℚ", R: "ℝ", Z: "ℤ" };
const SCRIPT = { B: "ℬ", E: "ℰ", F: "ℱ", H: "ℋ", I: "ℐ", L: "ℒ", M: "ℳ", R: "ℛ" };
const MAX = 4000, DEEP = 40;

class Unknown extends Error {}

function m(tag, attrs, ...children) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  for (const c of children) e.append(c);
  return e;
}

const row = (nodes) => (nodes.length === 1 ? nodes[0] : m("mrow", null, ...nodes));

class Reader {
  constructor(src, display) { this.s = src; this.i = 0; this.display = display; this.depth = 0; }

  skip() { while (/\s/.test(this.s[this.i] || "")) this.i++; }

  command() { // after the backslash
    const w = /^[A-Za-z]+\*?/.exec(this.s.slice(this.i));
    const name = w ? w[0].replace(/\*$/, "") : this.s[this.i];
    if (name === undefined) throw new Unknown("end");
    this.i += name.length;
    return name;
  }

  raw() { // {text} without reading it
    this.skip();
    if (this.s[this.i] !== "{") { const c = this.s[this.i++]; if (!c) throw new Unknown("end"); return c; }
    const from = ++this.i;
    for (let open = 1; this.i < this.s.length; this.i++) {
      if (this.s[this.i] === "\\") { this.i++; continue; }
      if (this.s[this.i] === "{") open++;
      else if (this.s[this.i] === "}" && --open === 0) return this.s.slice(from, this.i++);
    }
    throw new Unknown("}");
  }

  group() { // one argument
    this.skip();
    if (this.s[this.i] === "{") { this.i++; const out = this.list("}"); this.expect("}"); return row(out); }
    const a = this.atom();
    if (!a) throw new Unknown("argument");
    return a;
  }

  expect(c) { this.skip(); if (this.s[this.i] !== c) throw new Unknown(c); this.i++; }

  list(end) { // up to a closing sign, which is left standing
    if (++this.depth > DEEP) throw new Unknown("depth");
    const out = [];
    for (;;) {
      this.skip();
      const rest = this.s.slice(this.i);
      if (!rest) break;
      if (rest[0] === "}" || rest[0] === "&") break;
      if (end === "]" && rest[0] === "]") break;
      if (/^\\(\\|right(?![A-Za-z])|end(?![A-Za-z]))/.test(rest)) break;
      const base = this.atom();
      if (base) out.push(this.scripts(base));
    }
    this.depth--;
    return out;
  }

  scripts(base) {
    let sub = null, sup = null;
    for (;;) {
      this.skip();
      const c = this.s[this.i];
      if (c === "_" && !sub) { this.i++; sub = this.group(); }
      else if (c === "^" && !sup) { this.i++; sup = this.group(); }
      else if (c === "'" && !sup) { let n = 0; while (this.s[this.i] === "'") { n++; this.i++; } sup = m("mo", null, "′".repeat(n)); }
      else break;
    }
    if (!sub && !sup) return base;
    const over = base._limits && this.display;
    if (sub && sup) return m(over ? "munderover" : "msubsup", null, base, sub, sup);
    if (sub) return m(over ? "munder" : "msub", null, base, sub);
    return m(over ? "mover" : "msup", null, base, sup);
  }

  bracket() { // after \left or \right
    this.skip();
    let c = this.s[this.i++];
    if (c === "\\") { const n = this.command(); c = SIGNS[n]; }
    if (!c || !"()[]{}|.⟨⟩⌊⌋⌈⌉‖/".includes(c)) throw new Unknown("bracket");
    return c === "." ? "" : c;
  }

  atom() {
    this.skip();
    const c = this.s[this.i++];
    if (c === "{") { const out = this.list("}"); this.expect("}"); return row(out.length ? out : [m("mrow")]); }
    if (c === "\\") return this.named(this.command());
    if (/[0-9]/.test(c)) {
      const more = /^[0-9]*(?:,[0-9]{3}(?![0-9]))*(?:\.[0-9]+)?/.exec(this.s.slice(this.i))[0];
      this.i += more.length;
      return m("mn", null, c + more);
    }
    if (/\p{L}/u.test(c)) return m("mi", null, c);
    if (c === "~") return m("mspace", { width: "0.33em" });
    if (c === "-") return m("mo", null, "−");
    if (c === "*") return m("mo", null, "∗");
    if ("([".includes(c)) return m("mo", { stretchy: "false", form: "prefix" }, c);
    if (")]".includes(c)) return m("mo", { stretchy: "false", form: "postfix" }, c);
    if ("+=<>,;:!|/.?\"@`".includes(c) || c.charCodeAt(0) > 127) return m("mo", c === "|" ? { stretchy: "false" } : null, c);
    throw new Unknown(c);
  }

  named(n) {
    if (Object.hasOwn(LETTERS, n)) return m("mi", null, LETTERS[n]);
    if (Object.hasOwn(SPACES, n)) return m("mspace", { width: SPACES[n] });
    if (Object.hasOwn(SIGNS, n)) return m("mo", "{}|".includes(n) || /^[lr]?(angle|floor|ceil|vert)/i.test(n) ? { stretchy: "false" } : null, SIGNS[n]);
    if (Object.hasOwn(BIG, n)) { const e = m("mo", this.display ? { largeop: "true" } : null, BIG[n]); e._limits = !/int/.test(n); return e; }
    if (NAMES.has(n) || LIMITS.has(n)) { const e = m("mi", { mathvariant: "normal" }, n.replace(/^arg(max|min)$/, "arg $1")); e._limits = LIMITS.has(n); return e; }
    if (/^[dt]?frac$/.test(n)) return m("mfrac", null, this.group(), this.group());
    if (/^[dt]?binom$/.test(n)) return m("mrow", null, m("mo", null, "("), m("mfrac", { linethickness: "0" }, this.group(), this.group()), m("mo", null, ")"));
    if (n === "sqrt") {
      this.skip();
      if (this.s[this.i] !== "[") return m("msqrt", null, this.group());
      this.i++;
      const degree = row(this.list("]"));
      this.expect("]");
      return m("mroot", null, this.group(), degree);
    }
    if (Object.hasOwn(ACCENTS, n)) return m("mover", { accent: "true" }, this.group(), m("mo", { stretchy: String(/over|wide/.test(n)) }, ACCENTS[n]));
    if (n === "underline") return m("munder", null, this.group(), m("mo", { stretchy: "true" }, "_"));
    if (n === "underbrace" || n === "overbrace") { const e = m(n === "underbrace" ? "munder" : "mover", null, this.group(), m("mo", { stretchy: "true" }, n === "underbrace" ? "⏟" : "⏞")); e._limits = true; return e; }
    if (n === "overset" || n === "stackrel") { const over = this.group(); return m("mover", null, this.group(), over); }
    if (n === "underset") { const under = this.group(); return m("munder", null, this.group(), under); }
    if (/^(text|textbf|textit|textrm|mbox)$/.test(n)) return m("mtext", null, this.raw().replace(/ /g, "\u00a0"));
    if (Object.hasOwn(STYLE, n)) return this.styled(STYLE[n]);
    if (n === "left") {
      const open = this.bracket(), inner = this.list();
      if (!/^\\right(?![A-Za-z])/.test(this.s.slice(this.i))) throw new Unknown("right");
      this.i += 6;
      const close = this.bracket();
      return m("mrow", null, open ? m("mo", { stretchy: "true", form: "prefix" }, open) : "", ...inner, close ? m("mo", { stretchy: "true", form: "postfix" }, close) : "");
    }
    if (n === "begin") return this.table();
    if (/^(big|Big|bigg|Bigg)[lr]?$/.test(n)) return m("mo", { stretchy: "false" }, this.bracket());
    if (["displaystyle", "textstyle", "limits", "nolimits", "nonumber"].includes(n)) return null;
    throw new Unknown(n);
  }

  styled(kind) {
    const text = this.raw();
    if (!/^[\p{L}\p{N} ,.\-*\\]*$/u.test(text)) throw new Unknown("style");
    if (kind === "double" || kind === "script") {
      const known = kind === "double" ? DOUBLE : SCRIPT;
      if (![...text].every((c) => known[c] || /[A-Z]/.test(c))) throw new Unknown("style");
      const at = kind === "double" ? 0x1d538 : 0x1d49c;
      return row([...text].map((c) => m("mi", null, known[c] || String.fromCodePoint(at + c.charCodeAt(0) - 65))));
    }
    if (text.startsWith("\\")) { const inner = new Reader(text, this.display).list(); return m("mstyle", kind === "bold" ? { style: "font-weight: bold" } : null, ...inner); }
    const e = /^[\d.,]+$/.test(text) ? m("mn", null, text) : m("mi", { mathvariant: "normal" }, text.replace(/ /g, "\u00a0"));
    if (kind === "bold") e.setAttribute("style", "font-weight: bold");
    if (kind === "") e.removeAttribute("mathvariant");
    return e;
  }

  table() {
    const name = this.raw(), box = Object.hasOwn(BOXES, name) ? BOXES[name] : null;
    if (!box) throw new Unknown(name);
    if (name === "array") this.raw();
    const rows = [[]];
    for (;;) {
      rows.at(-1).push(m("mtd", null, ...this.list()));
      this.skip();
      const rest = this.s.slice(this.i);
      if (rest[0] === "&") { this.i++; continue; }
      if (rest.startsWith("\\\\")) { this.i += 2; rows.push([]); continue; }
      const end = /^\\end\s*\{([^}]*)\}/.exec(rest);
      if (!end || end[1] !== name) throw new Unknown("end");
      this.i += end[0].length;
      break;
    }
    if (rows.at(-1).length === 1 && !rows.at(-1)[0].childNodes.length) rows.pop();
    const kind = /align|cases/.test(name) ? name.replace("*", "") : "";
    const t = m("mtable", { class: `math-${kind || "plain"}`, displaystyle: String(/align|gather/.test(name)) }, ...rows.map((r) => m("mtr", null, ...r)));
    return m("mrow", null, box[0] ? m("mo", { stretchy: "true", form: "prefix" }, box[0]) : "", t, box[1] ? m("mo", { stretchy: "true", form: "postfix" }, box[1]) : "");
  }
}

/** A <math> element, or null if there is something in it that is not known here. */
export function formula(src, display) {
  if (!src.trim() || src.length > MAX) return null;
  try {
    const r = new Reader(src, display), out = r.list();
    if (r.i < r.s.length) return null;
    const e = m("math", display ? { display: "block" } : null, m("semantics", null, m("mrow", null, ...out), m("annotation", { encoding: "application/x-tex" }, src.trim())));
    return e;
  } catch (e) {
    if (e instanceof Unknown) return null;
    throw e;
  }
}
