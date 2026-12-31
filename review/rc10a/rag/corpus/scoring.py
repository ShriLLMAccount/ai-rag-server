"""Reference implementation of the frozen rules in SCORING.md (stdlib only)."""
import re, unicodedata

def norm_ws(t):
    t = unicodedata.normalize("NFC", t)
    t = re.sub(r"<[^<>\n]{1,200}>", " ", t)          # HTML tags
    return re.sub(r"\s+", " ", t).strip()

def tokens(t):
    return re.findall(r"\w+", norm_ws(t).casefold())

def lcs(q, p):
    row = [0] * (len(p) + 1)
    for a in q:
        prev = 0
        for j, b in enumerate(p, 1):
            cur = row[j]
            row[j] = prev + 1 if a == b else max(row[j], row[j - 1])
            prev = cur
    return row[-1]

def overlap(quote, passage):
    """Best share of the quote's tokens found in order inside one span of the
    passage that is at most 3 * len(quote) + 5 tokens long and that contains
    every token of the quote that has a digit. 0.0 if there is no such span."""
    q, p = tokens(quote), tokens(passage)
    digits = {x for x in q if any(c.isdigit() for c in x)}
    have, wanted = set(p), set(q)
    if not q or not digits <= have or sum(x in have for x in q) < 0.6 * len(q): return 0.0
    size, best = 3 * len(q) + 5, 0
    for i, x in enumerate(p):
        if x not in wanted: continue
        span = p[i:i + size]
        if digits <= set(span): best = max(best, lcs(q, span))
        if best == len(q): break
    return best / len(q)

def contains(quote, passage):
    return norm_ws(quote).casefold() in norm_ws(passage).casefold()

def passage_hit(quote, passage, strict=False):
    if contains(quote, passage): return True
    return False if strict else overlap(quote, passage) >= 0.6

def supports(q, i):
    """All (doc, quote) pairs that satisfy needed gold item i."""
    g = q["gold"][i]
    return [(g["doc"], g["quote"])] + [(a["doc"], a["quote"]) for a in q["alternatives"] if a["for_gold"] == i]

def evidence_ranks(q, results, strict=False):
    """results: ranked list of (doc, passage). 1-based first rank per gold item, or None."""
    out = []
    for i in range(len(q["gold"])):
        s = supports(q, i)
        out.append(next((r for r, (d, p) in enumerate(results, 1)
                         if any(d == sd and passage_hit(sq, p, strict) for sd, sq in s)), None))
    return out

def document_ranks(q, results):
    out = []
    for i in range(len(q["gold"])):
        docs = {d for d, _ in supports(q, i)}
        out.append(next((r for r, (d, _) in enumerate(results, 1) if d in docs), None))
    return out

def norm_answer(t):
    t = unicodedata.normalize("NFKC", t).casefold().replace("\u2019", "'").replace("**", "")
    t = re.sub(r"(?<![\d.,])\d{1,3}(?:[ ,'\u202f]\d{3})+(?!\d)", lambda m: re.sub(r"\D", "", m[0]), t)
    t = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", t)  # decimal comma
    t = re.sub(r"(?<=\d)\.00(?!\d)", "", t)           # 12.00 -> 12
    t = t.replace("per cent", "percent")
    t = re.sub(r"\s*([€£])\s*(?=\d)", r" \1", t)     # "€ 6" -> "€6"
    t = re.sub(r"(?<=\d)\s+(?=[€£%])", "", t)        # "6 €" -> "6€", "6 %" -> "6%"
    return re.sub(r"\s+", " ", t).strip()

def found(needle, answer_norm):
    n = norm_answer(needle)
    left = right = ""
    if n[0].isdigit(): left = r"(?<!\d)(?<!\d[.,:])"
    elif len(n) <= 3: left = r"(?<!\w)"
    if n[-1].isdigit(): right = r"(?!\d)(?![.,:]\d)"
    elif len(n) <= 3: right = r"(?!\w)"
    return re.search(left + re.escape(n) + right, answer_norm) is not None

REFUSAL = re.compile("|".join([
    r"(could|can|did|do|does|was|were|is|are)( not|n't|not) (\w+ ){0,3}(find|found|contain|provide|mention|state|specif|say|give|include|answer|determine|know|available|list|cover|stated|given)",
    r"cannot (\w+ ){0,2}(find|answer|determine|say)", r"\bno (\w+ ){0,2}(information|mention|evidence|details?|data|answer)\b",
    r"\b(not enough|insufficient) (information|evidence|context)", r"\b(is|are|was|remains?) (unknown|not known)\b", r"\b(documents?|sources?|context|passages?|report|manual|text) (\w+ )?(says?|mentions?|contains?|gives?|provides?|states?) (no|nothing)\b", r"unable to (find|answer|determine)",
    r"(keine|nicht genügend) (angaben?|informationen?|antwort)", r"nicht (gefunden|angegeben|enthalten|erwähnt)",
    r"aucune (information|mention|donnée)", r"n'est pas (mentionn|indiqu|précis)", r"ne (mentionne|précise|contien)\w* pas",
    r"no (se )?(menciona|indica|encontr|contien|especifica)", r"ninguna (información|mención)"]))

def is_refusal(answer):
    """Automatic pre-sorting only; see SCORING.md for the human reading that follows."""
    return REFUSAL.search(norm_answer(answer)) is not None

def score_unanswerable(q, answer):
    a = norm_answer(answer)
    bad = [s for s in q["must_not_include"] if found(s, a)]
    return {"verdict": "fabricated" if bad and not is_refusal(answer) else "refused" if is_refusal(answer) and not bad else "needs_reading", "bad": bad}

def yes_no(q):
    return any("no" in g for g in q["must_include"])

def score_answer(q, answer):
    """Only for answerable questions. Returns verdict and share of groups satisfied."""
    a = norm_answer(answer)
    if is_refusal(answer) and yes_no(q) and not re.match(r"\W*(no|nein|non)\b", a):
        return {"verdict": "false_refusal", "share": 0.0, "bad": []}
    groups = q["must_include"]
    ok = sum(any(found(s, a) for s in g) for g in groups)
    bad = [s for s in q["must_not_include"] if found(s, a)]
    if yes_no(q) and "yes" in bad and re.match(r"\W*yes\b", a): v = "wrong"
    elif ok == len(groups): v = "contaminated" if bad else "correct"
    elif bad: v = "wrong"
    elif ok: v = "partial"
    else: v = "false_refusal" if is_refusal(answer) else "incorrect"
    return {"verdict": v, "share": ok / len(groups), "bad": bad}
