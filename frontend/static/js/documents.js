// The documents of a project: add them, see what was read and what was not, look at what a search finds in them, replace, remove.
import { del, get, post } from "./api.js";
import { refreshProjects, state } from "./app.js";
import { lookAt, sendFiles } from "./files.js";
import { deleted, indexState, updateIndex } from "./indexing.js";
import { badge, clear, confirmDialog, errorToast, failed, fill, fmtBytes, fmtTime, h, menu, modal, prompt, select, toast } from "./ui.js";

const STATES = [["all", "All"], ["partly", "Read in part"], ["not_read", "Not read"], ["waiting", "Waiting"], ["same", "Same content"]];
const MARK = { indexed: ["read", "ok"], skipped: ["not read", "warn"], error: ["not read", "error"], waiting: ["waiting", "info"], pending: ["waiting", "info"] };
const PAGE = 100;
let pid = null, view = null, timer = null, filter = { state: "all", q: "", source: "", offset: 0 }, parts = {}, running = false;

export async function mount(el, hash) {
  view = el;
  await refreshProjects();
  const wanted = hash.split("/")[2];
  pid = state.projects.some((p) => p.id === wanted) ? wanted : state.projects.some((p) => p.id === sessionStorage.getItem("code.project")) ? sessionStorage.getItem("code.project") : (state.projects[0] || {}).id;
  draw();
}

export function unmount() { clearTimeout(timer); view = null; }

async function onProject(id) {
  pid = id;
  sessionStorage.setItem("code.project", id);
  filter = { state: "all", q: "", source: "", offset: 0 };
  draw();
}

async function newProject() {
  const name = await prompt("New project", "Name");
  if (!name) return;
  try { const p = await post("/api/projects", { name }); await refreshProjects(); onProject(p.id); } catch (e) { errorToast(e); }
}

function draw() {
  clearTimeout(timer);
  running = false;
  const bar = h("div", { class: "toolbar" }, h("strong", {}, "Documents of"),
    state.projects.length ? select(state.projects.map((p) => ({ value: p.id, label: p.name })), pid, { "aria-label": "Project", onchange: (e) => onProject(e.target.value) }) : null,
    h("button", { class: "link", onclick: newProject }, "New project"));
  if (!pid) {
    fill(view, bar, h("section", { class: "card narrow" }, h("h2", {}, "No project yet"), h("p", {}, "Documents belong to a project. A conversation in that project can then answer from them."),
      h("button", { class: "primary", onclick: newProject }, "New project")));
    return;
  }
  parts = { index: h("section", { class: "card", "aria-label": "Index" }), sending: h("div", { class: "chips" }), list: h("div"), counts: h("div", { class: "row", role: "group", "aria-label": "Show" }), formats: h("details", { class: "small" }) };
  const pick = h("input", { type: "file", multiple: true, hidden: true, onchange: () => { add([...pick.files]); pick.value = ""; } });
  const drop = h("div", { class: "drop-zone", ondragover: (e) => { e.preventDefault(); drop.classList.add("over"); }, ondragleave: () => drop.classList.remove("over"),
    ondrop: (e) => { e.preventDefault(); drop.classList.remove("over"); add([...e.dataTransfer.files]); } },
  h("button", { class: "primary", onclick: () => pick.click() }, "Add documents"), h("span", { class: "muted small" }, "or drop files here"), pick);
  const q = h("input", { type: "search", placeholder: "Find by name", "aria-label": "Find a document by name", oninput: () => { filter.q = q.value; filter.offset = 0; list(); } });
  const source = select([{ value: "", label: "All sources" }, { value: "upload", label: "Added here" }, { value: "workspace", label: "Files of the workspace" }], "", { "aria-label": "Source", onchange: (e) => { filter.source = e.target.value; filter.offset = 0; list(); } });
  fill(view, bar, h("div", { class: "page" }, h("section", { class: "card" }, drop, parts.sending, parts.formats), parts.index, h("section", { class: "card" }, h("div", { class: "row" }, q, source), parts.counts, parts.list)));
  index();
  list();
}

