# Proposed pull request (not opened)

**Title:** RC4: grounded answers with checked citations, measured against RC3

**Base:** `claude/zen-volta-w0iqkz` (RC3) — **Head:** `claude/elegant-davinci-6vs6b0` — open as **draft**

---

## What this does

Adds three answer modes. *General* uses the model alone. *Assisted* adds passages from your documents and marks which
statements they support. *Strict* shows only statements a passage confirms, and otherwise says why there is no answer.
The check runs in the server without a second model. An evidence panel shows statement, passage and lines side by side.

Also corrects 20 defects of RC3, several of them about privacy, and improves keyword search.

## Results (real local models, held-out questions)

@@PRRESULTS@@

## Upgrade

Back up first: migrations 0004 and 0005 cannot be undone. Then update the index of every project once.

## How it was tested

@@PRTESTS@@

## Please look at

* `backend/airag/grounding/answer.py` (`ground`) and `verify.py`: the rules that decide what strict mode shows
* `backend/airag/core/chat.py`: which provider may see what
* `docs/rc4/KNOWN_LIMITATIONS.md`

Not production-ready: no external provider, real document collection or target machine has been used.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
