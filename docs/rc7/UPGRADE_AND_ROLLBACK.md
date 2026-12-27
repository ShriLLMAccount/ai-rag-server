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
| Stops the application, keeps the present image as `airag-previous:<project>`, makes a verified backup `airag-before-upgrade-…` | the present version is started again |
| Migrates a **copy**, checks it, and exchanges it for the database by renaming | the present version is started again, on its untouched database |
| Starts the new version and waits until `/healthz` is good | the previous version is put back, together with its data if the schema has changed |

The database that is in use is never migrated in place, so an interruption at any moment leaves either the old or the new one. After an interruption `./airagctl upgrade` goes on, `./airagctl start` starts what is there, and
`./airagctl rollback` returns. A connection that drops does not interrupt it; what was said is in `.airagctl/last.log`.

`./airagctl build` by itself changes nothing that runs. The version to return to is the one of the running container, also if the image was built before. With the sandbox its image is exchanged and returned together with the application.

`airag serve` of a newer version does the same by itself when it finds older data: backup, copy, exchange. All other commands of `airag` refuse data of another version instead of changing it. That was different before RC7.

## Rollback

**Checking out the old commit does not undo a migration.** An older version refuses a newer database, and that is right. The way back is the backup that the upgrade made:

* Same schema (RC6 ↔ RC7): only the image is exchanged. Nothing is lost.
* Changed schema (RC5 → RC7): the image is exchanged **and** the backup from before the upgrade is restored. What was done since the upgrade is moved into `pre-restore-<time>/` and is not visible in the old version. Everybody signs in again. RC5 does not know that its data was restored: agent runs that were under way when the backup was made go on by themselves, and may
  repeat a request or a command in the sandbox that RC7 has already made. Cancel or pause them before the upgrade if that matters.

`rollback` can be used until the next upgrade: only one previous image is kept.

After a rollback to RC6 or older the checkout still has the new files, and that is useful: `airagctl` exists since RC7. Until the next upgrade it can start, stop, make, check and restore backups with the old version, and it says
what the old version cannot do. The daily `prune` does not work in that time; the daily backup does, so look at the space.

**An older version from its own checkout** (only if the image is gone) is built and used with Docker Compose, because it has no `airagctl`:

```bash
git checkout <old version>
docker compose build
docker compose stop
docker compose run --rm -T app backup restore /data/backups/NAME --target-dir /data --force   # a backup that this version can read
docker compose up -d
```

## From which versions

| From | Result |
|---|---|
| RC6 (schema 7) | tested with data that RC6 wrote, in containers, with rollback |
| RC5 (schema 6) | tested the same way |
| RC2, RC3, RC4 | the migrations are tested with databases of these versions; a complete move was not |
| An archive made by RC5 or RC6 | can be restored by RC7; it is migrated at the next start. These archives lack empty directories and links, so a Git repository could be unusable; RC7 makes the directories that Git needs. Links do not come back |

The first upgrade **to** RC7 uses the `airagctl` of the new checkout. If the installation was started with `docker compose` before, `.env`, the data directory and the project name stay the same.
Three things to look at in an old `.env`: lines have to be written as `NAME=value` with the value itself (`airagctl` names the line otherwise), the user is 1000 unless `AIRAG_UID` says something else, and the processor limit, formerly 3, is now "none" unless `AIRAG_CPUS` is set. If the installation came from another directory that still exists, use that one: `git fetch && git checkout <new version>` there.

## Messages

| Message | Meaning |
|---|---|
| the data was used by a newer version | An older version was started on newer data. Start the newer one, or `./airagctl rollback` |
| not enough free space | An upgrade needs room for a backup and for one more copy of the database. `./airagctl prune N`, `./airagctl cleanup --previous-data`, or a larger disk |
| the new version does not accept the configuration | A setting in `.env` or the TOML file has a wrong name or value; the message says which. Nothing was changed |
| migration N is not the one that this version contains | The database was made by a build with other migrations, for example from another branch. Do not continue; restore a backup |
| the upgrade was undone; the previous version runs again | The new version did not become healthy within 3 minutes. The log is above the message |
