# Handoff of RC10D.3A

Accounts, sign-in after a recovery, sessions and permissions. Built on the exact commit `6d63082` (RC10D.2C) on branch `claude/beautiful-bardeen-4cx3x2`, the name that the environment assigned. **No pull request was opened** ([its text](PULL_REQUEST_DRAFT.md)). Nothing was merged, released, tagged or deployed. RC10D.3B was not begun.

## Read in this order

1. [REMEDIATION_REPORT.md](REMEDIATION_REPORT.md): what was wrong in common, what changed, which older tests changed and why.
2. [FINDINGS.md](FINDINGS.md): each finding with its cause, evidence and what stays.
3. For the operator: [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md) (checklist, and which credential is valid when), [ACCOUNT_MANAGEMENT.md](ACCOUNT_MANAGEMENT.md).
4. [AUTHENTICATION_MODEL.md](AUTHENTICATION_MODEL.md): how it works, and rules for new code.
5. [TEST_RESULTS.md](TEST_RESULTS.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).

## How sure is what

| | |
|---|---|
| **Verified with real processes** | sign-in, restore, undo, confirm with the real server and commands; a restore that is ended at every step, on the same and on a fresh machine; the command line and the server at the same time |
| **Verified in a real browser** (Chromium) | two people and several tabs at one device, expiry, failed sign-out, lost rights, messages |
| **Verified with real images** | moving over three simulated machines from RC6, RC7 and RC8, upgrades from RC5 that fail, and the way back (on GitHub, x86-64 and ARM64) |
| **Simulated** | the remote of git (a push is caught before it starts), clocks, models, workers, a full disk |
| **Assumed** | that whoever can run commands on the host may decide about accounts |
| **Not tested** | the owner's laptop, loss of power, other browsers, a push to a real host, real workers on other computers |

## What the owner has decided

1. Passwords of a backup wait on another machine; the same healthy installation keeps the present ones.
2. Confirming a sign-in and reconciling costs are two questions.
3. Patches keep their originals. Performance, streamlining and MCP come later.

## To be decided

1. **May ordinary accounts push at all?** Now: nobody until `user allow-push NAME`. If others already work with the installation and push, they need that once after the upgrade.
2. **Drafts after an expired session** stay for the same person, readable with developer tools until somebody else signs in. The alternative is to delete them at once, and to lose text whenever a laptop was asleep for a day.
3. **The draft pull request**: open it on top of RC10D.2C?

## To go on working

```bash
.venv/bin/python -m pytest -q -ra -m "not browser"
```

```bash
.venv/bin/python -m pytest -q -s tests/e2e/test_browser.py -k two_people
```

```bash
.venv/bin/python scripts/recovery_drill.py --only M
```

```bash
.venv/bin/python tests/rc10d3a_mutations.py
```

```bash
.venv/bin/python tests/rc10d3a_measure.py EMPTY_DIRECTORY
```

What belongs to RC10D.3B, and where its work can begin: [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md#for-rc10d3b-what-leaves-the-computer).
