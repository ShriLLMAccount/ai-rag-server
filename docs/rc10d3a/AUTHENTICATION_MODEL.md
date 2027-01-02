# Who may do what, and when it ends

## Three roles, and no more

| | May | Counts |
|---|---|---|
| **Whoever has the machine** | everything about accounts: create, confirm, reset, disable, remove. No password of the application is asked for, and no lock of the application is in the way | always. This is the way back in |
| **Administrator** | providers, costs, workers, backups, evaluations, and pushing | asked anew at each request |
| **Everybody else** | their own projects, conversations and files. Pushing only with a grant | asked anew at each request |

There is no page that changes accounts. So nobody who takes over a browser of an administrator can make accounts, and nobody can be locked out by a mistake in a page.

## Signing in

1. At most 64 KB are read from somebody who is not signed in. The origin has to be the page itself.
2. Limits: five failures for one name from one address, ten different names from one address, each in five minutes. At most two passwords are checked at the same time, because each check takes 32 MB.
3. The password is checked outside of any transaction. It takes about a tenth of a second on purpose, and nobody else waits for that.
4. In one transaction the account is read **again**. If it was disabled, removed or given another password meanwhile, nobody gets in. Then the session, the end of the former session of this browser and the entry in the audit log are written, or none of them.

What a stranger can learn: that a name and a password do not go together, that they have to wait, or that the server is in trouble. An unknown name, a wrong password and a disabled account give the same answer after the same work. That an account waits after a restore is only said to somebody who knows its password.

## A session

| Ends when | |
|---|---|
| signing out, here or everywhere | at once. If the server did not hear of it, the page says so |
| a new password, by anybody | at once, all sessions of the account |
| the account is disabled or removed, or its sign-in waits | at once |
| `user end-sessions` | at once |
| a restore or the undoing of one | all sessions of everybody |
| 168 hours, or 24 hours without use | the numbers are settings |
| the clock was set back by more than five minutes | at once: nobody knows how old the session is |

A restart does not end it. Only the hash of its token is stored.

**What already runs** when a session ends: an answer that is being written goes on until its end, because closing a laptop must not lose it. It is different when the *account* is disabled: its work is ended within seconds.

## The browser

Every request of the page carries the token against forged requests, and the number of the person whose page it is. So a tab that was left open cannot act as the one who signs in next.

| | The page |
|---|---|
| the session has ended | covers everything, closes dialogs, asks for the password. Drafts stay in the tab for the same person |
| somebody else has signed in, in any tab | empties the store of the tab and loads itself again |
| signed out | the same |
| the same person has signed in anew in another tab | takes the new token and repeats the **one** request that was refused, which the server had not begun |
| no answer, or an error | repeats nothing that changes something. It asks the person |
| a right was taken away | the parts that need it disappear within a minute, or when the tab is looked at. The server refuses at once in any case |

## Rights that are withdrawn while something is under way

| | |
|---|---|
| a push | asked again right before git is started |
| work of a disabled account (answers, runs, commands, reviews, evaluations) | ended within seconds, also if the command came from another process; also what was approved before |
| evaluations of somebody who is no administrator any more | the same |
| a worker that waits for work, or sends an answer | looked at again in the transaction that gives or takes |
| enrolments and workers of a former administrator | revoked in the same transaction |
| a request of an administrator that has already begun | ends as it was begun. That is a matter of milliseconds |

## Where it is

`auth/service.py` (accounts, sessions, the last administrator), `auth/passwords.py` (`held`), `auth/ratelimit.py`, `api/middleware.py` (`KnownBeforeBodyMiddleware`), `api/deps.py`, `workers/broker.py` (`_let_in`), `ops/policy.py` (`sign_in`: what a restore does), `frontend/static/js/app.js` and `api.js`.

Rules for new code: nothing expensive inside `tx()`, and look again inside it. What only administrators may start has to end with their rights (`AppContext.end_work_of_disabled`). A new table with an `owner_id` is transferred by itself when an account is removed; one that belongs to an account in another way has to be thought of. What a page keeps outside of the store of its tab has to go on `airag:forget`.
