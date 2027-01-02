# Who can sign in after a recovery

**This is the state of RC10D.2B.** What holds since RC10D.3A: [../rc10d3a/SIGN_IN_AFTER_RECOVERY.md](../rc10d3a/SIGN_IN_AFTER_RECOVERY.md).

What RC10D.2B does, what it does not, and a design for RC10D.3. The owner's decision: keep the present passwords where it is surely the same installation and the same account; elsewhere no silent return of an old password, and nobody locked out for good.

## What holds now

| Case | Password that is valid afterwards | Locked accounts, rights | Sessions, worker tokens |
|---|---|---|---|
| Restore over the same installation, its table of accounts undamaged, the same number and name of the account | **the present one** | what was locked or taken away stays so | all end |
| The same, but the stored password cannot be read (damaged) | that of the backup; the account is named | the same | all end |
| An account with the same name and another number (made anew since) | that of the backup; named | the same | all end |
| An account that was deleted since | none: it comes back locked | locked | all end |
| The table of accounts is damaged (`PRAGMA integrity_check(users)`) | that of the backup; named as far as readable | what can be read holds | all end |
| Another machine, an empty directory, no database, another installation | that of the backup; the restore says how many accounts that are, and the commands | of the backup | all end |
| `undo-restore` | the one that was set later | the stricter | all end |

The comparison is made inside the transaction that carries over the other rules (`ops/policy.py`, `passwords`), before the restored data takes its place. If the process ends in between, either the former data is there or the restored with the present passwords.

**Why the present table has to be sound.** If the disk has damaged it, its passwords are the one thing that must not be copied: an unreadable one locks the owner out of the restored data too.

**Undoing.** Data that lies aside since a restore by an older version can have the newer password, while the data in its place has the old one of the backup. So the later change (`users.updated_at`) decides there.

## What is not solved: another machine

Nobody can find out there whether the backup's password was given up later. Three answers were looked at:

| | Protects against an old password | Can lock out for good | Decision |
|---|---|---|---|
| Say it, and give the commands (now) | only if the operator does it | no | RC10D.2B |
| Lock all accounts at such a restore | yes | no: `airag user create --admin` on the machine. But each timer, script and user stands still without a word on the sign-in page | not without the page |
| **Wait for a confirmation, like the one for requests outside** | yes | no | proposed for RC10D.3 |

### Proposal for RC10D.3

1. A restore that cannot compare writes `sign_in_hold` into `settings`, in the same transaction as `recovery_hold`. It needs no migration.
2. While it is set, a right password of an account that came with the backup is answered with a text of its own ("this installation was restored; its administrator has to confirm the accounts on the machine"), only after the password was checked, so that it tells nothing to strangers. Worker tokens are gone anyway.
3. It ends for one account with `airag user set-password NAME` or `airag user confirm NAME`, and for all with `airag user confirm --all`, only on the machine. Each is in the audit log.
4. `rollback` is refused while it is set, as with the wait for a reconciliation, because an older version does not know it.
5. To be decided before: whether `reconcile --confirm` and this are one step, so that a move does not need two; what `airagctl restore` asks by itself in a terminal; how the page speaks to users who are no administrators; service accounts that only use tokens.
6. To be tested: both locks at once, a restore in a restore, undoing, an interrupted process at each step, the limit for failed sign-ins (a held account must not use it up), time differences between "wrong" and "held".

It changes the sign-in itself, its page, its limits and the audit log. That is too much to add to a batch about backups at its end; hence the procedure by hand until then: [../rc7/BACKUP_AND_RECOVERY.md](../rc7/BACKUP_AND_RECOVERY.md#passwords-after-a-restore-on-another-machine).
