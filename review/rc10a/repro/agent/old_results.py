"""Question 5: counts the stored raw results of earlier measurements again, without the project's own table."""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(sys.argv[1]) / "docs/rc6/results/coding"
for name in ("heldout-gptoss-rc5", "heldout-gptoss-rc6", "heldout-gptoss-single", "heldout2-gptoss-rc5", "heldout2-gptoss-rc6", "heldout2-gptoss-single", "strategy-quick-gptoss", "strategy-thorough-gptoss"):
    rows = [json.loads(x) for x in (ROOT / f"{name}.jsonl").read_text().splitlines()]
    n = len(rows)
    claim = [r for r in rows if r["claims_verified"] and r["applied"] and r["state"] == "COMPLETED"]
    print(json.dumps({"file": name, "runs": n, "version": sorted({r["app"] for r in rows}), "outcome": Counter(r["outcome"] for r in rows), "only the hidden tests count": sum(r["applied"] and r["accepted"] for r in rows),
                      "points": f"{sum(sum(r['held'].values()) for r in rows)}/{sum(len(r['held']) for r in rows)}", "says tests pass": len(claim), "of them wrong": sum(r["outcome"] != "solved" for r in claim),
                      "says all verified": sum(r.get("level") == "verified" and r["applied"] for r in rows), "input tokens": round(sum(r["input_tokens"] for r in rows) / n), "requests": round(sum(r["requests"] for r in rows) / n, 1),
                      "minutes": round(sum(r["seconds"] for r in rows) / n / 60, 1), "why unusable": Counter(r["reason"].split(":")[0][:60] for r in rows if r["outcome"] == "unusable answer")}))
