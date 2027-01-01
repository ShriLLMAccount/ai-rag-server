# Upgrade and rollback

```bash
git fetch && git checkout <new version>
./airagctl --dry-run upgrade      # what would happen, and whether anything speaks against it
./airagctl upgrade
./airagctl rollback               # if you want to return later
```

| Version | Database schema | Going on from the version before |
|---|---|---|
| RC5 | 6 | |
| RC6, RC7 | 7 | RC6 ↔ RC7: no table changes |
| RC8 | 9 | the schema changes: a backup is made, and a rollback restores it |
| RC9 | 18 | the schema changes, in nine steps, all in one upgrade |
| RC10D.1, RC10D.2A, RC10D.2B | 18 | no table changes; a rollback to RC9 exchanges only the image |

`./airagctl preflight` shows the schema of an installation (`database`).

## What `upgrade` does

| Step | If it fails |
|---|---|
| Checks machine, disk and `.env`, builds the new image beside the present one | nothing has changed; the present version kept running |
| Tries the migrations on a copy of the database, with the new version | the same |
| Checks the configuration with the new version | the same |
| Stops the application, keeps the present image as `airag-previous:<project>`, makes a verified backup `airag-before-upgrade-…`. After an interruption the same one is used again if the data is unchanged **and** the backup can still be read from beginning to end and is the file that was written; otherwise a new one is made and the old file stays | the present version is started again |
| Migrates a **copy**, checks it, and exchanges it for the database by renaming | the present version is started again, on its untouched database |
| Starts the new version and waits until `/healthz` is good | the previous version is put back, together with its data if the schema has changed |

The database that is in use is never migrated in place, so an interruption at any moment leaves either the old or the new one. After an interruption `./airagctl upgrade` goes on, `./airagctl start` starts what is there, and
`./airagctl rollback` returns. A connection that drops does not interrupt it; what was said is in `.airagctl/last.log`.

`./airagctl build` by itself changes nothing that runs. The version to return to is the one of the running container, also if the image was built before. With the sandbox its image is exchanged and returned together with the application.

`airag serve` of a newer version does the same by itself when it finds older data: backup, copy, exchange. All other commands of `airag` refuse data of another version instead of changing it. That was different before RC7.

**An incomplete backup does not permit an upgrade that changes the schema.** If uploads or workspaces are missing or damaged on the disk, the backup before the upgrade cannot have them, and it would be the only way back. The trial finds that before
anything is stopped and names the files. Put them back (from an older backup, with `./airagctl unpack`), or say that you accept it: `./airagctl upgrade --accept-incomplete-backup`. A server that upgrades by itself stops with the same message;
`docker compose run --rm app upgrade --accept-incomplete-backup` is the way without `airagctl`.

## Rollback

**Checking out the old commit does not undo a migration.** An older version refuses a newer database, and that is right. The way back is the backup that the upgrade made:

* Same schema (RC6 ↔ RC7): only the image is exchanged. Nothing is lost.
* Changed schema (RC5 → RC7, RC7 → RC8, RC8 → RC9 and newer): the image is exchanged **and** the backup from before the upgrade is restored. What was done since the upgrade is moved into `pre-restore-<time>/` and is not visible in the old version. Everybody signs in again. RC5 does not know that its data was restored: agent runs that were under way when the backup was made go on by themselves, and may
  repeat a request or a command in the sandbox that RC7 has already made. Cancel or pause them before the upgrade if that matters.

Before the application is stopped, `rollback` looks for a backup from before an upgrade that has the schema which the older version needs, and reads it completely. If there is none that is undamaged, it changes nothing and the present version goes on running. If the
restore itself fails, the present version is started again.

**`undo-restore` is not the way from an older version to a newer one.** After a rollback with a changed schema the moved-aside data belongs to the newer version, and the older one cannot use it. Since RC10D.2B that is refused. RC9 and earlier exchange it all the same and do not start
afterwards; repeat `undo-restore` there, or `./airagctl upgrade`. To go forward again: `./airagctl upgrade`; what was done between the upgrade and the rollback is in `pre-restore-<time>/`, and the newer version brings it back with `./airagctl undo-restore`.

**What an older version does not know:** the permissions, limits and costs that RC10D.2B carries over when it restores are in the restored data, so an older version sees them too (costs and offline mode: RC9 and newer). The waiting for a reconciliation is known only to RC10D.2B
and newer: as long as `./airagctl reconcile` shows something, `rollback` is refused, unless offline mode was chosen (Costs → Connections).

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
| RC10D.2A, RC10D.1, RC9 (schema 18) | no migration. Data that RC10D.2A wrote is used as it is, in both directions; archives are read in both directions |
| RC8 (schema 9) | tested with a backup that RC8 made and, on GitHub, with its image in containers on x86-64 and ARM64, over three machines |
| RC7 (schema 7) | tested on GitHub with its image in containers |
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
| the backup before the upgrade … is incomplete; a backup of this data would be incomplete | See above. The message names the files |
| there is no usable backup from before an upgrade with database schema N | `rollback` found none that is undamaged and has this schema. `./airagctl backups` and `verify` show what there is; a backup of your own from that time works with `./airagctl restore` under the version that made it |
| migration N is not the one that this version contains | The database was made by a build with other migrations, for example from another branch. Do not continue; restore a backup |
| the upgrade was undone; the previous version runs again | The new version did not become healthy within 3 minutes. The log is above the message |
