# Accounts

On the host, in the directory of the installation. Without Docker the same words follow `airag` instead of `./airagctl`. Everything here works while the server runs, counts from the next request on, and is written into the audit log.

| What | Command | |
|---|---|---|
| who there is | `./airagctl user list` | says who is disabled, who may push and who waits |
| a new account | `./airagctl user create NAME` | with `--admin` an administrator; asks for the password |
| a new password | `./airagctl user set-password NAME` | ends all its sessions, and the wait after a restore |
| **lock somebody out** | `./airagctl user disable NAME` | can be undone. Ends its sessions, its work within seconds, and the workers that it let in. Nothing is deleted |
| let them in again | `./airagctl user enable NAME` | workers have to be let in anew |
| rights | `./airagctl user grant-admin NAME`, `… revoke-admin NAME` | |
| pushing to git | `./airagctl user allow-push NAME`, `… deny-push NAME` | with the one credential of the server. Administrators may anyway |
| where somebody is signed in | `./airagctl user sessions NAME` | |
| sign them out | `./airagctl user end-sessions NAME` | with `--session ID` only there; `end-sessions --everybody` for all |
| after a restore | `./airagctl user confirm` | [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md) |
| remove for good | `./airagctl user remove NAME --transfer-to OTHER` | see below |

Everybody can change their own password and sign out everywhere, in the menu with their name.

Workers: `airag worker-token list` and `airag worker-token revoke ID`. What was made by somebody who is disabled, demoted or removed is revoked by itself.

## The last administrator

Disabling or demoting the only administrator who can sign in is refused. One who is disabled, or who waits after a restore, does not count. `--force` does it all the same: then the browser has nobody who can administer, until `./airagctl create-admin NAME`.

## Removing an account

**Prefer `disable`.** It does everything that matters for security and can be undone.

1. Only a disabled account can be removed, and only when its work has ended.
2. If it owns anything, the removal is refused until you say who gets it. Nothing is ever deleted with an account.
3. Before the question you see how many projects, conversations, files and so on go over. **The other account can read them from then on.**

| | |
|---|---|
| projects, conversations, files, reviews, runs, memory, evaluations | go to the other account, with their class and everything in them. No file is moved |
| audit log | stays as it is, with the number of the account; the removal is added, with the name and what went where |
| backups made before | still have the account. If one is restored, it comes back **disabled**, and its password waits |
| sessions, enrolments and workers, the right to push | end |

The rights of the one who was removed do not go over.
