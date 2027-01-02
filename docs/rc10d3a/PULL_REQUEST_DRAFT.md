# Text of the pull request

**Not opened.** The owner decides.

**Title:** RC10D.3A: a recovery lets nobody in by mistake, and a right that is taken away ends at once

**Base:** `claude/adoring-cerf-v8uog2` (RC10D.2C, pull request 13) — **Head:** `claude/beautiful-bardeen-4cx3x2` — to be opened as **draft**

---

## What this does

Corrects CLAUDE-018, -022, -023, -024, -083, -084, -086 and -102, and sixteen more mistakes on the same paths.

* **Passwords of a backup wait on another machine** until somebody at that machine has confirmed or replaced them. On the same healthy installation the present ones stay. Nothing that was locked, demoted or deleted comes back by a restore or its undoing.
* **Only administrators push with the git credential of the server,** and accounts to which they have allowed it. Asked again right before sending.
* **A right ends with everything that hangs on it**, also while somebody is signing in, a worker waits for work, or an evaluation is running.
* **Accounts are managed on the host**: list, create, disable, demote, sign out, confirm, remove with a transfer of everything they own. The last administrator who can sign in is protected.
* **A browser belongs to one person at a time.** Tabs follow each other; the next person gets nothing of the one before; messages say what is wrong.

## What an operator notices

* After a restore on another machine: `./airagctl user confirm`. Without it nobody can sign in. This is separate from `./airagctl reconcile`.
* Ordinary accounts cannot push any more: `./airagctl user allow-push NAME`.
* Disabling the only administrator needs `--force`.
* Workers end when the administrator who let them in is disabled, demoted or removed.

## Evidence

Numbers, and where they were measured: `docs/rc10d3a/TEST_RESULTS.md`. In short: every correction has a test that fails on RC10D.2C; 52 mistakes put into the code one by one are all noticed; a restore was ended at every step, on the same and on a fresh machine; thirteen recovery drills and fifteen storage drills; moves and upgrades with real images.

## Not done

No push to a real host, no real provider, no real second machine. Copying an old data directory by hand is not noticed. A restore made *by* an older version does not know the wait. A push still does not look at the class of a project (RC10D.3B). **No migration; the schema stays 18.** Not an independent audit, and not a claim of readiness for production.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_018uPxKjEBvAJkKSAdtEXtmY
