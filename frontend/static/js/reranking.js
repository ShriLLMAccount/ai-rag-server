// The optional second look at the order of passages: off, built in, or a reranking model on this computer.
import { get, post, put } from "./api.js";
import { badge, clear, errorToast, h, select, toast } from "./ui.js";

const KINDS = [{ value: "none", label: "Off: the order of the search is used" }, { value: "words", label: "Built in: words of the question and how close together they are" },
  { value: "provider", label: "A reranking model on this computer" }];

export async function viewReranking(body, again) {
  const now = await get("/api/admin/reranking"), c = now.choice;
  const kind = select(KINDS, c.kind, { "aria-label": "Second look at the order" });
  const prov = select([{ value: "", label: now.providers.length ? "(choose)" : "(add a server on this computer under Providers first)" }, ...now.providers.map((p) => ({ value: p.id, label: p.name }))], c.provider);
  const model = h("input", { value: c.model, placeholder: "name of a reranking model", maxlength: 200 });
  const passages = h("input", { type: "number", min: 2, max: 40, value: c.passages }), chars = h("input", { type: "number", min: 200, max: 20000, value: c.max_chars }), wait = h("input", { type: "number", min: 1, max: 120, value: c.timeout_s });
  const server = h("div", {}, h("label", {}, "Provider", prov), h("label", {}, "Model", model),
    h("p", { class: "muted small" }, "The server must offer /v1/rerank. For llama.cpp, start it with a reranking model and --reranking. The question and the best passages go there with every question; only providers on this computer can be chosen."),
    h("label", {}, "Seconds to wait; then the order of the search is used", wait));
  const more = h("div", {}, h("label", {}, "How many passages are looked at", passages), h("label", {}, "Characters of each", chars));
  const out = h("div", { role: "status" });
  const show = () => { server.hidden = kind.value !== "provider"; more.hidden = kind.value === "none"; clear(out); };
  kind.addEventListener("change", show);
  show();
  const wanted = () => ({ kind: kind.value, provider: kind.value === "provider" ? prov.value : "", model: kind.value === "provider" ? model.value.trim() : "", passages: Number(passages.value), max_chars: Number(chars.value), timeout_s: Number(wait.value) });
  const working = async (button, what) => { button.disabled = true; try { await what(); } catch (e) { errorToast(e); } finally { button.disabled = false; } };
  body.append(h("section", { class: "card form", dataset: { slot: "reranking" } }, h("h3", {}, "Order of the passages ", badge("optional", "muted"), " ", badge("experimental", "warn")),
    h("p", { class: "small" }, c.kind === "none" ? "Off. " : `In use: ${now.name}. `, now.problem ? h("span", { class: "error" }, `Not used at the moment: ${now.problem}. The order of the search is used. `) : null),
    h("p", { class: "muted small" }, "A second look can bring the right passage to the front, or push it back. Measure it with your own model under Evaluation, with and without. If it fails, a search goes on without it, and the answer says so."),
    h("label", {}, "Second look", kind), server, more,
    h("div", { class: "row wrap" }, h("button", { onclick: (e) => working(e.currentTarget, async () => {
      const r = await post("/api/admin/reranking/preview", wanted());
      clear(out).append(!r.ok ? h("p", { class: "error" }, r.error) : h("p", { class: r.warning ? "warn-box small" : "small" }, r.warning || `It put the sentence with the answer first, in ${r.ms} ms for three short sentences.`));
    }) }, "Try it"), h("button", { class: "primary", onclick: (e) => working(e.currentTarget, async () => { await put("/api/admin/reranking", wanted()); toast("Saved", "ok"); again(); }) }, "Use it")), out));
}
