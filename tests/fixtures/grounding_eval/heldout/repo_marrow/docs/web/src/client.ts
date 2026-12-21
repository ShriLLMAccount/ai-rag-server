/**
 * Client for the JSON interface of the Marrow daemon. Works against a station and against a hub.
 *
 * No framework in here on purpose: the kiosk page in the workshop uses this file without the rest of the dashboard.
 */

/** Has to be the number the daemon expects, or every request comes back with 409. */
export const CONTRACT = 5;

export const POLL_MS = 4_000;
export const POLL_MAX_MS = 60_000;

/** A station that was silent for longer than this is drawn in grey. */
export const FRESH_FOR_MS = 90_000;

const CACHE_MS = 20_000;

export interface StationInfo {
  name: string;
  lastSeq: number;
  /** Milliseconds since the epoch, by the clock of the machine we are asking. */
  heardAt: number;
  openStrandBytes: number;
  ossicles: number;
}

export interface FrameView {
  seq: number;
  /** Base64, because payloads are arbitrary bytes. */
  payload: string;
  drifted: boolean;
}

export interface FramePage {
  frames: FrameView[];
  next: number | null;
}

export interface ClientOptions {
  baseUrl: string;
  fetchImpl?: typeof fetch;
  now?: () => number;
}

export class MarrowApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(`daemon answered ${status}: ${detail}`);
    this.name = "MarrowApiError";
  }

  /** A 409 means that the page is out of date. Asking again will not help, reloading the page might. */
  get needsReload(): boolean {
    return this.status === 409;
  }
}

function query(params: Record<string, string | number | undefined>): string {
  const parts = Object.entries(params)
    .filter((entry): entry is [string, string | number] => entry[1] !== undefined)
    .map(([key, value]) => `${key}=${encodeURIComponent(value)}`);
  return parts.length ? `?${parts.join("&")}` : "";
}

export class MarrowClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;
  private readonly now: () => number;
  private stationCache: { at: number; value: Promise<StationInfo[]> } | null = null;

  constructor(options: ClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.fetchImpl = options.fetchImpl ?? fetch.bind(globalThis);
    this.now = options.now ?? Date.now;
  }

  /** All stations, cached for a short while. Callers that ask at the same time share one request. */
  stations(): Promise<StationInfo[]> {
    const cached = this.stationCache;
    if (cached && this.now() - cached.at < CACHE_MS) return cached.value;
    const value = this.get<StationInfo[]>("/stations");
    this.stationCache = { at: this.now(), value };
    value.catch(() => {
      this.stationCache = null;
    });
    return value;
  }

  /** Frames of one station from `after` on. The daemon caps `limit` at its own http.page_limit. */
  frames(station: string, after = 0, limit?: number): Promise<FramePage> {
    return this.get<FramePage>(`/stations/${encodeURIComponent(station)}/frames${query({ after, limit })}`);
  }

  isStale(station: StationInfo): boolean {
    return this.now() - station.heardAt > FRESH_FOR_MS;
  }

  /**
   * Calls `onFrame` for every new frame until the signal fires.
   *
   * While the daemon is unreachable the pause doubles up to POLL_MAX_MS and drops back to POLL_MS after the first good
   * answer. A contract mismatch ends the loop, everything else is retried for as long as the page is open.
   */
  async follow(
    station: string,
    after: number,
    onFrame: (frame: FrameView) => void,
    signal: AbortSignal,
  ): Promise<void> {
    let pause = POLL_MS;
    let cursor = after;
    while (!signal.aborted) {
      try {
        const page = await this.frames(station, cursor);
        for (const frame of page.frames) {
          onFrame(frame);
          cursor = frame.seq;
        }
        pause = POLL_MS;
        if (page.next !== null) continue; // more is waiting, do not sleep
      } catch (error) {
        if (error instanceof MarrowApiError && error.needsReload) throw error;
        pause = Math.min(pause * 2, POLL_MAX_MS);
      }
      await sleep(pause, signal);
    }
  }

  private async get<T>(path: string): Promise<T> {
    const response = await this.fetchImpl(this.baseUrl + path, {
      headers: { Accept: "application/json", "X-Marrow-Contract": String(CONTRACT) },
    });
    if (!response.ok) {
      throw new MarrowApiError(response.status, (await response.text()).slice(0, 200));
    }
    return (await response.json()) as T;
  }
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(done, ms);
    function done(): void {
      clearTimeout(timer);
      signal.removeEventListener("abort", done);
      resolve();
    }
    signal.addEventListener("abort", done);
  });
}