// -- the index -------------------------------------------------------------------------------------------------------
async function index() {
  const mine = pid;
  clearTimeout(timer);
  let st;
  try { st = await get(`/api/projects/${pid}/index`); } catch (e) {
    if (view && mine === pid) failed(parts.index, e, index, "The state of the index");
    return;
  }
  if (!view || mine !== pid) return;
  const p = st.progress || {}, busy = st.status === "indexing";
  const update = async (options) => { if (options !== null) await run(() => updateIndex(pid, options)); else index(); };
  fill(parts.index, h("div", { class: "row" }, h("h3", {}, "Index"), h("span", { class: "spacer" }), busy
    ? h("button", { onclick: async () => { try { await post(`/api/projects/${pid}/index/stop`); toast("It ends after the present document. What is done stays."); } catch (e) { errorToast(e); } } }, "Stop")
    : h("button", { onclick: () => update() }, "Update index")),
  busy ? h("div", { role: "status" }, h("progress", { max: p.total || 1, value: p.seen || 0, "aria-label": "Reading documents" }), h("p", { class: "small wrap-any" }, `${p.seen || 0} of ${p.total || "?"} · `, p.current || ""))
    : [indexState(st, update, pid), st.last_indexed_at ? h("p", { class: "small muted" }, `Last run ${fmtTime(st.last_indexed_at)}: ${p.indexed || 0} read, ${p.unchanged || 0} unchanged, ${p.skipped || 0} not read, ${p.errors || 0} with errors, in ${p.seconds || 0} s`) : null,
      st.outdated_documents ? h("p", { class: "warn-box small" }, `${st.outdated_documents} documents were read by an older version. Search still works; "Update index" reads them again.`) : null,
      st.error ? h("p", { class: "warn-box small" }, st.error) : null]);
  if (busy) timer = setTimeout(index, document.hidden ? 5000 : 1000);
}

/** Something that ends with a run of the index: shows its progress while it goes on. */
async function run(what) {
  if (running) { toast("The index is being updated already.", "warn"); return; }
  const mine = pid;
  running = true;
  timer = setTimeout(index, 400);
  try { await what(); } catch (e) { errorToast(e); } finally { running = false; }
  if (view && mine === pid) { index(); list(); }
}

// -- adding ----------------------------------------------------------------------------------------------------------
async function add(files, instead = null) {
  if (!files.length) return;
  const mine = pid, jobs = [];
  for (const f of files) {
    if (instead) { jobs.push([f, instead]); continue; }
    // Offered, not guessed: a file with the name of one that is there is usually its next version.
    let there = null;
    try { there = (await get(`/api/projects/${pid}/documents?source=upload&limit=500&q=${encodeURIComponent(f.name)}`)).items.find((d) => d.path === f.name); } catch { /* added as a new one then */ }
    if (!there) { jobs.push([f, null]); continue; }
    const r = await modal(`${f.name} is there already`, h("p", {}, `Added ${fmtTime(there.uploaded_at)}, ${fmtBytes(there.size)}. Is this a new version of it?`),
      [{ label: "Replace it", value: "replace", class: "primary" }, { label: "Keep both", value: "both" }]);
    if (r) jobs.push([f, r === "replace" ? there.source_ref : null]);
  }
  let stored = 0;
  for (const [f, old] of jobs) {
    await sendFiles([f], { project_id: mine, kind: "document", once: "true" }, parts.sending, async (rec) => {
      if (rec.already_there) { toast(`${f.name} is not stored again: ${rec.filename === f.name ? "it" : rec.filename} has the same content.`); return; }
      stored += 1;
      if (old) await post(`/api/projects/${mine}/documents/replace`, { old, new: rec.id });
    });
  }
  if (view && mine === pid) list();
  if (stored) await run(() => updateIndex(mine));
}

// -- the list --------------------------------------------------------------------------------------------------------
let asked = 0;
async function list() {
  const mine = ++asked;
  let r;
  try { r = await get(`/api/projects/${pid}/documents?${new URLSearchParams({ ...filter, limit: PAGE })}`); } catch (e) {
    if (view && mine === asked) failed(parts.list, e, list, "The list of documents");
    return;
  }
  if (!view || mine !== asked) return;
  fill(parts.counts, STATES.filter(([s]) => s === "all" || s === filter.state || r.counts[s]).map(([s, label]) => h("button", { class: `chip-button ${filter.state === s ? "active" : ""}`, "aria-pressed": String(filter.state === s),
    onclick: () => { filter.state = s; filter.offset = 0; list(); } }, `${label} ${r.counts[s] ?? 0}`)));
  if (!parts.formats.childNodes.length) {
    parts.formats.append(h("summary", {}, `What can be read (up to ${r.limits.upload_mb} MB to store, ${fmtBytes(r.limits.read_bytes)} to read)`),
      h("div", { class: "table-wrap" }, h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, h("th", {}, "Files"), h("th", {}, "Kept"), h("th", {}, "Lost"))),
        h("tbody", {}, r.formats.map((f) => h("tr", {}, h("td", {}, f.files), h("td", {}, f.kept), h("td", {}, f.lost || "nothing")))))),
      h("p", { class: "muted" }, `PDF files with more than ${r.limits.pdf_pages} pages are not read. Nothing in a file is ever run. Whole programs are better imported in Code.`));
  }
  clear(parts.list);
  if (!r.items.length) {
    parts.list.append(h("p", { class: "muted" }, r.counts.all ? "Nothing here for this choice."
      : "No document has been read yet. Add some above. If the project has files already, for example under Code, press “Update index”. A conversation in this project can then answer from them and show where it says so."));
    return;
  }
  parts.list.append(h("ul", { class: "doc-list" }, r.items.map(row)));
  if (r.total > PAGE) {
    const go = (to) => () => { filter.offset = to; list(); };
    parts.list.append(h("div", { class: "row" }, h("button", { disabled: !filter.offset, onclick: go(Math.max(0, filter.offset - PAGE)) }, "Back"),
      h("span", { class: "small muted" }, `${filter.offset + 1} to ${Math.min(r.total, filter.offset + PAGE)} of ${r.total}`),
      h("button", { disabled: filter.offset + PAGE >= r.total, onclick: go(filter.offset + PAGE) }, "Next")));
  }
}

