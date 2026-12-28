# Security and privacy review of RC7

What RC7 adds or changes, who looked at it, and what is left. The model of the whole application: [../SECURITY_MODEL.md](../SECURITY_MODEL.md). This is **not an audit by an independent person**: the reviewers were AI agents with a fresh
context, and the corrections were made by the author of the code.

## The defaults that had to stay

| Requirement | State | How it is held |
|---|---|---|
| Loopback only | Both ports are published on 127.0.0.1 | `test_compose_keeps_the_security_defaults` |
| No default account | `create-admin` asks for a password; nothing works before | drill |
| No privileged container, no Docker socket in the application | read-only root file system, all capabilities dropped, `no-new-privileges`, never root | the same test |
| Sandbox off unless wanted | `init` leaves it out; its token is made at random and not shown | `test_rc7_airagctl.py` |
| No code runs by itself | after a restore, an upgrade or a restart every command that had not ended is asked for again | migration drill, `test_rc7_after_restore.py` |
| No other provider steps in | not touched | RC6's tests |
| No telemetry, no paid service | nothing new contacts the network. New Python packages: none | `requirements.lock` |
| `airagctl` changes nothing else | no `sudo`, no package, no firewall rule; it prints the command | `test_rc7_airagctl.py` with a `sudo` that writes down every call |

## New surfaces

**Backups.** An archive holds everything but credentials of this installation. Sessions, worker tokens and enrolments are removed from the copy of the database before it is written; a search through the uncompressed bytes of an
archive found no session, token, deleted row, provider key, log or temporary file. Archives have mode 0600. They are not encrypted: [BACKUP_AND_RECOVERY.md](BACKUP_AND_RECOVERY.md) shows `age` and GnuPG.

**Archives as input.** Only files that the manifest lists, with their size and SHA-256; no paths outside, devices, hard links, sparse members or second manifests; links only if they end in their own workspace, also by way of another
link; headers up to 1 MB. Tried: 400 random bit changes, 6 cut-off archives, 10 kinds of crafted archives. What stays: **whoever can write an archive decides who is an administrator after its restore**. Checksums are not signatures.

**A restore is a step back in time**, for accounts, passwords and approvals too. It names what comes back and signs everybody out.

**Administration page.** Without a session 401, without the right to administrate 403, without the CSRF token or from another origin 403; names of backups are compared with the list, never used as a path; one operation at a time. The
page is made of text nodes only. It shows no credentials, no texts and no names of files of others; errors are shown shortened and without secrets.

**Report for problems.** `airagctl diagnostics` uses the fixed part of each log message, never what was filled in, and the kind of an exception, never its text. Accounts, projects, providers, files and addresses do not appear; of the
variables in `.env` only names from the example do. It is still a file to read before it is sent.

**Host script.** Values of `.env` are read, not executed. Passwords and tokens go through standard input or the environment, not through arguments, so they are not in the list of processes. Lines of `.env` are not repeated in messages.

**Supply chain.** The image installs only locked versions with hashes, base images are pinned by digest, and CI checks the lock files for known vulnerabilities. CI still uses no action of third parties and no secret; the read-only
token is not in the environment of any build.

## Findings of the review, and what became of them

| | Severity | State |
|---|---|---|
| `restore FILE` could use another archive with the same name | high | corrected, test |
| Name of a file inside a shell command in `import-backup` | low: the owner types it | corrected: a name is only an argument, and only plain names are accepted |
| Report for problems with names of files, providers and variables | medium | corrected, test |
| Copies of backups and own configuration files could be committed to Git by mistake | medium | corrected: `.gitignore` |
| A restore reactivates accounts and approvals without saying so | medium | corrected: says it; documented |
| CI checked the development packages, not the locked ones; token in the environment of `docker build` | medium | corrected |
| `preflight` printed the line of `.env` that Compose did not understand | medium | corrected, test |
| Memory filled by a header of 300 MB in an archive of 300 KB | medium | corrected, test. Also in RC6 |
| Two links that together lead out of a workspace | low: the application refuses links anyway | corrected, test |
| Files as they were before a patch stayed on the disk, and in every backup, after their project had been deleted. Found by the first long run | medium: deleted content was not deleted | corrected, test: they go with the project; what earlier versions left is removed at the start. Also in RC6. **Old backups still contain it** |
| Sixty sign-ins at the same moment took 1.3 GB, without an account: each check of a password takes 32 MB on purpose, and as many ran as the server has threads. In the smallest profile the kernel killed RC6, and RC7 before the correction in one of two tries. Found by a measurement | medium: whoever reaches the sign-in page could stop the server | corrected, test: two checks at a time. Also in RC6 |
| Of sixty wrong passwords at the same moment 44 were checked, although five are allowed in five minutes. Failures were counted after the check | medium | corrected, test: the limit is asked again when it is the turn of a request; at most six. The same for a change of password. Also in RC6 |
| The broker of the sandbox receives all variables of `.env` | low: it holds the Docker socket, which is more | open, documented |

## Left as it is

* Whoever is in the group `docker`, or can read the data directory, has everything.
* No encryption of the data on the disk. Use an encrypted disk for a laptop.
* The limits for failed sign-ins have the values of RC6: five in five minutes for each address and account.
* Not looked at again: parts that RC7 did not touch; see the reviews of RC2 to RC6.
