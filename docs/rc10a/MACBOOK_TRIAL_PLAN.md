# Trial on the MacBook: plan

For the owner's laptop: 15 inch, middle of 2015, Core i7 with 4 cores and 8 threads, about 16 GB of memory, about 500 GB SSD, Debian without a desktop, Turbo Boost off, administered over SSH.
Measured by the owner before: three hours of processor load alone, 72.8 °C on average, 76 °C at most, battery 29.2 °C, graphics 64.5 °C. **AIRAG has never run on this machine.** Nothing in this plan was tried on it.

## What is known already, and what only the laptop can show

| Shown in this review, in containers on an x86-64 cloud machine | Open until the trial |
|---|---|
| Installation by the guide, start, sign-in, backup, restore, move to another user and path | The stock image build, Debian 13 with its Docker packages |
| Behaviour after an abrupt end of the program, full disk, unreachable model | Power cut, a disk that is worn out, sleep and lid |
| Memory and time on 4 cloud processors ([PERFORMANCE_REPORT.md](PERFORMANCE_REPORT.md)) | Every speed on this processor; temperature with a language model; noise |
| Answers of small models on invented documents ([RAG_QUALITY_REPORT.md](RAG_QUALITY_REPORT.md)) | Usefulness for real questions of the owner |

## Rules

* Invented or public documents only, until every P1 finding is corrected and the correction was checked.
* The sandbox stays off (`init` without `--sandbox`), except for the one controlled test in step 9.
* The ports stay on 127.0.0.1; access through an SSH tunnel or a private network. No tunnel to the internet, no port forwarding.
* No cloud provider in the first 30 days: connection mode "this computer" (Admin → Connections). It also protects from CLAUDE-006.
* No providers file; providers are entered in the interface.
* Debian is not installed again, no hardware is changed, no kernel, swap, fan or firewall settings are changed for the trial.
* No pulled plugs and no forced power-off. Abrupt ends are tested by ending the container only.
* If a check needs a rule to be broken, the check is left out and written down.

## 0. Before anything is installed (30 minutes)

Write the results into a file outside the AIRAG folders.

| Check | Command | Go on if |
|---|---|---|
| Own data is safe | copy what cannot be made again to another device | done |
| An AIRAG that is there already | `docker ps -a; docker volume ls; ls -d /srv/airag*; systemctl list-units 'airag*'` | nothing, or see "An existing installation" |
| System | `cat /etc/os-release; uname -m; timedatectl` | Debian, x86_64, clock synchronised |
| Processor instructions | `grep -o -m1 avx2 /proc/cpuinfo` | prints `avx2` |
| Memory | `free -m; swapon --show` | 12 GB or more available |
| Disk | `df -h /srv; sudo smartctl -H /dev/sda` (if smartmontools is there) | 60 GB free, health passed |
| Encryption | `lsblk -f` | write down; needed before private data (`crypto_LUKS`) |
| Lid and sleep | `grep HandleLid /etc/systemd/logind.conf` | `ignore`, see the deployment guide |
| Ports | `ss -ltnp \| grep -E ':(8080\|8081\|8090\|9931)\b'` | free, otherwise choose others |
| Docker | `docker version; docker compose version; docker buildx version` | 24, 2.24 or newer |
| Temperature without load | `cat /sys/class/thermal/thermal_zone*/temp` | below 60 °C |

### An existing installation

Do not touch it. Make a backup with its own program, export it to another device, and write down its commit. Install the trial beside it: another folder, and in `.env` another `COMPOSE_PROJECT_NAME`, `AIRAG_IMAGE`,
`AIRAG_HOST_DATA_DIR` and other ports. `airagctl` refuses if they collide. Remove the old one only after the 30 days.

## 1. Installation (1 to 2 hours)

```bash
git clone https://github.com/ShriLLMAccount/ai-rag-server.git airag-trial && cd airag-trial
```
```bash
git checkout <commit that the owner has released for the trial>
```
```bash
./airagctl preflight && ./airagctl init --profile standard --data-dir /srv/airag-trial
```

Run the `sudo install` line if `init` prints one, then `./airagctl build`, `./airagctl create-admin NAME`, `./airagctl start`. Note the time of each step. Keep a private copy of `.env` on another device.

