# Order of corrections

Nothing here was carried out. The other independent review comes first; the two lists have to be brought together before anything is changed.
Sizes: S = up to half a day, M = one to two days, L = more. They are the reviewer's guesses from reading the code.

## A. Before the trial on the laptop

No finding blocks an isolated trial with invented documents (no P0). These are cheap and make the trial tell more:

| Finding | Why now | Size |
|---|---|---|
| CLAUDE-006 (P1) providers removed from the file stay in use | the trial plan avoids the file; with it, a withdrawn provider keeps receiving text | S |
| CLAUDE-052 (P1) edited or deleted files stay in the search | everybody meets it on the first day | M |
| CLAUDE-035 (P1) deleted text stays in the full-text index and backups | must be right before anything real is loaded; an existing index needs one rebuild | S–M |
| CLAUDE-051 SQLite with a known rare fault | choose or build a base with a corrected version | S–M |
| CLAUDE-070 orderly stop looks like "cancelled by the user" | otherwise the restart tests of the trial are hard to read | S |
| CLAUDE-078 imported backup under another name is invisible | the recovery drill runs into it | S |

## B. Before private data

| Group | Findings | One correction for the group |
|---|---|---|
| Text that should be gone | 035, 036, 039, 040, 041, 045, 047 | one place that lists everything a document, conversation or project owns and deletes it, with a test that searches the files of the database |
| Data classes and secrets | 006, 015, 017, 031, 082 | the check of the class at every exit (push included); a version number with each saved form |
| Loss in rare cases | 037, 038, 044 | references counted before a file is deleted; a refused patch is undone completely |
| "Confirmed" that is not true, and right answers that are withheld | 002, 053, 054, 055, 056, 110, 112, 113 | read tables of all formats into the same form; compare modal verbs; do not confirm other languages, or say so; softer words than "every statement was found" |
| Reviews | 068 | the state of a stage from all its steps, not from the present round |

Until then the document types to avoid are Excel, `;` CSV and TSV for questions about values, and files with keys in them.

## C. Soon, during normal use

| Group | Findings |
|---|---|
| The server must not stand still | 069, with 074 and 046 |
| Two tabs, double clicks, failing server | 003, 083, 084, 085 |
| Reading of files | 010, 057, 058, 062, 064, 065 |
| Costs | 026, 027, 028, 029, 030: before a paid provider is used |
| Settings that do nothing or are accepted wrongly | 007, 008, 009, 011 |
| Coding agent | 092 to 095: before results of the agent are applied without reading them; 096 |
| Measurements that are missing | 025: one live trial of each provider kind that will be used; 097 and 098: measure the agent again with this version; 111: hours of mixed work in CI |
| Tests | 100: the 26 ready tests in `review/rc10a/repro/tests/test_for_survivors.py`, before any rearrangement of the code |
| Very large workspaces | 108 |
| Other P3 | 016, 018, 032, 042, 043, 050, 059, 060, 061, 063, 071, 072, 073, 077, 086 to 090, 001, 004, 109 |

## D. Can wait

All P4 findings; the larger rearrangements in [FUTURE_OPTIMIZATION.md](FUTURE_OPTIMIZATION.md) (013, 014). No rearrangement before A and B are done and tested: a smaller program is easier to correct, but a moving one is hard to review.

## Rules for the work

1. One correction, one failing test first. For most confirmed defects a script in `review/rc10a/repro` shows the present behaviour.
2. The three P1 findings each touch stored data or stored settings. Each needs an answer to: what happens with an installation that already has the wrong state?
3. Published migrations stay as they are; corrections of data come as new ones.
4. After group B: the held-out set may be run once more to compare. It must not be used to tune.
