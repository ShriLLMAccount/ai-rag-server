# Findings of RC10D.3A

Review A is `claude/serene-meitner-ywqvsw` @ `0ad00c2` (`CLAUDE-…`), review B `codex/rc10b-independent-review` @ `a792150` (`CODEX-…`). Both were read, not merged. Each finding was tried again on the exact baseline `6d63082`. "Evidence" names the tests; every one with `defect` in its name **fails on the baseline** and passes now ([TEST_RESULTS.md](TEST_RESULTS.md#against-the-baseline)).

Files of tests: `S` = `tests/integration/test_rc10d3a_sign_in.py`, `R` = `…_recovery.py`, `A` = `…_accounts.py`, `W` = `…_workers.py`, `C` = `…_airagctl.py`, `B` = `tests/e2e/session_walk.cjs` (browser).

## The eight that were assigned

| ID, severity | On the baseline | Root cause | Correction | Evidence | What stays |
|---|---|---|---|---|---|
| **CLAUDE-018** P3 | confirmed | The route asked only whether the project is one's own. The credential belongs to the server | Pushing needs the rights of an administrator or a grant (`user allow-push NAME`). Asked at the start and again right before git is started. The page says so before one tries | `A` `…does_not_push…`, `…can_be_allowed_and_taken_back`, `…withdrawn_while_a_push_is_prepared…` | One credential for all who may push. That a push ignores the class of the data is CLAUDE-017, for RC10D.3B |
| **CLAUDE-022** P4 | confirmed: a body of 3 MB was read in full before "401" | The framework reads and parses the body before it asks who sends it | `KnownBeforeBodyMiddleware`: more than 64 KB is read only from somebody with a session, or a worker with a token. It also holds for the worker interface, on its own port and on the main one | `S` `…large_body…`, `W` `…large_body…` | 64 KB are read from anybody: the form for signing in |
| **CLAUDE-023** P4 | confirmed | The commands were `create`, `set-password`, `disable`, `enable`, `list` | `grant-admin`, `revoke-admin`, `sessions`, `end-sessions`, `remove` with a transfer, `confirm`, `allow-push`, `deny-push`, for the host too (`airagctl user …`): [ACCOUNT_MANAGEMENT.md](ACCOUNT_MANAGEMENT.md) | `A`, `C` | No page for it, on purpose: accounts are decided on at the machine |
| **CLAUDE-024** P4 | confirmed: ten wrong passwords of one person locked out everybody behind the same address | Failures were counted per address, whoever they were about | An address is stopped for failing with ten different **names**; a name is stopped for failing five times. The right password clears only its own name | `S` `…one_person…`, `…many_names…` | Who knows a name and shares the address can still lock this one name for five minutes. Who is signed in goes on |
| **CLAUDE-083** P2 | confirmed | Every failure of `/me` was "signed out", every failure of a sign-in "wrong" | "Wrong name or password", "too many attempts, wait N minutes", "no connection", "the server is in trouble" and "waits for a confirmation" are different. Without an answer no password is asked for, and the page tries again by itself | `B` steps 1 to 3 | |
| **CLAUDE-084** P2 | confirmed | The page kept the token of the session that it was loaded with | The server names this refusal (`code: csrf`). The page then asks who is signed in, and sends the request **once** more, only if it is the same person. The refused request had not been begun | `B` `…first one goes on working`, `…sent once…` | |
| **CLAUDE-086** P3 | confirmed, and more: dialogs, lists and the views of an administrator stayed too | Nothing tied what a tab remembers to a person | Every request names the person of the page; the server refuses it (409) if the browser belongs to somebody else by now. Another person: the store of the tab is emptied and the page loaded again, in all tabs. The same person gets the drafts back | `B` steps 4 to 7, 11 | Until somebody else signs in, a draft can be read with developer tools by whoever sits at the device. Signing out removes it at once |
| **CLAUDE-102** P4 | confirmed | Withdrawing an enrolment skipped workers that had been quiet; coming back was written without looking again | Both states are revoked, and coming back is one transaction with the look at the revocation | `W` `…quiet…`, `…coming_back…` | |

## Found in this batch

| No. | Severity | On the baseline | Correction | Evidence |
|---|---|---|---|---|
| **AUTH-1** | P1 | A restore on another machine makes the passwords of the backup valid, also those that were given up because somebody else knew them. Decided by the owner for this batch | They wait for a confirmation at the machine: [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md) | `R`, drill M, crash test `fresh` |
| **AUTH-2** | P2 | `undo-restore` chose the password by the time of its change. A clock that was wrong brought the earlier one back | What the restore has put in place is written down; what differs from it was changed since | `R` `…whatever_the_clock_said`, `…whatever_happens…` |
| **AUTH-3** | P2 | An account deleted since a backup, whose name somebody else has now, came back **enabled** and replaced the present one. One that was deleted came back with its old password after enabling | It comes back disabled, and its password waits | `R` `…deleted…` (3) |
| **AUTH-4** | P2 | Disabling, demoting or a new password **while** the old password was being checked (a tenth of a second and longer) was overtaken: a session was made | The account is read again in the transaction that makes the session | `S` (4 cases) |
| **AUTH-5** | P2 | An administrator resets a password because it is known to others; whoever knows it changes it at the same moment, and theirs wins and keeps a session | The change is refused (409) if anything was changed since the check | `S` `…reset…` |
| **AUTH-6** | P2 | A worker that waited for work (up to 30 s) when it was revoked still got the next question | Looked at again in the transaction that gives out work, and for everything that it sends | `W` (4) |
| **AUTH-7** | P3 | Enrolments and workers outlive the administrator who made them, and who knows the token | They end when the account is disabled, demoted or removed | `W` `…end_with_their_rights` (3) |
| **AUTH-8** | P3 | An evaluation goes on, and may cost money, after its owner has lost the rights for it | It is cancelled within seconds | `A` `…evaluation…` |
| **AUTH-9** | P3 | The only administrator can be disabled by a typing mistake | Refused, unless `--force` is given. Two who remove each other at the same moment: one is refused | `A` (2) |
| **AUTH-10** | P3 | What the command line does with accounts and worker tokens was not in the audit log | It is, in the same transaction | `A` `…audit_log` |
| **AUTH-11** | P3 | After the clock was set back, sessions and worker tokens were valid for longer by that much | What was made, or last used, more than five minutes in the future ends | `S`, `W` `…clock…` |
| **AUTH-12** | P3 | Somebody who signs in where another person was signed in replaces the cookie, and the former session went on to be valid, unseen, for up to a week | The former session of this browser ends in the same transaction | `S` |
| **AUTH-13** | P3 | "Sign out" showed the sign-in page also when the server had not heard of it. The session went on | The page says "You are still signed in" and offers to try again | `B` `…did not work…` |
| **AUTH-14** | P4 | Asking about ever new names made the memory of the limits grow without an end | Asking leaves nothing behind | `S` |
| **AUTH-15** | P4 | Two `create` of one name at the same moment: a trace of the program instead of a message | "username already exists" | `A` |
| **AUTH-16** | P4 | A page that is left while it is being built took its address from the bar, which already named the next one, and asked for a conversation called `status`. Met by a browser test on GitHub | Chat, agent and reviews use the address that they were opened with | `B` `leaving a page…` |

## Already corrected before, and looked at again

| ID | |
|---|---|
| CODEX-05 P1 (undoing a restore brought back older rules and costs) | Corrected by RC10D.2B. Here extended to the right to push |
| CLAUDE-077 P3 (undoing puts data of a newer schema back) | Corrected by RC10D.2B: refused before anything is moved (drill L) |

None of the eight was disproved.

## Related, and left for later

| ID | Why not here |
|---|---|
| CLAUDE-017 P2 (a push ignores the class of the data) | Privacy of what leaves the computer: RC10D.3B |
| CLAUDE-006 P1, CLAUDE-082 P2 (a provider that was removed stays approved; an older form gives a permission back) | Permissions of providers: RC10D.3B |
| CLAUDE-085 P2 (two tabs show different providers) | Where a text goes: RC10D.3B |
| CLAUDE-015 P2, CLAUDE-021 P4 (secrets that are not blacked out; what is typed as a name stands in the audit log) | Blacking out secrets: RC10D.3B or 3C |
| CLAUDE-032 P3 (a job whose answer was lost), CLAUDE-069 P2 (long writes hold up the server) | Work and load: RC10D.3C and later |
