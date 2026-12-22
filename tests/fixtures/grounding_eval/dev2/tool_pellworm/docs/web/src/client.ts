// Small client for the Pellworm API, used by the dashboard and free to use elsewhere.
// Author: Tamsin Vreeland

const DEFAULT_TIMEOUT_MS = 8000;
const MAX_RETRIES = 4;
const BACKOFF_BASE_MS = 250;
const RETRY_STATUS = new Set([429, 503]);

export interface Reading {
  time: string;
  weight_g: number;
  temperature_c: number;
}

export interface Page {
  readings: Reading[];
  next_cursor?: string;
}

export class PellwormError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

const sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));

export class PellwormClient {
  constructor(
    private base: string,
    private token: string,
    private timeoutMs: number = DEFAULT_TIMEOUT_MS,
  ) {}

  private async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    for (let attempt = 0; ; attempt++) {
      const res = await fetch(`${this.base}/api/v2${path}`, {
        method,
        headers: { "X-Pellworm-Token": this.token, "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(this.timeoutMs),
      });
      if (res.ok) return (await res.json()) as T;

      // Only GET is repeated: a second POST could tare a scale twice.
      const mayRetry = method === "GET" && RETRY_STATUS.has(res.status) && attempt < MAX_RETRIES;
      if (!mayRetry) {
        const err = await res.json().catch(() => ({ error: "E_UNKNOWN", message: res.statusText }));
        throw new PellwormError(res.status, err.error, err.message);
      }
      await sleep(BACKOFF_BASE_MS * 2 ** attempt); // no jitter: there is only one dashboard
    }
  }

  readings(slot: number, limit = 500, cursor?: string): Promise<Page> {
    const query = new URLSearchParams({ limit: String(limit) });
    if (cursor) query.set("cursor", cursor);
    return this.request<Page>("GET", `/scales/${slot}/readings?${query}`);
  }

  tare(slot: number): Promise<{ slot: number }> {
    return this.request("POST", `/scales/${slot}/tare`);
  }

  acknowledge(alertId: number, note = ""): Promise<void> {
    return this.request("POST", `/alerts/${alertId}/ack`, { note });
  }
}
