// API client: JSON requests with CSRF protection and SSE streaming over fetch.
let csrfToken = "", userId = "";

/** ``me``: who is signed in, as the server says it; ``null`` for nobody. Every request names this person, and the server refuses it if the browser belongs to somebody else by now. */
export function setSession(me) { csrfToken = me ? me.csrf_token : ""; userId = me ? me.user.id : ""; }
const mine = (method) => ({ ...(userId ? { "X-AIRAG-User": userId } : {}), ...(method !== "GET" && method !== "HEAD" ? { "X-CSRF-Token": csrfToken } : {}) });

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
   * ``outcome``: what the server knows of a request that failed at its storage: rejected (nothing was changed), partial, unknown.
   * ``code``: the reason of a refusal, for the page. ``wait``: seconds until it makes sense to ask again. */
  constructor(status, detail, away = false, outcome = "", code = "", wait = 0) {
    super(describe(status, away ? null : detail));
    this.status = status;
    this.detail = detail;
    this.away = away;
    this.outcome = outcome;
    this.code = code;
    this.wait = wait;
  }
}

/** What a response that is no success says. AIRAG answers in JSON with a reason; a proxy sends a page or a line of its own. */
async function refusal(resp) {
  let said = null;
  try { said = await parse(resp); } catch { /* no JSON, although it says so */ }
  const own = Boolean(said) && said.detail !== undefined;
  return new ApiError(resp.status, own ? said.detail : said || resp.statusText, resp.status >= 502 && !own, own ? said.outcome : "", own ? said.code : "", Number(resp.headers.get("Retry-After")) || 0);
}

const tell = (name) => window.dispatchEvent(new CustomEvent(name));

/** Another tab has signed in anew with the same account, so the token of this page is an old one. The server has refused the request before it began with it. So it can be sent once
 * more, which nothing else is: what was perhaps done already is never repeated without a question. Returns whether it makes sense. */
async function renewed() {
  const was = userId;
  const resp = await reach("/api/auth/me", { credentials: "same-origin", headers: mine("GET") }).catch(() => null);
  if (!resp || !resp.ok) return false;
  const me = await parse(resp);
  if (!was || userId !== was || me.user.id !== was) return false;
  setSession(me);
  return true;
}

/** What a refusal means for the whole page. Returns whether the request can be sent once more. */
async function noticed(e, opts = {}) {
  if (e.status === 401 && !opts.allow401) tell("airag:unauthorized");
  if (e.code === "other_user") tell("airag:other-user");
  return e.code === "csrf" && !opts.again && renewed();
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
  const headers = { ...(opts.headers || {}), ...mine(method) };
  let payload;
  if (body instanceof FormData) {
    payload = body;
  } else if (opts.asText) {
    headers["Content-Type"] = "application/json";
    payload = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const resp = await reach(path, { method, headers, body: payload, credentials: "same-origin", signal: opts.signal });
  if (!resp.ok) {
    const e = await refusal(resp);
    if (await noticed(e, opts)) return api(method, path, body, { ...opts, again: true });
    throw e;
  }
  if (resp.headers.get("X-AIRAG-Incomplete")) tell("airag:incomplete");
  if (opts.raw) return resp;
  if (resp.status === 204) return null;
  return parse(resp);
}

// POST a file's exact bytes as JSON text (batch results): re-serialising could change number formatting that a
// digest in the file covers, so the text is sent untouched.
export const postText = (path, text) => api("POST", path, text, { asText: true });

/** Send files with a report of how much has arrived. ``onProgress``: 0 to 1; at 1 the server still reads what it got. */
export async function upload(path, form, onProgress, signal) {
  const send = () => new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", path);
    for (const [k, v] of Object.entries(mine("POST"))) x.setRequestHeader(k, v);
    x.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
    x.onload = () => {
      let body = null;
      try { body = JSON.parse(x.responseText); } catch { /* not JSON */ }
      if (x.status >= 200 && x.status < 300) return resolve(body);
      return reject(new ApiError(x.status, body && body.detail !== undefined ? body.detail : body, false, "", body && body.code));
    };
    x.onerror = () => reject(new ConnectionError());
    x.onabort = () => reject(new DOMException("cancelled", "AbortError"));
    if (signal) signal.addEventListener("abort", () => x.abort());
    x.send(form);
  });
  try { return await send(); } catch (e) {
    if (e instanceof ConnectionError && (signal === undefined || !signal.aborted)) { // the server does not read a large file from somebody who is not signed in, and hangs up
      const r = await reach("/api/auth/me", { credentials: "same-origin", headers: mine("GET") }).catch(() => null);
      if (r && r.status === 401) { tell("airag:unauthorized"); throw await refusal(r); }
    }
    if (e instanceof ApiError && await noticed(e)) return send();
    throw e;
  }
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
