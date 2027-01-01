# Checklist for the owner: recovery on your own machine

None of this was done by the development. Use a copy of your data or invented data first. Every command can be repeated.

## Once, before you rely on it

| | Do | Right if |
|---|---|---|
| ☐ 1 | `./airagctl backup`, then `./airagctl backups` | the new one says `good when it was checked`. If `incomplete`: `./airagctl verify NAME` names the files; look for them in older backups |
| ☐ 2 | `./airagctl verify NAME --trial-restore` | `"usable": true` and `"uploads_not_as_recorded": 0` |
| ☐ 3 | **Choose the disk or place of the encrypted second copy** ([why and how](../rc7/BACKUP_AND_RECOVERY.md#the-second-copy-on-another-disk)). With `age`: `./airagctl export-backup NAME - \| age -p -o /mnt/usb/NAME.age` | the file is there, and the passphrase is somewhere else than the file and this machine |
| ☐ 4 | Get that copy back: `age -d /mnt/usb/NAME.age \| ./airagctl import-backup -` | "imported and verified"; `./airagctl backups` lists it as `imported` |
| ☐ 5 | Restore it on another machine or in a second checkout with another data directory and other ports. Before anybody else can reach it: new passwords for accounts whose password was changed since the backup, or that should not come in any more ([how](../rc7/BACKUP_AND_RECOVERY.md#passwords-after-a-restore-on-another-machine)) | you can sign in, search, open a document and read a conversation |
| ☐ 6 | There: `./airagctl reconcile`, compare with the accounts at your providers, then with the numbers and `--confirm` | before it, Costs → Connections says that nothing leaves your network; after it, the mode you chose |
| ☐ 7 | Copies of `.env` and `configuration/` by a private way | they are **not** in a backup |
| ☐ 8 | Timer for the daily backup (`deploy/systemd/airag-backup.*`) | tomorrow there is a new one |
| ☐ 9 | The clock is set by the network (`timedatectl`: `System clock synchronized: yes`) | budgets and limits begin anew at 00:00 UTC, so they depend on it |

## Before every upgrade

| | Do | Right if |
|---|---|---|
| ☐ 10 | `./airagctl --dry-run upgrade` | it names the migrations and no missing or damaged file. If it names one: look for it in older backups (`verify`, `unpack`) before you think of `--accept-incomplete-backup`; with that, what it names cannot be brought back |
| ☐ 11 | `./airagctl upgrade` | healthy. Keep the `airag-before-upgrade-…` until you trust the new version |
| ☐ 12 | On a copy, once: `./airagctl rollback` | the old version runs with its data |

## With a physical machine only

| | Do | Right if |
|---|---|---|
| ☐ 13 | With invented data: switch the machine off hard during `backup`, during `restore` and during `upgrade` | it starts, with the old or the new data, and `./airagctl backups` shows no damaged backup as good |
| ☐ 14 | How long do backup, verify and restore take with your data? | write it down in `docs/HARDWARE_VALIDATION_REQUIRED.md`, A11 |

## When it happens

1. Do not delete anything. Copy the data directory somewhere if there is room.
2. `./airagctl backups`, then `verify` of the newest `good` one. What the list says is what was found at the last check.
3. `./airagctl restore NAME`. The present data is moved aside, not deleted.
4. Read what it says: how many accounts can sign in with the password of the backup, whose is known to be an old one, rules that were kept, and whether a reconciliation is needed.
5. `./airagctl undo-restore` if it was the wrong one.
6. `./airagctl cleanup --previous-data` only when you are sure.