Sign in through `ssh -L 8080:127.0.0.1:8080 user@laptop`. Then Admin → Connections → "this computer".

**Accept if:** no step beyond the guide was needed; `./airagctl health` ends with 0; from another computer in the network `curl http://<laptop>:8080` is refused.

## 2. Invented demonstration project (1 hour)

1. Project "Trial", class *private*, so that the rules for classes are used although the content is invented.
2. Load `review/rc10a/rag/corpus/dev/docs` (20 invented documents with known answers in `questions.jsonl`). Update the index.
3. Ask ten of the questions with the simulated provider: only the search counts. The right document should be among the sources in 9 of 10.
4. Write down which file names, tables and languages the own collection will have, and add five invented files in the same formats. **Leave out** tables as Excel, `;` CSV and TSV for questions about values (CLAUDE-053), and files with passwords (CLAUDE-015).

## 3. Choosing a model (half a day)

The model server runs on the laptop beside AIRAG and listens at the address of Docker's bridge, as [PROVIDER_SETUP_GUIDE.md](../rc8/PROVIDER_SETUP_GUIDE.md) describes.

| | Rule |
|---|---|
| Memory | model file + context + 6 GB for AIRAG + 2 GB for the system stay below 14 GB. That means files up to about 5 GB |
| First candidates | one with 1 to 2 billion parameters, one with 3 to 4 billion, both in 4-bit form with a licence that allows the use |
| Context | 8,192 tokens, one request at a time |
| Embedding model | a small one (about 100 to 700 MB). Keyword search alone is a fair beginning: see the comparison in RAG_QUALITY_REPORT |
| Threads | 4, not 8; compare once with 6 |

Ask the same 20 questions of the development set (15 with an answer, 5 without) with each model in *Assisted*, write down right, wrong, refused, the label under the answer, and seconds. Choose the smallest model that is not clearly worse.
In a sample of 29 questions here a 1.7B model was right 9 times, a 3B model 15 times and a 7B model 21 times; begin with a model of the 7B class and go down only if it is too slow.
**Not in *Strict*:** in this review a 3B model answered 69 % of 117 questions rightly in assisted mode and only 36 % in strict mode, because the check withheld half of its right answers (CLAUDE-112). Strict stated something wrong less often (3 against 15 %). Use it for single questions where a refusal is better than a wrong answer.
**Accept if:** at least 9 of the 15 are right; no more than 2 of 20 answers are wrong and marked "Checked"; half of the answers come within 2 minutes. If only the time fails, use a smaller model, and write it down. With 20 questions chance plays a large part: this step sorts out unusable models, it does not measure a good one.

## 4. Backup, copy on another device, recovery (2 hours, once now, then monthly)

1. `./airagctl backup`, `./airagctl backups`, `./airagctl verify NAME`; note the `counts`.
2. `./airagctl export-backup NAME /mnt/usb/` (a directory, so that the name stays: CLAUDE-078). Compare the SHA-256 on the **other** device.
3. Install the timer `deploy/systemd/airag-backup.*`. Decide how the copy gets to the other device each week, and do it by hand the first time.
4. Recovery drill: a second installation in another folder with other ports (as above), on the laptop or better on another computer; `./airagctl restore /path/airag-backup-….tar.gz`; sign in; compare `counts`; open a conversation, download a file, search one word; remove the second installation.

**Accept if:** the drill took less than one hour with nothing but the notes, and the counts are equal.

## 5. Restart (1 hour)

| Test | Expected |
|---|---|
| `./airagctl restart` during an answer | the answer is kept and marked as ended early (at present "cancelled": CLAUDE-070) |
| `docker kill` of the application container during an answer and during an index run, then `./airagctl start` | healthy within 60 s; `./airagctl status` reports the database as ok; the answer is "interrupted"; the index run can be repeated |
| `sudo reboot`, in an orderly way | everything is there again without a command, also the model server |

## 6. Watching the machine

Every five minutes, in a file; for example with a systemd timer or `cron`:

