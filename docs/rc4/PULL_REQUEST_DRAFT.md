# Text of the pull request

> **Update 2026-12-22:** opened as a draft with this text: https://github.com/ShriLLMAccount/ai-rag-server/pull/4

**Title:** RC4: grounded answers with checked citations, measured against RC3

**Base:** `claude/zen-volta-w0iqkz` (RC3) — **Head:** `claude/elegant-davinci-6vs6b0` — open as **draft**

---

## What this does

Adds three answer modes. *General* uses the model alone. *Assisted* adds passages from your documents and marks which
statements they support. *Strict* shows only statements a passage confirms, and otherwise says why there is no answer.
The check runs in the server without a second model. An evidence panel shows statement, passage and lines side by side.

Also corrects 20 defects of RC3, several of them about privacy, and improves keyword search.

## Results (real local models, held-out questions)

| Strict mode against RC3 | SmolLM2-1.7B | Granite 4.0 Micro (3B) |
|---|---|---|
| made-up answers when the documents have none | 54 → 10 of 77 | 13 → 6 of 24 |
| **right answers when they do** | **44 → 17 of 138** | **26 → 9 of 48** |
| answers with a value that is in no document | 35 → 0 | 8 → 0 |
| source numbers that exist | 36 of 43 → 105 of 105 | 111 of 111 → 38 of 38 |
| handled well overall | 69 → 96 of 239 | 37 → 34 of 80 |

Strict mode hides most right answers of small models as well. The goal of keeping them was missed, so *assisted* is the default. It answers about as
often correctly as RC3 (12 and 8 of 34, within chance) and marks each statement. Search with
the default installation finds more: recall@8 75 % → 85 %. Details: `docs/rc4/EVALUATION_RESULTS.md`.

## Upgrade

Back up first: migrations 0004 and 0005 cannot be undone. Then update the index of every project once.

## How it was tested

* 1,378 tests on Python 3.11, 3.12 and 3.13, with real Docker sandboxes; 2 expected failures mark known gaps of the check
* two walkthroughs in headless Chromium
* RC3 and RC4 with two small real models on held-out questions about invented documents; two samples graded
  again by separate agent contexts that did not know the version
* GitHub Actions
* four reviewers in separate agent contexts; nobody outside has reviewed it

## Please look at

* `backend/airag/grounding/answer.py` (`ground`) and `verify.py`: the rules that decide what strict mode shows
* `backend/airag/core/chat.py`: which provider may see what
* `docs/rc4/KNOWN_LIMITATIONS.md`

Not production-ready: no external provider, real document collection or target machine has been used.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
