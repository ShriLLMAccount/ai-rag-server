// Administration of model providers and of the embedding model: what is set up, what of it is proven, and what may leave the computer.
import { del, get, post, put } from "./api.js";
import { refreshProviders } from "./app.js";
import { CLASSIFICATIONS, badge, clear, confirmDialog, errorToast, fmtTime, h, modal, select, toast } from "./ui.js";

const STATE_KIND = { verified: "ok", reachable: "info", manual: "info", simulated: "muted", disabled: "muted", unknown: "", rate_limited: "warn",
  quota: "warn", undecided: "warn", blocked: "muted", no_credential: "error", auth_failed: "error", offline: "error", charged: "error", unusable: "error" };
const KINDS = { openai_compatible: "OpenAI-compatible", gemini: "Gemini", ollama: "Ollama", batch_export: "notebook, by hand", worker_pool: "notebook workers",
  simulated: "simulated" };
const LEVELS = [["configured", "Configured"], ["reachable", "Reachable"], ["authenticated", "Authentication verified"], ["model_found", "Model discovered"],
  ["generation", "Generation verified"], ["embeddings", "Embeddings verified"]];

export function providerBadge(p) {
  const s = p.status || { state: "unknown", label: "Not checked yet" };
  return badge(s.label, STATE_KIND[s.state] || "");
}

const host = (p) => { try { return new URL(p.base_url).host; } catch { return ""; } };

/** Where a text goes that is sent to this provider, in words. */
export function destination(p) {
  if (p.kind === "simulated") return "Nothing is sent anywhere.";
  if (p.kind === "batch_export") return "You carry it to a notebook yourself, as a file.";
  if (p.kind === "worker_pool") return "It goes to notebooks that you started and enrolled.";
  if (p.locality === "local") return "Stays on this computer.";
  return p.locality === "private_remote" ? `Goes to another computer of yours: ${host(p)}` : `Leaves your network: ${host(p)}`;
}

const pause = (s) => (s < 120 ? `${s} seconds` : s < 7200 ? `${Math.round(s / 60)} minutes` : `${Math.round(s / 3600)} hours`);

