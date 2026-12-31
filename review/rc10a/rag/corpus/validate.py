"""Validate the corpus. Usage: python3 validate.py  (exit code 0 = clean)."""
import collections, json, pathlib, re, sys
from scoring import score_answer, score_unanswerable, passage_hit, found, norm_answer
ROOT = pathlib.Path(__file__).resolve().parent
CATS = "exact paraphrase multi_document multi_step similar_names duplicate conflict outdated numeric money datetime units negation ambiguous unanswerable code multilingual".split()
FIELDS = {"id","category","question","answerable","gold","alternatives","answer","must_include","must_not_include","notes"}
# capitalised words that are ordinary vocabulary, not names
COMMON = set((ROOT / "common_words.txt").read_text(encoding="utf-8").split()) if (ROOT / "common_words.txt").exists() else set()
errors, warns, ids, names, texts, loose = [], [], set(), {}, {}, []
for split in ("dev", "heldout"):
    base = ROOT / split / "docs"
    docs = {str(p.relative_to(base)): p.read_text(encoding="utf-8") for p in sorted(base.rglob("*")) if p.is_file()}
    texts[split] = docs
    for d, t in docs.items():
        n = len(re.findall(r"\w+", t))
        if not 150 <= n <= 1200 and not d.endswith((".json", ".csv")): errors.append(f"{split}/{d}: {n} words")
    qs = [json.loads(l) for l in (ROOT / split / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    used = set(); seen = set()
    for q in qs:
        i = q["id"]
        if set(q) != FIELDS: errors.append(f"{i}: fields {set(q) ^ FIELDS}")
        if i in ids: errors.append(f"{i}: duplicate id")
        ids.add(i)
        if q["question"] in seen: errors.append(f"{i}: duplicate question")
        seen.add(q["question"])
        if q["category"] not in CATS: errors.append(f"{i}: category")
        for e in q["gold"] + q["alternatives"]:
            used.add(e["doc"])
            if e["doc"] not in docs: errors.append(f"{i}: no doc {e['doc']}"); continue
            c = docs[e["doc"]].count(e["quote"])
            if c == 0: errors.append(f"{i}: quote not verbatim: {e['quote'][:60]}")
            elif c > 1: warns.append(f"{i}: quote occurs {c}x in {e['doc']}: {e['quote'][:50]}")
            # specificity: how much of the quote is matched by the rest of the document?
            rest = docs[e["doc"]].replace(e["quote"], "\n")
            words = rest.split()
            windows = [" ".join(words[k:k + 120]) for k in range(0, max(1, len(words)), 60)]
            if any(passage_hit(e["quote"], w) for w in windows): loose.append(f"{i} {e['doc']}")
            if len(re.findall(r"\w+", e["quote"])) < 4: warns.append(f"{i}: short quote {e['quote']!r}")
        for a in q["alternatives"]:
            if not 0 <= a["for_gold"] < len(q["gold"]): errors.append(f"{i}: for_gold")
        if q["answerable"]:
            if not q["gold"] or not q["must_include"]: errors.append(f"{i}: gold/must_include missing")
            r = score_answer(q, q["answer"])
            if r["verdict"] != "correct": errors.append(f"{i}: reference answer -> {r}")
            if score_answer(q, "I could not find this in the documents.")["verdict"] == "correct": warns.append(f"{i}: a refusal text passes")
            if score_answer(q, q["question"])["verdict"] == "correct": warns.append(f"{i}: echoing the question passes")
        else:
            if q["gold"] or q["category"] != "unanswerable": errors.append(f"{i}: unanswerable with gold")
            r = score_unanswerable(q, q["answer"])
            if r["bad"]: errors.append(f"{i}: reference has {r['bad']}")
    print(split, "docs", len(docs), "questions", len(qs), dict(collections.Counter(q["category"] for q in qs)))
    print("  documents without a question:", sorted(set(docs) - used))
    blob = "\n".join(docs.values())
    names[split] = {w for w in re.findall(r"\b[^\W\d_a-zß-ÿ][^\W\d_]{2,}\b", blob) if w[1:] != w[1:].upper() or len(w) > 3}
lower = {w for s in texts.values() for t in s.values() for w in re.findall(r"\b[a-zà-ÿ]{3,}\b", t)}
shared = sorted(w for w in names["dev"] & names["heldout"] if w.lower() not in lower and w not in COMMON)
print("capitalised words in both splits that never occur in lower case and are not listed as common:", shared)
if shared: errors.append(f"shared names: {shared}")
print("INFO quotes that the 60 % rule also finds in another 120-word window of the same document:", len(loose)); print("  ", "; ".join(loose))
for w in warns: print("WARN", w)
for e in errors: print("ERROR", e)
print("errors", len(errors), "warnings", len(warns)); sys.exit(bool(errors))
