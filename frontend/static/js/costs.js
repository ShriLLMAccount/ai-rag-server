// Administration: where the application may connect to, and what is known about the cost of its requests.
import { get, post, put } from "./api.js";
import { refreshConnections } from "./app.js";
import { costWords } from "./providers.js";
import { badge, confirmDialog, errorToast, fmtTime, h, select, toast } from "./ui.js";

const RULES = { free_only: ["only what is listed as free", "ok"], may_cost: ["requests may cost money", "warn"], undecided: ["not decided: no text is sent", "error"] };
const KINDS = { confirmed_zero: ["free, says the provider", "ok"], advertised_zero: ["free, says its price list", "info"], estimated: ["estimated from prices", "info"],
  reported: ["reported by the provider", "warn"], refused: ["refused", "muted"], unknown: ["unknown", "error"], reserved: ["on the way", "muted"] };
const PURPOSES = { chat: "conversation", embeddings: "documents and search", review: "review", agent: "coding agent", test: "test", evaluation: "evaluation", research: "research", reranking: "order of passages", trial: "airag try" };
const usd = (v) => (v === null || v === undefined ? "?" : v === 0 ? "$0" : `$${v < 0.01 ? v.toFixed(6) : v < 1 ? v.toFixed(4) : v.toFixed(2)}`);

function table(head, rows) {
  return h("div", { class: "table-wrap" }, h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...head.map((x) => h("th", {}, x)))), h("tbody", {}, ...rows)));
}

function connections(c, again) {
  const mode = select(c.modes.map((m) => ({ value: m.value, label: m.label })), c.mode, { "aria-label": "Where AIRAG may connect to" });
  c.modes.forEach((m, i) => { mode.options[i].disabled = !m.possible; });
  mode.addEventListener("change", async () => {
    const open = mode.value === "normal";
    if (open && !(await confirmDialog("End the offline mode?", "Requests can leave your network again, to the providers that you have approved."))) { mode.value = c.mode; return; }
    try { await put("/api/connections", { mode: mode.value }); toast("Changed. It applies to the next request.", "ok"); await refreshConnections(); again(); } catch (e) { errorToast(e); mode.value = c.mode; }
  });
  const word = (ok) => (ok ? "goes on" : "stopped");
  return h("section", { class: "card" }, h("h3", {}, "Connections"), h("label", {}, "AIRAG may connect to", mode),
    c.held ? h("div", { class: "warn-box", id: "held" }, h("p", {}, "Data was restored, and nothing leaves your own network until an administrator has said what was used in the meantime, because"),
      h("ul", {}, ...c.held.why.map((w) => h("li", {}, w))), h("p", {}, "On the machine: ./airagctl reconcile shows what is known and how to go on.")) : null,
    c.configured !== "normal" ? h("p", { class: "info-box small" }, "The configuration of this installation demands at least this mode. It can be made stricter here, not more open.") : null,
    h("p", { class: "muted small" }, "An answer that is on its way when you switch is not called back. A provider outside is asked for its list of models only when somebody asks for it, unless its entry says otherwise."),
    h("details", {}, h("summary", { class: "small" }, "What the offline modes stop"), table(["", "Offline", "Strictly offline"], c.operations.map((o) => h("tr", {}, h("td", {}, o.what),
      ...(o.note ? [h("td", { colspan: 2, class: "muted" }, o.note)] : [h("td", {}, word(o.own_network)), h("td", {}, word(o.this_computer))]))))));
}

export async function viewCosts(body, again) {
  const [c, o] = await Promise.all([get("/api/connections"), get("/api/costs")]);
  const confirm = (p, n) => h("button", { onclick: async () => {
    if (!(await confirmDialog("Have you looked at your account there?", `AIRAG cannot see what ${p.display_name} has charged. Look at the account at the provider first. After that, what is reported or unknown so far stops nothing any more.`, "I have looked"))) return;
    try { await post(`/api/providers/${p.id}/costs/acknowledge`); again(); } catch (e) { errorToast(e); }
  } }, n ? `I have looked at my account (${n})` : "I have looked at my account");
  const open = (p) => o.open.filter((r) => r.provider_id === p.id).length;
  const row = (r) => h("tr", {}, h("td", {}, fmtTime(r.started_at)), h("td", {}, r.provider_id), h("td", { class: "wrap-any" }, r.model), h("td", {}, PURPOSES[r.purpose] || r.purpose),
    h("td", {}, badge(...(KINDS[r.cost_kind] || [r.cost_kind]))), h("td", {}, usd(r.cost_kind === "reserved" ? r.reserved_usd : r.cost_usd)),
    h("td", {}, r.prompt_tokens === null && r.completion_tokens === null ? "?" : `${r.prompt_tokens ?? "?"} + ${r.completion_tokens ?? "?"}`), h("td", { class: "muted wrap-any" }, r.detail));
  body.append(connections(c, again), h("section", { class: "card" }, h("h3", {}, "Costs"),
    h("p", { class: "muted small" }, "This is what AIRAG knows about its own requests. It is not a bill, and it is no guarantee that nothing else is charged: only the provider can say that, and only a limit in your account there can stop it. ",
      "Unknown is not zero. Today and the month begin at 00:00 UTC."),
    o.providers.length ? table(["Provider", "Rule", "Today", "This month", "Limits", ""], o.providers.map((p) => h("tr", {}, h("td", {}, p.display_name, p.enabled ? null : h("span", { class: "muted" }, " (disabled)")),
      h("td", {}, badge(...RULES[p.rule])), h("td", {}, costWords(p.today) || "nothing sent"), h("td", {}, costWords(p.month) || "nothing sent"),
      h("td", {}, [p.daily_request_limit ? `${p.daily_request_limit} requests a day` : "", p.daily_budget_usd !== null ? `${usd(p.daily_budget_usd)} a day` : "", p.monthly_budget_usd !== null ? `${usd(p.monthly_budget_usd)} a month` : ""].filter(Boolean).join(", ") || "none"),
      h("td", {}, p.stopped ? h("p", { class: "error wrap-any" }, `Stopped: ${p.stopped}.`) : null, p.stopped || open(p) ? confirm(p, open(p)) : null))))
      : h("p", {}, "No provider outside your network is set up, so nothing here can cost money.")),
  o.recent.length ? h("section", { class: "card" }, h("h3", {}, "The last requests"), h("p", { class: "muted small" }, "Only numbers are kept, never what was asked or answered."),
    table(["When", "Provider", "Model", "For", "Cost", "", "Tokens in + out", ""], o.recent.map(row))) : "");
}
