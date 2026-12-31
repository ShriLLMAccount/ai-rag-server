// First steps: what the application is for, and what this user has already tried. The server reads that from what really exists.
import { get, post } from "./api.js";
import { startWith } from "./agent.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { createSample } from "./indexing.js";
import { badge, drawing, errorToast, fill, h, toast } from "./ui.js";

let data = null;

const go = (hash) => { location.hash = hash; };
const link = (label, hash) => h("a", { class: "button", href: hash }, label);

/** A button that says what goes wrong, and cannot be pressed twice while it works. */
function button(label, run, kind = "") {
  const b = h("button", { class: kind, onclick: async () => {
    const said = b.textContent;
    b.disabled = true;
    b.textContent = "One moment…";
    try { await run(); } catch (e) { errorToast(e); }
    if (b.isConnected) { b.disabled = false; b.textContent = said; }
  } }, label);
  return b;
}

/** Only the demonstration can answer so far. With a real model the user chooses. */
const simulated = () => data.demonstration && !data.steps.find((s) => s.id === "provider").done;

/** A conversation about the sample project with the question already written. The user sends it, or not. */
async function ask(question) {
  const c = await post("/api/conversations", { title: question.slice(0, 80), project_id: data.sample.id, classification: "public", settings: { grounding: "strict" },
    ...(simulated() ? { provider_id: "simulated" } : { choose_provider: true }) });
  sessionStorage.setItem(`draft:${c.id}`, JSON.stringify({ text: question, files: [] }));
  go(`#/chat/${c.id}`);
}

async function prepare(view, { demo }) {
  if (demo) { await post("/api/admin/demonstration"); await refreshProviders(); }
  if (!data.sample) await createSample();
  await refreshProjects();
  await draw(view);
  toast(demo ? "Ready. The simulated provider answers now, and says so." : "The sample project is ready.", "ok");
}

async function correct() {
  const s = await get("/api/projects/sample");
  startWith(data.sample.id, { request: s.agent_request, command: s.test_command, kind: "bugfix", ...(simulated() ? { model: { provider_id: "simulated" } } : {}) });
}

function review() {
  sessionStorage.setItem("review.start", JSON.stringify({ project: data.sample.id, title: "Fares and bookings", paths: ["ferrydesk/fares.py", "ferrydesk/bookings.py"] }));
  go("#/reviews/new");
}

function steps(view) {
  const admin = state.user.is_admin, sample = data.sample, first = () => h("span", { class: "muted small" }, "Needs the sample project.");
  return {
    provider: ["Choose who answers", "A model on this computer or one of a provider outside. The application comes with none. A provider that can cost money is not asked before you have allowed that.",
      admin ? link("Add a provider", "#/admin/providers") : h("span", { class: "muted small" }, "An administrator does this.")],
    project: ["Take a project", "The sample is an invented ferry company with a small program, documents that contradict each other on purpose, and a known defect. Or bring your own as a ZIP file or a Git repository.",
      sample ? link("Open the sample project", "#/code") : button("Create the sample project", () => prepare(view, { demo: false })), link("Own project", "#/code")],
    documents: ["Let it read documents", "Texts, PDF, Office files and programs are divided into passages that can be searched. They stay on this computer.", link("Documents", "#/documents")],
    answer: ["Ask the documents", "An answer names the passages it rests on. What cannot be confirmed there is withheld. Try a question that the documents do not answer as well.",
      ...(sample ? [button(`Ask: ${data.ask}`, () => ask(data.ask)), button(`Ask: ${data.ask_wrong}`, () => ask(data.ask_wrong))] : [first()])],
    coding: ["Let the coding agent correct a defect", "It plans, changes a copy, runs the tests in a sandbox, and shows what it wants to change. Your files change only after you have approved it.",
      sample ? button("Prepare the task", correct) : first()],
    review: ["Have code examined by several models", "They look at it independently, then judge each other's findings. You decide what is right: that they agree proves nothing.", sample ? button("Prepare the review", review) : first()],
    evaluation: ["Measure instead of believing", "Test the application itself, or compare models with questions whose answers are known.", link("New evaluation", "#/evaluation/new")],
    backup: ["Make a backup", "One file with everything. Restoring it was tested; try it on a second computer before you rely on it.", link("System status and backups", "#/admin/status")],
  };
}

async function draw(view) {
  const current = drawing(view);
  data = await get("/api/start");
  if (!current()) return;
  const texts = steps(view), known = data.steps.filter((s) => texts[s.id]), done = known.filter((s) => s.done).length;
  const mark = (s) => (s.done ? badge(s.by === "demonstration" ? "✓ with the demonstration" : "✓ done", s.by === "demonstration" ? "info" : "ok") : s.started ? badge("begun", "info") : null);
  fill(view, h("div", { class: "page start" },
    h("h1", {}, "First steps"),
    h("p", {}, "Ask questions about your own documents, and let models work on your programs, on a computer that is yours. Two ways to work:"),
    h("div", { class: "cards" },
      h("section", { class: "card" }, h("h2", {}, "Chat"), h("p", {}, "Questions, plans, explanations, mathematics. With a project, answers come from its documents and say where from."), link("Open the chat", "#/chat")),
      h("section", { class: "card" }, h("h2", {}, "Development"), h("p", {}, "Read and edit a project, plan a change from a specification, have it made and tested, compare opinions. Nothing is applied or run without you."), link("Open the code", "#/code"))),
    state.user.is_admin && !data.demonstration ? h("section", { class: "card" }, h("h2", {}, "Without a model"),
      h("p", {}, "The demonstration needs no model, no network and no account. A simulated provider gives prepared answers about the sample project, one of them wrong on purpose. The search, the check of answers, the approvals and the tests are real."),
      button("Try everything without a model", () => prepare(view, { demo: true }), "primary")) : null,
    h("h2", {}, "What you can try ", h("span", { class: "muted small" }, `${done} of ${known.length}`)),
    h("ol", { class: "steps-list" }, known.map((s) => {
      const [title, about, ...actions] = texts[s.id];
      return h("li", { class: s.done ? "done" : "" }, h("h3", {}, title, " ", mark(s)), h("p", {}, about), h("div", { class: "row wrap" }, ...actions));
    })),
    h("details", { class: "card" }, h("summary", {}, "What may leave this computer"),
      h("p", {}, "Every conversation and project has a class. A provider gets only the classes that an administrator approved for it."),
      h("dl", { class: "kv" }, h("dt", {}, "public"), h("dd", {}, "could stand on the internet. The only class for which the web can be searched."), h("dt", {}, "private"), h("dd", {}, "the usual one. Only for providers that were approved for it."),
        h("dt", {}, "sensitive"), h("dd", {}, "only for providers that were approved for exactly this."), h("dt", {}, "local_only"), h("dd", {}, "never leaves this computer, whatever was approved.")),
      h("p", { class: "muted small" }, "“Offline mode” under Admin → Costs closes every connection to the outside. Documents, search, editor and local models still work.")),
    h("p", { class: "muted small" }, "You find this page again in the menu with your name.")));
}

export async function mount(view) {
  await Promise.all([refreshProviders(), refreshProjects()]);
  await draw(view);
}