```bash
echo "$(date -Is) $(cat /sys/class/thermal/thermal_zone*/temp | sort -n | tail -1) $(free -m | awk '/Mem:/{print $7}') $(df --output=avail -m /srv | tail -1) $(docker stats --no-stream --format '{{.Name}}={{.MemUsage}}' | tr '\n' ' ')" >> ~/airag-trial.log
```

| Value | Normal | Look closer | Stop |
|---|---|---|---|
| Temperature of the processor | up to 80 °C under load | above 85 °C for 10 minutes | above 95 °C, or the clock drops all the time |
| Memory available | above 3 GB | below 2 GB | below 1 GB, or swap grows for an hour |
| Memory of AIRAG | below 1 GB | above 2 GB, or 20 % more each day at the same use | at the limit (the container is ended) |
| Free disk | above 40 GB | below 25 GB | below 10 GB |
| `/healthz` | below 1 s | above 5 s twice a day | no answer for 5 minutes |

The three-hour load test before gives a comparison only for the processor: a language model uses memory much more, so the first hour with a model has to be watched by hand.

## 7. Outages (1 hour)

* Model server stopped: the page names the reason, search works, nothing is lost; after its start the next question works without a restart of AIRAG.
* Network of the laptop off for 10 minutes, in a way that ends by itself: `sudo systemd-run --on-active=600 ip link set <interface> up`, then `sudo ip link set <interface> down`. AIRAG goes on; the SSH connection has to be opened again.

## 8. Daily use

Each day about 30 to 60 minutes of the work that AIRAG is meant for: five questions on documents, one longer conversation, one change of a document with an update of the index afterwards (CLAUDE-052), one note in the diary:

`date | question | mode | right / wrong / refused / partly | wrong but "Checked"? | seconds | remark`

Twice a week a coding task in the invented Git project; every change is read before it is approved. Once a week: `./airagctl status`, the log of step 6, the size of the data folder, a copy of the backup to the other device.

## 9. One controlled test of the sandbox (optional, after day 7)

Only if commands or tests of the coding agent are wanted. Read SECURITY_MODEL.md first: the broker has the Docker socket. Set up with `--sandbox` in the second installation, invented project, own tests; check that a command has no network. Then decide whether it stays on.

## 10. Measurable acceptance

| Stage | Accept if | Otherwise |
|---|---|---|
| Installation | steps 0 to 2 as described; idle memory below 300 MB, idle processor below 2 % | stop, write a report |
| 24 hours | no restart that nobody asked for; memory of AIRAG at the end not more than 100 MB above the value after the first hour; one automatic backup, verified | find the reason first |
| 7 days | 7 of 7 daily backups; one drill passed; 0 lost messages or documents; at least 35 questions in the diary; at most 1 in 10 answers wrong and marked "Checked" or "Confirmed"; no stop value of step 6 | correct, then 7 new days |
| 30 days | 29 of 30 backups; two drills; memory after 30 days within 20 % of day 2 at the same use; data folder grows by less than 1 GB a week without imports; integrity check good each week; at least 100 questions with at least 70 % useful | decide: go on, reduce, or stop |
| Longer | one upgrade and one rollback with a copy of the data; a monthly drill; the owner still uses it by choice | – |

After 30 days, private documents only if: all P1 findings and the P2 findings named in [REMEDIATION_PRIORITIES.md](REMEDIATION_PRIORITIES.md) as "before private data" are corrected, disk and exported backups are encrypted, and a drill with the corrected version has passed.

## 11. Stop at once if

* a confirmed message, document or approval is missing, or the integrity check reports anything;
* data went to an address that nobody approved, or a port is reachable from the network;
* a stop value of step 6 is reached, the battery swells, or the case becomes too hot to touch;
* two backups in a row fail.

Then: `./airagctl diagnostics report.json`, `./airagctl stop`, keep the data folder as it is, note time and last action.

## 12. Way back

`./airagctl stop`, export the last good backup, `./airagctl uninstall` (containers and images go, data and `.env` stay). Delete `/srv/airag-trial` only after the owner has looked at the exported copy. Nothing else on the laptop was changed except the backup timer and,
if it was set for the trial, the lid setting. To return from a newer version to the one before: `./airagctl rollback`; do **not** use `undo-restore` afterwards (CLAUDE-077).