function row(d) {
  const upload = d.source === "upload", [word, kind] = MARK[d.status] || [d.status, ""];
  const replace = h("input", { type: "file", hidden: true, onchange: () => { if (replace.files.length) add([...replace.files], d.source_ref); } });
  return h("li", {}, h("div", { class: "doc-name" }, h("button", { class: "link wrap-any", title: d.id ? "What a search finds in it" : "What can be read in it", onclick: () => (d.id && d.status === "indexed" ? passages(d) : upload ? show(d) : null) }, d.path),
    badge(d.status === "indexed" && d.error ? "read in part" : word, d.status === "indexed" && d.error ? "warn" : kind),
    d.classification !== "public" ? badge(d.classification) : null, d.by_meaning === false ? badge("keywords only", "muted") : null),
  h("p", { class: "small muted" }, [upload ? "added here" : "workspace", fmtBytes(d.size), d.chunk_count ? `${d.chunk_count} passage${d.chunk_count === 1 ? "" : "s"}` : "", d.redactions ? `${d.redactions} secret${d.redactions === 1 ? "" : "s"} hidden` : "", upload ? fmtTime(d.uploaded_at) : ""].filter(Boolean).join(" · ")),
  d.error ? h("p", { class: "small wrap-any" }, `${d.status === "indexed" ? "Note" : "Reason"}: ${d.error}.`) : null,
  d.same_as.length ? h("p", { class: "small wrap-any" }, `Same content as ${d.same_as.join(", ")}.`) : null,
  replace, menu("…", [
    upload ? { label: "Open", run: () => show(d) } : { label: "Open in Code", run: () => { sessionStorage.setItem("code.project", pid); sessionStorage.setItem("code.open", d.path); location.hash = "#/code"; } },
    d.id && d.status === "indexed" ? { label: "What a search finds in it", run: () => passages(d) } : null,
    d.id ? { label: "Read it again", run: () => run(() => post(`/api/projects/${pid}/documents/${d.id}/read-again`)) } : null,
    upload ? { label: "Replace with a new version", run: () => replace.click() } : null,
    upload ? { label: "Remove", danger: true, run: () => remove(d) } : null,
  ], { title: `Actions for ${d.path}`, align: "right" }));
}

const show = (d) => lookAt({ id: d.source_ref, filename: d.path, mime: d.mime }).catch(errorToast);

async function remove(d) {
  if (!(await confirmDialog("Remove this document?", `${d.path} is deleted from this server, with everything a search knew of it. Answers that used it keep the passages that they show.`, "Remove", true))) return;
  try { deleted(await del(`/api/files/${d.source_ref}`), "Removed"); index(); list(); } catch (e) { errorToast(e); }
}

async function passages(d) {
  const box = h("div");
  let offset = 0;
  const more = h("button", { onclick: () => load() }, "More");
  const load = async () => {
    const r = await get(`/api/projects/${pid}/documents/${d.id}/passages?offset=${offset}`);
    for (const p of r.passages) {
      box.append(h("div", { class: "source" }, h("p", { class: "small muted" }, [`Passage ${p.ordinal + 1}`, p.page ? `page ${p.page}` : "", p.start_line ? `lines ${p.start_line}-${p.end_line}` : "", p.symbol].filter(Boolean).join(" · ")),
        h("pre", { class: "snippet" }, p.text)));
    }
    offset += r.passages.length;
    more.hidden = offset >= r.chunk_count;
  };
  try { await load(); } catch (e) { errorToast(e); return; }
  await modal(d.path, h("div", {}, h("p", { class: "small muted" }, "The document as it is searched and shown to a model: divided into passages, passwords and keys replaced."), box, more));
}
