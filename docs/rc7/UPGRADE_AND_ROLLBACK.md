# Upgrade and rollback

```bash
git fetch && git checkout <new version>
./airagctl --dry-run upgrade      # what would happen, and whether anything speaks against it
./airagctl upgrade
./airagctl rollback               # if you want to return later
```

RC7 has the same database schema as RC6 (7). Going from RC6 to RC7 and back changes no table.

## What `upgrade` does

| Step | If it fails |
|---|---|
| Checks machine, disk and `.env`, builds the new image beside the present one | nothing has changed; the present version kept running |
| Tries the migrations on a copy of the database, with the new version | the same |
| Checks the configuration with the new version | the same |
| Stops the application, keeps the present image as `airag:previous`, makes a verified backup `airag-before-upgrade-…` | the present version is started again |
| Migrates a **copy**, checks it, and exchanges it for the database by renaming | the present version is started again, on its untouched database |
| Starts the new version and waits until `/healthz` is good | the previous version is put back, together with its data if the schema has changed |

The database that is in use is never migrated in place, so an interruption at any moment leaves either the old or the new one.

`airag serve` of a newer version does the same by itself when it finds older data: backup, copy, exchange. All other commands of `airag` refuse data of another version instead of changing it. That was different before RC7.

## Rollback

**Checking out the old commit does not undo a migration.** An older version refuses a newer database, and that is right. The way back is the backup that the upgrade made:

* Same schema (RC6 ↔ RC7): only the image is exchanged. Nothing is lost.
* Changed schema (RC5 → RC7): the image is exchanged **and** the backup from before the upgrade is restored. What was done since the upgrade is moved into `pre-restore-<time>/` and is not visible in the old version. Everybody signs in again.

`rollback` can be used until the next upgrade: only one previous image is kept. For older ones check out that version, `./airagctl build`, and restore a backup that it can read.

After a rollback the checkout still has the new files. Check out the old version as well before you build again.

## From which versions

| From | Result |
|---|---|
| RC6 (schema 7) | tested with data that RC6 wrote, in containers, with rollback |
| RC5 (schema 6) | tested the same way |
| RC2, RC3, RC4 | the migrations are tested with databases of these versions; a complete move was not |
| An archive made by RC5 or RC6 | can be restored by RC7; it is migrated at the next start |

The first upgrade **to** RC7 uses the `airagctl` of the new checkout. If the installation was started with `docker compose` before, there is no difference: `.env`, the data directory and the project name stay the same.
Two things to look at in an old `.env`: the user is 1000 unless `AIRAG_UID` says something else, and the processor limit, formerly 3, is now "none" unless `AIRAG_CPUS` is set.

## Messages

| Message | Meaning |
|---|---|
| the data was used by a newer version | An older version was started on newer data. Start the newer one, or `./airagctl rollback` |
| not enough free space | An upgrade needs room for a backup and for one more copy of the database. `./airagctl prune N`, `./airagctl cleanup --previous-data`, or a larger disk |
| the new version does not accept the configuration | A setting in `.env` or the TOML file has a wrong name or value; the message says which. Nothing was changed |
| migration N is not the one that this version contains | The database was made by a build with other migrations, for example from another branch. Do not continue; restore a backup |
| the upgrade was undone; the previous version runs again | The new version did not become healthy within 3 minutes. The log is above the message |