function refused(s) {
  const why = s.last_error || ((s.levels || {}).authenticated || {}).detail || "";
  if (/\(403\b|may answer but not list/.test(why)) return `The provider refused access: ${why.replace(/\.$/, "")}.`;
  return "The provider refused the key. A changed key needs a restart of AIRAG before it is used.";
}

/** What a person can do about the state that a provider is in; empty if there is nothing to do. */
export function nextStep(p) {
  const s = p.status || {}, ref = String((p.config || {}).api_key_ref || "");
  switch (s.state) {
    case "no_credential": return !ref ? "Its key is not set. Only an administrator of this installation can do that." : `The server has no value for ${ref.replace(/^env:/, "")}. Put it into the file .env of this installation (or the environment of the server) and restart AIRAG. It is never entered here.`;
    case "auth_failed": return refused(s);
    case "offline": return `${((s.levels || {}).reachable || {}).detail || p.availability.last_error || "It does not answer."} Other providers are not affected.`;
    case "rate_limited": return `The provider asked to wait${s.retry_in_s ? `: about ${pause(s.retry_in_s)}` : ""}. Ask again after that; no other provider is used instead.`;
    case "quota": return `${p.availability.last_error || "The quota is used up."} No other provider is used instead.`;
    case "charged": return `${s.last_error || "It reported a cost, although only free models may be used."} Nothing more is sent to it. Look at your account there, and confirm that under Costs; saving the entry again changes nothing about it.`;
    case "unusable": return `${s.last_error || "Its settings are wrong."} Correct them ${p.managed_by === "config" ? "in the configuration file" : "under Edit"}. Other providers are not affected.`;
    case "undecided": return `Nothing is sent to it yet. ${p.managed_by === "config" ? "Set free_only or may_cost for it in the configuration file" : "Choose under Edit"} whether requests may cost money.`;
    case "blocked": return `${s.last_error || "It is not connected."}`;
    case "reachable": return "The server answers, but no answer of a model has been seen yet. Use Test.";
    case "unknown": return "Use Test to find out whether it works.";
    case "simulated": return "Prepared text of this application, for trying out the interface. No model is involved.";
    case "manual": return "Answers arrive when you import the result of a job. See Batch jobs.";
    default: return "";
  }
}

function levels(p) {
  const l = (p.status || {}).levels;
  if (!l || p.kind === "simulated") return null;
  const word = { yes: "yes", no: "no", unknown: "not checked" }, mark = { yes: "✓", no: "✕", unknown: "?" };
  return h("ul", { class: "levels", "aria-label": "What is verified" }, LEVELS.filter(([k]) => l[k] && l[k].state !== "none").map(([k, label]) => {
    const v = l[k], when = v.checked_at && v.state !== "unknown" && k !== "reachable" ? `${v.origin === "use" ? "in use" : "tested"} ${fmtTime(v.checked_at)}` : "";
    return h("li", { class: v.state, title: [v.detail, when].filter(Boolean).join(" · ") || null }, h("span", { "aria-hidden": "true" }, mark[v.state]), ` ${label}: ${word[v.state]}`,
      v.model ? h("span", { class: "muted" }, ` (${v.model})`) : null);
  }));
}

const CAPS = { chat: "Chat", streaming: "Answers arrive in pieces", cancellation: "Stop an answer", model_discovery: "Lists its models", usage_reporting: "Reports token counts",
  embeddings: "Embeddings", structured_output: "Answers in a given form", tools: "Tool calls", vision: "Image input", json_mode: "Free-form JSON", batch: "Jobs by hand",
  max_context: "Context", max_output: "Longest answer", model_available: "Model is in the list" };
const SOURCES = { tested: "tested", reported: "stated by the server", configured: "set by you", adapter: "part of this application", default: "assumed", not_implemented: "not implemented",
  unknown: "not known" };

function capabilities(p) {
  const r = p.capability_report;
  if (!r) return null;
  const val = (c) => (c.value !== undefined ? (c.value ? `${c.value} tokens` : "not known") : c.supported === true ? "yes" : c.supported === false ? "no" : "not known");
  const tested = Object.values(r).filter((c) => c.source === "tested").length;
  return h("details", {}, h("summary", { class: "small" }, `What ${(p.status || {}).model || "it"} can do`, h("span", { class: "muted" }, tested ? ` · ${tested} tested` : " · nothing tested yet")),
    h("div", { class: "table-wrap" }, h("table", { class: "grid small" },
      h("thead", {}, h("tr", {}, ...["", "", "How this is known", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, Object.keys(CAPS).filter((k) => r[k]).map((k) => h("tr", {}, h("td", {}, CAPS[k]), h("td", {}, val(r[k])),
        h("td", {}, SOURCES[r[k].source] || r[k].source, r[k].checked_at ? h("span", { class: "muted" }, ` ${fmtTime(r[k].checked_at)}`) : null),
        h("td", { class: "muted" }, r[k].detail || "")))))));
}

function modelList(p) {
  const ms = (p.models || []).map((m) => {
    if (typeof m === "string") return m;
    const bits = [m.context_length ? `${m.context_length} tokens` : null, m.free === true ? "free" : m.free === false ? "PAID" : null].filter(Boolean);
    return bits.length ? `${m.id} (${bits.join(", ")})` : m.id;
  });
  return ms.length ? ms.slice(0, 12).join(", ") + (ms.length > 12 ? ` … +${ms.length - 12}` : "") : "none known";
}

export const modelIds = (p) => (p ? (p.models || []).map((m) => (typeof m === "string" ? m : m.id)) : []);
let lists = 0;
/** A text field that suggests the models that the provider lists. ``ids``: a function, because the provider can change. */
function modelInput(ids, attrs = {}) {
  const list = h("datalist", { id: `models-${++lists}` });
  const input = h("input", { list: list.id, autocomplete: "off", ...attrs });
  const refill = () => clear(list).append(...ids().slice(0, 300).map((m) => h("option", { value: m })));
  refill();
  return { input, list, refill };
}

/** What is known about the cost of today's requests, in words. Unknown is a word of its own, not zero. */
export function costWords(c) {
  if (!c) return "";
  const usd = (v) => `$${v > 0 && v < 0.01 ? v.toFixed(6) : v < 1 ? v.toFixed(4) : v.toFixed(2)}`, n = (k) => (c[k] || {}).requests || 0;
  return [n("confirmed_zero") ? `${n("confirmed_zero")} reported as free` : "", n("advertised_zero") ? `${n("advertised_zero")} listed as free` : "",
    n("reported") ? `${usd(c.reported.usd)} reported for ${n("reported")}` : "", n("estimated") ? `about ${usd(c.estimated.usd)} for ${n("estimated")} (from list prices)` : "",
    n("reserved") ? `${n("reserved")} on the way` : "", n("refused") ? `${n("refused")} refused` : "", n("unknown") ? `${n("unknown")} with unknown cost` : ""].filter(Boolean).join(", ");
}

function costLine(p) {
  const words = costWords(p.costs_today);
  return words ? h("p", { class: "small muted" }, `Costs today: ${words}. `, h("a", { href: "#/admin/costs" }, "Look at them")) : null;
}

export async function viewProviders(body, again) {
  const providers = await refreshProviders();
  const edit = (p) => editProvider(p, again, providers);
  body.append(h("p", { class: "muted" }, "Models answer through providers. A provider only receives data whose classification you approved for it, and no other one steps in unless a conversation names it as a fallback. Keys stay in the environment of the server; here you only name them."),
    h("div", { class: "row wrap" }, h("button", { class: "primary", onclick: () => edit(null) }, "Add provider"),
      h("a", { href: "#/admin/embeddings" }, "Choose the embedding model")));
  for (const p of providers) {
    const next = nextStep(p), bad = ["no_credential", "auth_failed", "offline", "charged", "unusable", "undecided"].includes((p.status || {}).state), own = p.managed_by !== "config";
    body.append(h("section", { class: "card", dataset: { provider: p.id } },
      h("div", { class: "row wrap" }, h("h3", {}, p.display_name), providerBadge(p), badge(KINDS[p.kind] || p.kind, "muted"),
        h("code", { class: "small muted" }, p.id), own ? null : badge("from the configuration file", "muted")),
      next ? h("p", { class: `small wrap-any ${bad ? "error" : ""}` }, next) : null,
      p.notice ? h("p", { class: "warn-box small wrap-any" }, p.notice, own ? ". Look at it under Edit and save it, if that is right." : ". Set locality in the configuration file.") : null,
      levels(p),
      h("p", { class: "small" }, "May receive: ", p.approved_classifications.length ? p.approved_classifications.map((c) => badge(c)) : badge("nothing", "warn"), " ", h("span", { class: "muted" }, destination(p)),
        p.cost_rule === "free_only" ? [" ", badge("only what is listed as free", "ok")] : p.cost_rule === "may_cost" ? [" ", badge("requests may cost money", "warn")] : null),
      costLine(p),
      capabilities(p),
      h("p", { class: "small muted wrap-any" }, `Models: ${modelList(p)} · today ${p.usage_today.requests || 0} requests, ${p.usage_today.errors || 0} errors`,
        (p.config || {}).daily_request_limit ? ` (limit ${p.config.daily_request_limit})` : "", p.pool ? ` · ${p.pool.active_workers} active worker(s)` : ""),
      h("div", { class: "row wrap" },
        p.enabled && p.kind !== "batch_export" ? h("button", { onclick: () => testProvider(p, again) }, "Test…") : null,
        p.enabled && !["batch_export", "simulated"].includes(p.kind) ? h("button", { title: "Asks for the list of models. Sends no text.", onclick: async () => {
          try {
            const r = await post(`/api/providers/${p.id}/health`);
            toast(`${p.display_name}: ${!r.healthy ? `not reachable. ${r.detail || r.last_error || ""}` : r.refused ? `reachable, but ${r.refused}` : "reachable"}`, r.healthy && !r.refused ? "ok" : "warn");
            again();
          } catch (e) { errorToast(e); }
        } }, "Check connection") : null,
        own ? h("button", { onclick: () => edit(p) }, "Edit") : null,
        own ? h("button", { class: "danger", onclick: async () => {
          if (!(await confirmDialog("Delete provider", `Delete ${p.display_name}? Conversations keep their messages and need another provider to go on.`, "Delete", true))) return;
          try { await del(`/api/providers/${p.id}`); again(); } catch (e) { errorToast(e); }
        } }, "Delete") : null)));
  }
}

const HINTS = {
  network: "Check the address and the port, that the server is running, a firewall, and for a cloud provider that this computer may reach it.",
  authentication: "The variable that is named for the key must be set for the AIRAG server itself, not just in your shell, and AIRAG must be restarted after a change. Gemini answers to a wrong key with HTTP 400.",
  model_discovery: "The server answered but did not list models in the expected form. Generation may still work.",
  model_availability: "Check the spelling. For Ollama, `ollama list` shows the names. Some servers (llama.cpp) answer whatever the name is.",
  generation: "Frequent causes: the model is not loaded or lacks memory, a quota or rate limit, a prompt longer than the context, or a filtered answer.",
  streaming: "A proxy in between may hold the answer back. Chat works, but the text appears all at once.",
  usage_reporting: "Token counts are estimated then.",
  context: "Set the smaller value, or start the server with a larger context.",
  embedding: "Check the name, and that the server was started for embeddings (llama.cpp: --embedding).",
  tools: "The coding agent then describes its functions in the text, which works with every model.",
  structured_output: "Strict answers then describe the form in the text.",
  vision: "Images are then not sent to this model.",
};
const MARK = { ok: ["yes", "ok"], fail: ["NO", "error"], skipped: ["not tried", "muted"], info: ["unclear", "muted"] };

/** Offer to make the model that was just tested the one that conversations use. */
function useModel(p, model, context) {
  const row = h("div", { class: "row wrap" }, `Conversations with ${p.display_name} use ${(p.config || {}).default_model || "no particular model yet"}.`,
    h("button", { onclick: async (ev) => {
      ev.currentTarget.disabled = true;
      const { id, kind, display_name, locality, base_url, approved_classifications, enabled, priority } = p, config = { ...p.config, default_model: model };
      // The context that was typed in before the model was known belongs to this one.
      if (context) config.models = [{ id: model, context_length: context }, ...(config.models || []).filter((m) => (m.id || m) !== model)];
      try {
        Object.assign(p, await put(`/api/providers/${id}`, { id, kind, display_name, locality, base_url, approved_classifications, enabled, priority, config }));
        clear(row).append(`Conversations use ${model} from now on.`);
      } catch (e) { errorToast(e); }
    } }, `Use ${model}`));
  return row;
}

/** One line about what the test has shown. A server for embeddings only is not a failure. */
function verdict(p, r, asked) {
  if (p.kind === "simulated") return badge("Simulated: no model was asked, nothing is verified", "muted");
  const of = (name) => r.steps.find((st) => st.name === name) || { status: "skipped" }, gen = of("generation"), emb = of("embedding");
  const out = [];
  if (r.summary.inference_verified) out.push(badge("Generation verified: a model has answered", "ok"));
  else if (gen.status === "skipped" && asked) out.push(badge("Generation was not tried", "muted"), " Name or choose a model for answers.");
  else if (asked) out.push(badge("Generation is NOT verified", "error"));
  if (emb.status !== "skipped") out.push(" ", emb.status === "ok" ? badge("Embeddings verified", "ok") : badge("Embeddings are NOT verified", "error"));
  return out.length ? out : badge("Generation is not verified: tick the first box for that", "muted");
}

async function testProvider(p, again, context = 0) {
  const gen = h("input", { type: "checkbox", checked: p.kind === "simulated" || p.locality === "local" }), more = h("input", { type: "checkbox" });
  const ids = () => modelIds(p), chat = modelInput(ids, { placeholder: (p.status || {}).model || "default model" }), emb = modelInput(ids, { placeholder: "none" });
  const out = h("div", { class: "small", role: "status" });
  let ran = false;
  const run = h("button", { class: "primary", onclick: async () => {
    const n = (gen.checked ? 1 + (more.checked ? 4 : 0) : 0) + (emb.input.value.trim() ? 1 : 0);
    if (n && p.locality !== "local" && p.kind !== "simulated" && !(await confirmDialog("Send test requests?",
      `${n === 1 ? "One small request" : `${n} small requests`} with invented text will be sent. ${destination(p)}${p.locality === "cloud" ? " They count against your quota, and may cost money if the model is not free." : ""}`, "Send"))) return;
    run.disabled = true; ran = true;
    clear(out).append(h("p", { class: "muted" }, "Testing. A model that has to be loaded first can take a minute…"));
    try {
      const r = await post(`/api/providers/${p.id}/diagnose`, { generate: gen.checked, extended: gen.checked && more.checked, model: chat.input.value.trim() || null, embed_model: emb.input.value.trim() || null });
      clear(out).append(
        h("p", {}, verdict(p, r, gen.checked)),
        h("div", { class: "table-wrap" }, h("table", { class: "grid small" }, h("tbody", {}, ...r.steps.filter((st) => st.status !== "skipped" || gen.checked).map((st) => h("tr", {},
          h("td", {}, st.name.replaceAll("_", " ")), h("td", {}, badge(...(MARK[st.status] || [st.status]))),
          h("td", { class: "wrap-any" }, st.detail || "", st.ms ? h("span", { class: "muted" }, ` (${Math.round(st.ms)} ms)`) : null,
            st.status === "fail" && HINTS[st.name] ? h("div", { class: "muted" }, `→ ${HINTS[st.name]}`) : null)))))));
      const tried = ((r.steps.find((st) => st.name === "generation") || {}).data || {}).model;
      if (r.summary.inference_verified && tried && tried !== (p.config || {}).default_model && p.managed_by !== "config") out.firstChild.after(useModel(p, tried, context));
    } catch (e) { clear(out).append(h("p", { class: "error" }, e.message || String(e))); }
    run.disabled = false;
  } }, "Run test");
  await modal(`Test ${p.display_name}`, h("div", { class: "form" },
    h("p", { class: "muted small" }, "A server that answers, or a model in its list, does not prove that the model can answer. Only a real request does."),
    h("label", { class: "inline" }, gen, " Ask the model something small"),
    h("label", { class: "inline" }, more, " Also try answers in a given form, tool calls, image input and stopping"),
    h("label", {}, "Model", chat.input, chat.list), h("label", {}, "Embedding model to test as well", emb.input, emb.list), run, out));
  if (ran) again();
}

const LOCAL_ALL = ["public", "private", "sensitive", "local_only"];
const START = {
  "llama.cpp on this computer": { kind: "openai_compatible", preset: "llama_cpp", locality: "local", port: 9931, path: "/v1", approved: LOCAL_ALL, context: 8192,
    note: "Start it with: llama-server -m MODEL.gguf --host HOST --port 9931 -c 8192 -np 1 --cache-ram 256. Without --cache-ram it keeps up to 8 GB of old prompts in memory. Port 8080 belongs to AIRAG." },
  "Ollama on this computer": { kind: "ollama", locality: "local", port: 11434, path: "", approved: LOCAL_ALL, context: 8192, extra: { keep_alive: "5m" },
    note: "Uses Ollama's own interface, so that a prompt that is too long is refused and not shortened without a word. Ollama listens at the address in OLLAMA_HOST; here it should be HOST." },
  "Other server on this computer (LM Studio, vLLM, …)": { kind: "openai_compatible", locality: "local", port: 1234, path: "/v1", approved: LOCAL_ALL,
    note: "Any server with OpenAI's interface. Adjust the port: LM Studio uses 1234, vLLM 8000." },
  "Another computer of mine": { kind: "openai_compatible", locality: "private_remote", base: "http://inference-box.example.invalid:9931/v1", approved: ["public", "private"],
    note: "A computer in your own network. Data that is marked local_only is never sent to it. When it is off, only conversations with this provider fail." },
  "Google AI Studio (Gemini)": { kind: "gemini", locality: "cloud", approved: ["public"], key: "AIRAG_KEY_GEMINI",
    note: "In the free tier Google may use what you send to improve its products, and people may read it. Leave this at public data unless you have read the terms of your plan. A key can belong to a paid project: AIRAG cannot see that." },
  "OpenRouter, free models only": { kind: "openai_compatible", preset: "openrouter", locality: "cloud", base: "https://openrouter.ai/api/v1", approved: ["public"], key: "AIRAG_KEY_OPENROUTER", extra: { free_only: true },
    note: "Every request is refused unless OpenRouter's own list, not older than a minute, gives a price of zero for the model and its name ends in :free (or is openrouter/free). OpenRouter allows 20 such requests a minute and 50 a day, 1000 a day after buying credit once for 10 dollars (its pages, 2026-12-29). What happens to your text depends on the company that runs it." },
  "Groq": { kind: "openai_compatible", preset: "groq", locality: "cloud", base: "https://api.groq.com/openai/v1", approved: ["public"], key: "AIRAG_KEY_GROQ",
    note: "Written after Groq's documentation and tested against an imitation of it, not with a real account. Groq's list names no prices, so AIRAG cannot tell a free request from a paid one: with “only free” nothing would be sent. Whether an account can be charged depends on its plan there, which AIRAG cannot see. Limits that Groq states in its answers appear under Usage and routing." },
  "Cloudflare Workers AI": { kind: "openai_compatible", preset: "cloudflare", locality: "cloud", base: "https://api.cloudflare.com/client/v4/accounts/ACCOUNT_ID/ai/v1", approved: ["public"], key: "AIRAG_KEY_CLOUDFLARE",
    note: "Write the ID of your account in place of ACCOUNT_ID, and the names of the models yourself: no list of models is known at this address. Enter only names that begin with @cf/. Others are passed on to other companies, cost credits, and Cloudflare keeps the questions and answers in a log unless you switch that off. Written after Cloudflare's documentation and tested against an imitation of it, not with a real account. A part of each day is free there; on a paid plan more is charged, and AIRAG cannot see which plan you have." },
  "Notebook (Kaggle, Colab), by hand": { kind: "batch_export", locality: "cloud", approved: ["public"], extra: { export_ttl_hours: 24 }, model: "smollm2-1.7b-q4",
    note: "No connection to a notebook: you download a job, run it in a notebook that you start yourself, and import the result. The model is one from the list in the notebook; this small one is for a first try. The instructions are in docs/rc8/BATCH_WORKFLOW.md." },
};
const BARE_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
const hostOf = (url) => { try { return new URL(url).host; } catch { return ""; } };

async function editProvider(p, again, providers = []) {
  const cfg0 = p ? p.config || {} : {}, entries = Object.fromEntries((cfg0.models || []).map((m) => (typeof m === "string" ? [m, { id: m }] : [m.id, m])));
  const taken = new Set(providers.map((x) => x.id));
  /** An ID that is free: two servers of the same kind are two providers. */
  const freeId = (text) => { const wanted = text || "provider"; let out = wanted; for (let n = 2; taken.has(out); n++) out = `${wanted}-${n}`; return out; };
  const { container } = p ? {} : await get("/api/providers/setup").catch(() => ({}));
  const here = container ? "host.docker.internal" : "127.0.0.1";
  const id = h("input", { value: p ? p.id : "", disabled: !!p, pattern: "[a-z0-9_\\-]+", maxlength: 64 });
  const name = h("input", { value: p ? p.display_name : "" });
  const kind = select(Object.entries(KINDS).map(([k, l]) => ({ value: k, label: l })), p ? p.kind : "openai_compatible");
  const preset = select([{ value: "", label: "(none)" }, ...["llama_cpp", "ollama", "vllm", "openrouter", "gemini", "groq", "cloudflare", "openai"].map((k) => ({ value: k, label: k }))], cfg0.preset || "");
  const locality = select([["local", "this computer"], ["private_remote", "another computer of mine"], ["cloud", "outside my network"], ["worker_pool", "a notebook that I start"]].map(([k, l]) => ({ value: k, label: l })), p ? p.locality : "cloud");
  const baseUrl = h("input", { value: p ? p.base_url : "", placeholder: "https://api.example.invalid/v1", inputmode: "url" });
  const keyRef = h("input", { value: String(cfg0.api_key_ref || "").replace(/^env:/, ""), placeholder: "AIRAG_KEY_EXAMPLE", autocomplete: "off", spellcheck: "false" });
  const def = modelInput(() => modelIds(p), { value: cfg0.default_model || Object.keys(entries)[0] || "", placeholder: "as the provider spells it" });
  const ctx = h("input", { type: "number", min: 256, max: 4000000, value: (entries[def.input.value] || {}).context_length || "" });
  const models = h("input", { value: Object.keys(entries).join(", "), placeholder: "model-a, model-b" });
  const images = h("input", { type: "checkbox", checked: Boolean((entries[def.input.value] || {}).vision) });
  let ownModel = Boolean(p); // a suggestion is replaced by the next one, what somebody typed is not
  def.input.addEventListener("input", () => { ownModel = true; });
  def.input.addEventListener("change", () => { const e = entries[def.input.value.trim()]; if (e) { ctx.value = e.context_length || ""; images.checked = Boolean(e.vision); } });
  const enabled = h("input", { type: "checkbox", checked: p ? p.enabled : true });
  const approved = CLASSIFICATIONS.map((c) => [c, h("input", { type: "checkbox", checked: p ? p.approved_classifications.includes(c) : c === "public" })]);
  const known = ["api_key_ref", "models", "preset", "default_model", "free_only", "may_cost", "keyless", "background_checks", "daily_budget_usd", "monthly_budget_usd"], own = ["context_length", "vision"];
  // What a model has beyond the fields of this form is shown, and can be added, among the other settings.
  const special = Object.values(entries).map((m) => Object.fromEntries(Object.entries(m).filter(([k]) => !own.includes(k)))).filter((m) => Object.keys(m).length > 1);
  const extra = h("textarea", { rows: 4, class: "mono", value: JSON.stringify({ ...Object.fromEntries(Object.entries(cfg0).filter(([k]) => !known.includes(k))), ...(special.length ? { models: special } : {}) }, null, 2) });
  const note = h("p", { class: "info-box small wrap-any", hidden: true });
  const urlRow = h("label", {}, "Address", baseUrl), keyRow = h("label", {}, "API key: name of the variable that holds it", keyRef,
    h("span", { class: "muted small" }, "Never the key itself. Write NAME=key into the file .env of this installation and restart AIRAG."));
  const cost = select([{ value: "", label: "(choose)" }, { value: "free_only", label: "Only models that its price list gives as free" }, { value: "may_cost", label: "Requests may cost money" }],
    cfg0.free_only ? "free_only" : cfg0.may_cost ? "may_cost" : "");
  const money = (v) => h("input", { type: "number", min: 0, step: "any", value: v ?? "", placeholder: "no limit" });
  const daily = money(cfg0.daily_budget_usd), monthly = money(cfg0.monthly_budget_usd);
  const keyless = h("input", { type: "checkbox", checked: Boolean(cfg0.keyless) }), checks = h("input", { type: "checkbox", checked: Boolean(cfg0.background_checks) });
  const budgets = h("div", { class: "row wrap" }, h("label", {}, "Budget a day in US dollars", daily), h("label", {}, "Budget a month in US dollars", monthly));
  const costHint = h("p", { class: "muted small" });
  const costBox = h("fieldset", {}, h("legend", {}, "Costs and connections"), h("label", {}, "May requests cost money?", cost), costHint, budgets,
    h("label", { class: "inline" }, keyless, " This service needs no key"),
    h("label", { class: "inline" }, checks, " Ask it for its list of models every two minutes, also when nobody uses it"));
  const adapt = () => {
    costBox.hidden = locality.value !== "cloud" || ["batch_export", "worker_pool", "simulated"].includes(kind.value);
    budgets.hidden = cost.value !== "may_cost";
    keyless.parentElement.hidden = Boolean(keyRef.value.trim());
    costHint.textContent = { free_only: "AIRAG refuses every model that the provider's own list does not give as free, sends one request at a time, and stops when a cost is reported or stays unknown a few times. That lowers the risk. It is no guarantee: only the provider knows what it charges. An account without credit, or a project without billing, is the only sure protection.",
      may_cost: "With a budget, AIRAG refuses requests that could exceed it, as far as the prices it knows are right. It counts only its own requests. A limit in your account at the provider is safer." }[cost.value] || "Nothing is sent before you choose.";
    if (["batch_export", "worker_pool"].includes(kind.value)) locality.value = "worker_pool"; // that is where they are, whatever is chosen
    else if (locality.value === "worker_pool") locality.value = "cloud";
    baseUrl.placeholder = { gemini: "empty: Google's own address", ollama: "empty: http://127.0.0.1:11434" }[kind.value] || "https://api.example.invalid/v1";
    urlRow.hidden = ["batch_export", "worker_pool", "simulated"].includes(kind.value);
    keyRow.hidden = urlRow.hidden || (locality.value === "local" && !keyRef.value);
    for (const [c, cb] of approved) if (c === "local_only") { cb.disabled = locality.value !== "local"; if (cb.disabled) cb.checked = false; }
  };
  for (const el of [kind, locality, cost]) el.addEventListener("change", adapt);
  keyRef.addEventListener("input", adapt);
  const start = select([{ value: "", label: "(choose)" }, ...Object.keys(START).map((k) => ({ value: k, label: k }))], "");
  start.addEventListener("change", () => {
    const q = START[start.value];
    if (!q) return;
    kind.value = q.kind; preset.value = q.preset || ""; locality.value = q.locality; baseUrl.value = q.port ? `http://${here}:${q.port}${q.path}` : q.base || "";
    keyRef.value = q.key || ""; for (const [c, cb] of approved) cb.checked = q.approved.includes(c);
    ctx.value = q.context || ""; if (!ownModel || !def.input.value.trim()) def.input.value = q.model || "";
    const { free_only: free, ...others } = q.extra || {};
    cost.value = free ? "free_only" : ""; keyless.checked = false;
    extra.value = JSON.stringify(others, null, 2); note.hidden = false;
    note.textContent = q.note.replaceAll("HOST", container ? "172.17.0.1" : "127.0.0.1").replace("OLLAMA_172.17.0.1", "OLLAMA_HOST").replace("OLLAMA_127.0.0.1", "OLLAMA_HOST")
      + (container && q.port ? " AIRAG runs in a container: host.docker.internal is this computer as seen from there, and 172.17.0.1 the usual address of Docker's bridge, which the network cannot reach." : "");
    id.value = freeId(slug(start.value.toLowerCase().replace(/\(.*\)/, "").replace(/ on this computer|, .*/g, "")));
    name.value = start.value.replace(/ \(.*\)/, "");
    adapt();
  });
  adapt();
  const save = async () => {
    let cfg;
    try { cfg = JSON.parse(extra.value || "{}"); } catch (e) { toast(`The other settings are not valid JSON: ${e.message}`, "error"); return false; }
    const key = keyRow.hidden ? "" : keyRef.value.trim();
    if (key && !BARE_NAME.test(key) && !/^(env|file):/.test(key)) {
      toast("That is not the name of a variable. If it is the key itself, take it out of here: it belongs into the file .env. Nothing was sent.", "error", 12000);
      return false;
    }
    if (key) cfg.api_key_ref = BARE_NAME.test(key) ? `env:${key}` : key;
    if (preset.value) cfg.preset = preset.value;
    if (!costBox.hidden) {
      if (!cost.value && enabled.checked) { toast("Choose whether requests to this provider may cost money.", "warn"); cost.focus(); return false; }
      if (cost.value) cfg[cost.value] = true;
      if (cost.value === "may_cost") for (const [k, el] of [["daily_budget_usd", daily], ["monthly_budget_usd", monthly]]) if (el.value !== "") cfg[k] = Number(el.value);
      if (!key && !keyless.checked && enabled.checked) { toast("Name the variable with the key, or confirm that this service needs none.", "warn"); keyRef.focus(); return false; }
      if (!key && keyless.checked) cfg.keyless = true;
      if (checks.checked) cfg.background_checks = true;
    }
    if (!p && !name.value.trim() && !id.value.trim()) { toast("Give it a name.", "warn"); name.focus(); return false; }
    const main = def.input.value.trim(), ms = models.value.split(",").map((x) => x.trim()).filter(Boolean);
    if (p && !main && Number(ctx.value) > 0) { toast("The context belongs to a model: name the model as well.", "warn"); def.input.focus(); return false; }
    if (!Array.isArray(cfg.models || [])) { toast("\"models\" in the other settings must be a list.", "error"); return false; }
    const given = Object.fromEntries((cfg.models || []).map((m) => (typeof m === "string" ? [m, { id: m }] : [(m || {}).id, m])));
    if ("undefined" in given || "" in given) { toast("Every entry of \"models\" needs an \"id\".", "error"); return false; }
    ms.push(...Object.keys(given).filter((m) => !ms.includes(m) && !(m in entries)));
    delete cfg.models;
    if (main) { cfg.default_model = main; if (!ms.includes(main)) ms.unshift(main); }
    if (ms.length) cfg.models = ms.map((m) => {
      const was = entries[m] || {}, tokens = m === main ? Number(ctx.value) : was.context_length, sees = m === main ? images.checked : was.vision;
      const e = { id: m, ...(tokens > 0 ? { context_length: tokens } : {}), ...(sees ? { vision: true } : {}), ...given[m] };
      return Object.keys(e).length > 1 ? e : m;
    });
    const appr = approved.filter(([, cb]) => cb.checked).map(([c]) => c), address = urlRow.hidden ? "" : baseUrl.value.trim();
    const moved = Boolean(p) && (p.locality !== locality.value || hostOf(p.base_url) !== hostOf(address || p.base_url) || p.kind !== kind.value);
    const risky = appr.filter((c) => c !== "public" && (!p || moved || !p.approved_classifications.includes(c)));
    const where = { cloud: "outside your network", private_remote: "on another computer of yours", worker_pool: "in a notebook, which is a computer of somebody else" }[locality.value];
    if (risky.length && where && !(await confirmDialog("May such data leave this computer?",
      `You approve ${risky.join(" and ")} data for a provider ${where}. Conversations and passages of documents with this classification can then get there.`, "I understand", true))) return false;
    if (moved && key && cfg0.api_key_ref && cfg.api_key_ref === cfg0.api_key_ref && !(await confirmDialog("Send the key to the new address?",
      `The key in ${key.replace(/^env:/, "")} was used for ${hostOf(p.base_url) || "another address"}. From now on it is sent to ${hostOf(address) || "the provider's own address"}. If it is not meant for that server, name another one.`, "It is meant for it", true))) return false;
    const pid = p ? p.id : id.value.trim() || freeId(slug(name.value));
    if (!p && !/^[a-z0-9][a-z0-9_-]*$/.test(pid)) { toast("The ID (under More settings) may have small letters, digits, - and _ only.", "warn"); return false; }
    id.value = pid;
    await put(`/api/providers/${pid}`, { id: pid, kind: kind.value, display_name: name.value.trim() || pid, locality: locality.value, base_url: address, create: !p,
      approved_classifications: appr, enabled: enabled.checked, priority: p ? p.priority : 100, config: cfg });
    return true;
  };
  const r = await modal(p ? `Edit ${p.display_name}` : "Add provider", h("div", { class: "form" },
    p ? null : h("label", {}, "What do you want to use?", start), note,
    h("label", {}, "Name", name), urlRow, keyRow,
    h("div", { class: "row wrap" }, h("label", {}, "Model", def.input, def.list), h("label", {}, "Its context in tokens", ctx)),
    h("label", { class: "inline" }, images, " This model accepts images"),
    h("p", { class: "muted small" }, p ? "The context must not be larger than the one the server was started with."
      : "You can leave the model empty: after the first test you can pick one from the provider's list, and the context is kept for it. The context must not be larger than the one the server was started with."),
    costBox,
    h("fieldset", {}, h("legend", {}, "This data may be sent to it"), ...approved.map(([c, cb]) => h("label", { class: "inline" }, cb, ` ${c}`))),
    h("label", { class: "inline" }, enabled, " Enabled"),
    h("details", {}, h("summary", {}, "More settings"), h("label", {}, "ID", id), h("label", {}, "Kind", kind), h("label", {}, "Preset", preset), h("label", {}, "Where it runs", locality),
      h("label", {}, "All models, separated by commas", models), h("label", {}, "Other settings (JSON)", extra))),
  [{ label: "Save", value: "ok", class: "primary", run: save }]);
  if (r !== "ok") return;
  const byHand = ["batch_export", "worker_pool"].includes(kind.value);
  toast(kind.value === "worker_pool" ? "Saved. It answers once a worker is enrolled for it: see Workers." : byHand ? "Saved. Choose it as the provider of a conversation to prepare a job." : "Saved. Now test whether it works.", "ok");
  const pid = p ? p.id : id.value.trim();
  await again();
  if (p) return;
  if (!byHand) {
    await post(`/api/providers/${pid}/health`).catch(() => null); // the list of models, for the choice in the next dialog
    const fresh = (await refreshProviders()).find((x) => x.id === pid);
    if (fresh) await testProvider(fresh, again, def.input.value.trim() ? 0 : Number(ctx.value) || 0);
  }
}

// -- the embedding model ------------------------------------------------------------------------------------------------
const PREFIXES = [
  { label: "none", doc: "", query: "" },
  { label: "nomic-embed-text", match: /nomic/i, doc: "search_document: ", query: "search_query: " },
  { label: "EmbeddingGemma, Gemini Embedding 2", match: /embedding-?gemma|gemini-embedding-2/i, doc: "title: none | text: ", query: "task: search result | query: " },
  { label: "E5", match: /(^|[/-])(multilingual-)?e5/i, doc: "passage: ", query: "query: " },
  { label: "Qwen3-Embedding", match: /qwen3-embedding/i, doc: "", query: "Instruct: Given a question, retrieve passages that answer it\nQuery:" },
  { label: "own", own: true },
];

export async function viewEmbeddings(body, again) {
  const [now, providers] = await Promise.all([get("/api/admin/embedding"), refreshProviders()]);
  const c = now.choice, usable = providers.filter((p) => p.enabled && ["openai_compatible", "gemini", "ollama"].includes(p.kind));
  const of = (pid) => providers.find((p) => p.id === pid);
  const words = { none: "Documents are found by keywords.", hash: "Documents are found by keywords and by similar words. This is built in, needs no model and does not understand meaning.",
    provider: `Documents are found by keywords and by meaning, with ${c.model} of ${(of(c.provider) || { display_name: c.provider }).display_name}.` }[c.kind];
  body.append(h("section", { class: "card" }, h("h3", {}, "In use"), h("p", {}, words),
    c.kind === "provider" && of(c.provider) ? h("p", { class: "small" }, "The text of indexed documents and every question: ", h("span", { class: "muted" }, destination(of(c.provider)))) : null,
    now.problem ? h("p", { class: "warn-box small" }, `It cannot be used at the moment: ${now.problem}. Keyword search goes on.`) : null,
    h("p", { class: "muted small" }, now.source === "interface" ? "Chosen here." : "From the configuration file.",
      now.source === "interface" ? [" ", h("button", { class: "link", onclick: async () => {
        if (!(await confirmDialog("Use the configuration file again?", "Projects have to be indexed again before they are searched with that model.", "Use it"))) return;
        try { await del("/api/admin/embedding"); again(); } catch (e) { errorToast(e); }
      } }, "Use the configuration file")] : null)));

  const kind = select([{ value: "none", label: "Keywords only" }, { value: "hash", label: "Keywords and similar words (built in)" }, { value: "provider", label: "Keywords and meaning, with an embedding model" }], c.kind, { "aria-label": "How documents are found" });
  const prov = select([{ value: "", label: usable.length ? "(choose)" : "(add a provider first)" }, ...usable.map((p) => ({ value: p.id, label: `${p.display_name} – ${destination(p)}` }))], c.provider || "");
  const model = modelInput(() => modelIds(of(prov.value)), { value: c.model, placeholder: "name of an embedding model" });
  const doc = h("input", { value: c.doc_prefix }), query = h("textarea", { rows: 2, value: c.query_prefix });
  const fits = () => PREFIXES.find((x) => !x.own && x.doc === doc.value && x.query === query.value) || PREFIXES.at(-1);
  const style = select(PREFIXES.map((x) => ({ value: x.label, label: x.label })), fits().label);
  const own = h("div", {}, h("label", {}, "Before a document", doc), h("label", {}, "Before a question", query));
  const dim = h("input", { type: "number", min: 0, max: 100000, value: c.dim || 0 }), revision = h("input", { value: c.revision }), chars = h("input", { type: "number", min: 200, max: 100000, value: c.max_chars });
  const form = h("div", {}, h("label", {}, "Provider", prov), h("label", {}, "Embedding model", model.input, model.list),
    h("label", {}, "Prefixes the model expects", style, h("span", { class: "muted small" }, "Suggested from the name of the model. Its description says which are right; wrong ones make the search worse.")), own,
    h("details", {}, h("summary", { class: "small" }, "More settings"), h("label", {}, "Expected number of dimensions (0: whatever comes)", dim),
      h("label", {}, "Version of the model (change it if the model behind the name has changed)", revision), h("label", {}, "Longest passage in characters", chars)));
  const out = h("div", { role: "status" });
  const show = () => { form.hidden = kind.value !== "provider"; own.hidden = style.value !== "own"; };
  const changed = () => { clear(out); show(); };
  const setStyle = (x) => { style.value = x.label; if (!x.own) { doc.value = x.doc; query.value = x.query; } };
  kind.addEventListener("change", changed);
  prov.addEventListener("change", () => { model.refill(); changed(); });
  model.input.addEventListener("change", () => { setStyle(PREFIXES.find((x) => x.match && x.match.test(model.input.value)) || PREFIXES[0]); changed(); });
  style.addEventListener("change", () => { setStyle(PREFIXES.find((x) => x.label === style.value)); changed(); });
  form.addEventListener("input", () => clear(out)); // what was tried is not what the form says any more
  show();
  const wanted = () => (kind.value === "provider" ? { kind: "provider", provider: prov.value, model: model.input.value.trim(), revision: revision.value.trim(), doc_prefix: doc.value, query_prefix: query.value, dim: Number(dim.value) || 0, max_chars: Number(chars.value) || 6000 } : { kind: kind.value });
  const look = h("button", { class: "primary", onclick: async () => {
    const choice = wanted();
    if (choice.kind === "provider" && !(choice.provider && choice.model)) { toast("Choose a provider and an embedding model.", "warn"); return; }
    look.disabled = true; clear(out).append(h("p", { class: "muted" }, "Trying it with three invented sentences…"));
    try {
      const r = await post("/api/admin/embedding/preview", choice);
      if (JSON.stringify(wanted()) === JSON.stringify(choice)) clear(out).append(...previewPart(choice, r, of(choice.provider), again));
      else clear(out).append(h("p", { class: "warn-box small" }, "The settings were changed while they were tried. Try them again."));
    } catch (e) { clear(out).append(h("p", { class: "error" }, e.message)); }
    look.disabled = false;
  } }, "Try it and show what it means");
  body.append(h("section", { class: "card form" }, h("h3", {}, "Choose"), h("label", {}, "How documents are found", kind), form,
    h("p", { class: "muted small" }, "This is independent of the model that answers. Changing it sends no document anywhere."), look, out));
}

function previewPart(choice, r, p, again) {
  const t = r.test, rows = r.impact.to_embed, num = (n) => Number(n || 0).toLocaleString();
  const use = h("button", { class: "primary", onclick: async () => {
    use.disabled = true;
    try { await put("/api/admin/embedding", choice); toast("In use from now on. Update the index of each project in the code view.", "ok", 9000); again(); } catch (e) { errorToast(e); }
    use.disabled = false;
  } }, "Use it from now on");
  if (t && !t.ok) return [h("p", { class: "error wrap-any" }, `It cannot be used: ${t.error}`), h("p", { class: "muted small" }, "Nothing was changed.")];
  return [
    t ? h("p", {}, badge("Embeddings verified", "ok"), ` ${t.dimensions} dimensions, ${t.ms} ms. Two sentences about the same thing: ${t.related}. About different things: ${t.unrelated}.`) : null,
    t && t.warning ? h("p", { class: "warn-box small" }, t.warning) : null,
    rows.length ? h("div", { class: "table-wrap" }, h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...["Classification", "Projects", "Documents", "Characters", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, rows.map((x) => h("tr", {}, h("td", {}, x.classification), h("td", {}, num(x.projects)), h("td", {}, num(x.documents)), h("td", {}, num(x.characters)),
        h("td", {}, x.allowed ? (choice.kind === "provider" ? "embedded at the next index update" : "computed again at the next index update") : "stays keyword only: the provider is not approved for it")))))) : null,
    choice.kind !== "none" ? h("p", { class: "small" }, rows.length ? "Until a project is indexed again, it is searched by keywords only." : "Every document already has vectors of this model.") : null,
    r.outside ? h("p", { class: "warn-box" }, `The text of these documents would be sent out. ${destination(p)} Choosing the model does not do that yet: the owner of each project is asked first, with the numbers for that project.`) : null,
    use].filter(Boolean);
}
