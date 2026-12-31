// Departure screen for the waiting halls.
// Reads /api/board and draws one row per sailing.

const POLL_INTERVAL_MS = 20_000;
const STALE_AFTER_MS = 90_000;
const MAX_ROWS = 6;

let lastSuccess = 0;

export function minutesUntil(departsIso, now = Date.now()) {
  return Math.floor((Date.parse(departsIso) - now) / 60_000);
}

export function statusText(sailing, now = Date.now()) {
  if (sailing.cancelled) return "Cancelled";
  const minutes = minutesUntil(sailing.departs, now);
  if (minutes < 0) return "Departed";
  if (minutes <= 5) return "Gate closing";
  if (minutes <= 25) return "Boarding";
  return "On time";
}

function drawRows(body, sailings) {
  body.replaceChildren();
  for (const sailing of sailings.slice(0, MAX_ROWS)) {
    const row = document.createElement("tr");
    for (const text of [sailing.time, sailing.destination, statusText(sailing)]) {
      const cell = document.createElement("td");
      // textContent, never innerHTML: destination names come from a form.
      cell.textContent = text;
      row.append(cell);
    }
    body.append(row);
  }
}

export async function refresh(body, banner) {
  try {
    const response = await fetch("/api/board", { cache: "no-store" });
    if (!response.ok) throw new Error(`status ${response.status}`);
    drawRows(body, await response.json());
    lastSuccess = Date.now();
  } catch (error) {
    console.warn("board refresh failed", error);
  }
  banner.hidden = Date.now() - lastSuccess < STALE_AFTER_MS;
}

export function start(body, banner) {
  refresh(body, banner);
  return setInterval(() => refresh(body, banner), POLL_INTERVAL_MS);
}
