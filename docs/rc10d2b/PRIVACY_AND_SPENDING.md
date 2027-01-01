# Privacy and spending during recovery

A backup is a picture of the past. Restoring it, undoing that, or returning to an older version must not allow again what was forbidden in the meantime, and must not make money unspent.

## The rule

Before earlier data takes its place, it is compared with the present data (`ops/policy.py`), inside one transaction of the coming database:

| What | Which one holds |
|---|---|
| Offline mode | the stricter |
| A provider: in use at all, "only free", nobody has decided, what it may receive, budgets, limits per day, limit of unknown costs | the stricter of each. Of the prices the higher |
| A provider or search service that was deleted since | comes back switched off |
| A provider whose address, kind or key variable has changed | comes back switched off, because its permissions were given for another receiver |
| A search service: in use, limit per day, its confirmation that it is free | the stricter |
| Confidentiality of projects, conversations and files | the stricter |
| Consent to send all documents to an embedding model, and the choice of a model outside for embedding or reranking | not given again |
| Locked or deleted accounts, rights of an administrator | stay locked or taken away |
| Costs | the union, request by request. The same request is there once |
| Requests and questions per day | the greater of both, for each day |
| A provider "only free" that has reported a cost | stands still |
| Passwords | the present one for an account that is surely the same; otherwise that of the data that comes back, and it is said: [SIGN_IN_AFTER_RECOVERY.md](SIGN_IN_AFTER_RECOVERY.md) |

Every difference is printed. Whoever wants the looser rule sets it again by hand.

## Undoing does not punish

A restore from an old backup can be stricter than the present data only because it is old: a limit that was lower then. Nobody has decided that. So the restored database remembers where it differs from what it has replaced. `undo-restore`
takes over only what has changed **since** the restore. Restore and undo at once give back exactly the rules from before. Use always counts.

## Not known is not zero

Nothing can be compared if the data directory is empty (another machine), its database is damaged or lost, it belongs to another installation, the backup is from before RC9 and has no record of costs while providers were used, or uses or costs are recorded on a day that the clock
says is still to come, from tomorrow (UTC) on. Then **nothing leaves the own network** (mode *own network*, whatever is chosen), until somebody on the machine says what applies:

```bash
./airagctl reconcile                 # why, and for each account outside what is recorded. Changes nothing
```

```bash
./airagctl reconcile --spent-today PROVIDER=1.50 --spent-month PROVIDER=20 --requests-today PROVIDER=40 --confirm
```

* Numbers come from the account at the provider. They can only be raised, never lowered, and an unknown name or a number that is none changes nothing at all.
* A page or a request cannot end it. It stays through restarts, further backups and restores.
* What was entered is a record of its own with the purpose `reconciled`, and is in the audit log.
* A restore over the same healthy installation asks for nothing.

## Limits

* The comparison needs the present database to be readable. If it is not, the wait above is the answer.
* Use on days to come counts as used today, with and without a restore, until those days have passed. So a limit can be reached early after the clock was wrong; it is never open twice. A clock that runs ahead gives a new allowance each "day", and nothing can notice that before it is set right.
* Whether two databases belong to the same installation is decided by common accounts. If neither has any, they count as the same.
* Content that was **deleted** since comes back with a restore, as it always did. If it is a provider or an account it is switched off.
* Costs that the other machine causes *after* you have reconciled are not seen. Do not run both.
* A provider can correct its bill later. The application knows only what it was told.
