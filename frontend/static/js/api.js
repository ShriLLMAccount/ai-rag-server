// API client: JSON requests with CSRF protection and SSE streaming over fetch.
let csrfToken = "";

export function setCsrf(token) { csrfToken = token || ""; }

function describe(status, detail) {
  if (typeof detail === "string" && detail) return detail;
  // FastAPI validation errors: [{loc: ["body", "field"], msg: "..."}]
  if (Array.isArray(detail)) {
    return detail.slice(0, 3).map((d) => {
      const loc = Array.isArray(d.loc) ? d.loc.filter((x) => x !== "body" && x !== "query").join(".") : "";
      return loc ? `${loc}: ${d.msg}` : String(d.msg || d);
    }).join("; ");
  }
  if (detail && detail.message) {
    const why = Object.entries(detail.reasons || {}).map(([id, reason]) => `${id}: ${reason}`);
    return [detail.message, ...why].join(". ");
  }
  return `Request failed (HTTP ${status})`;
}

export class ApiError extends Error {
  /** ``away``: it was not AIRAG that answered, but a proxy that did not get an answer from it (502, 503, 504, 520 and up).
   * ``outcome``: what the server knows of a request that failed at its storage: rejected (nothing was changed), partial, unknown. */
  constructor(status, detail, away = false, outcome = "") {
    super(describe(status, away ? null : detail));
    this.status = status;
    this.detail = detail;
    this.away = away;
    this.outcome = outcome;
  }
}

/** What a response that is no success says. AIRAG answers in JSON with a reason; a proxy sends a page or a line of its own. */
async function refusal(resp) {
  let said = null;
  try { said = await parse(resp); } catch { /* no JSON, although it says so */ }
  const own = Boolean(said) && said.detail !== undefined;
  return new ApiError(resp.status, own ? said.detail : said || resp.statusText, resp.status >= 502 && !own, own ? said.outcome : "");
}

/** The server did not answer at all. Nothing is known about what was asked for. */
export class ConnectionError extends Error {
  constructor() { super("No connection to AIRAG."); }
}

const reach = async (path, options) => {
  try { return await fetch(path, options); } catch (e) { throw e.name === "AbortError" ? e : new ConnectionError(); }
};

async function parse(resp) {
  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("application/json")) return resp.json();
  return resp.text();
}

export async function api(method, path, body, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  let payload;
  if (body instanceof FormData) {
    payload = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  if (method !== "GET" && method !== "HEAD") headers["X-CSRF-Token"] = csrfToken;
  const resp = await reach(path, { method, headers, body: payload, credentials: "same-origin", signal: opts.signal });
  if (resp.status === 401 && !opts.allow401) {
    window.dispatchEvent(new CustomEvent("airag:unauthorized"));
  }
  if (!resp.ok) throw await refusal(resp);
  if (resp.headers.get("X-AIRAG-Incomplete")) window.dispatchEvent(new CustomEvent("airag:incomplete"));
  if (opts.raw) return resp;
  if (resp.status === 204) return null;
  return parse(resp);
}

// POST a file's exact bytes as JSON text (batch results): re-serialising could change number formatting that a
// digest in the file covers, so the text is sent untouched.
export async function postText(path, text) {
  const resp = await reach(path, { method: "POST", credentials: "same-origin", body: text,
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken } });
  if (!resp.ok) throw await refusal(resp);
  return parse(resp);
}

/** Send files with a report of how much has arrived. ``onProgress``: 0 to 1; at 1 the server still reads what it got. */
export function upload(path, form, onProgress, signal) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", path);
    x.setRequestHeader("X-CSRF-Token", csrfToken);
    x.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
    x.onload = () => {
      let body = null;
      try { body = JSON.parse(x.responseText); } catch { /* not JSON */ }
      if (x.status >= 200 && x.status < 300) return resolve(body);
      if (x.status === 401) window.dispatchEvent(new CustomEvent("airag:unauthorized"));
      return reject(new ApiError(x.status, body && body.detail !== undefined ? body.detail : body));
    };
    x.onerror = () => reject(new ConnectionError());
    x.onabort = () => reject(new DOMException("cancelled", "AbortError"));
    if (signal) signal.addEventListener("abort", () => x.abort());
    x.send(form);
  });
}

export const get = (p, o) => api("GET", p, undefined, o);
export const post = (p, b, o) => api("POST", p, b === undefined ? {} : b, o);
export const put = (p, b, o) => api("PUT", p, b, o);
export const patch = (p, b, o) => api("PATCH", p, b, o);
export const del = (p, o) => api("DELETE", p, undefined, o);

// Read a text/event-stream response body and call onEvent for each JSON "data:" event.
export async function readSSE(resp, onEvent, signal) {
  const reader = resp.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      if (signal && signal.aborted) break;
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of block.split("\n")) {
          if (line.startsWith("data: ")) {
            try { onEvent(JSON.parse(line.slice(6))); } catch (e) { console.warn("bad SSE event", e); }
          }
        }
      }
    }
  } finally {
    try { reader.releaseLock(); } catch { /* ignore */ }
  }
}

export async function stream(method, path, body, onEvent, signal) {
  const resp = await api(method, path, body, { raw: true, signal, headers: { Accept: "text/event-stream" } });
  await readSSE(resp, onEvent, signal);
}

/** A download that the server can refuse: its reason is thrown instead of a file that the browser gives up without a word. */
export async function fetchFile(path, filename) {
  const url = URL.createObjectURL(await (await api("GET", path, undefined, { raw: true })).blob());
  download(url, filename);
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export function download(path, filename) {
  const a = document.createElement("a");
  a.href = path;
  a.download = filename || "";
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}
