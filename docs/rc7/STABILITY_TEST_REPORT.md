# Stability test report

Hours of mixed work with failures on purpose: does memory grow, does something get lost, does something run twice, does it get slower? `scripts/stability.py` answers that with the real application in containers.

**Result:** three runs of five hours each, 15 hours in all. In none of them was anything lost, done twice or left hanging, and the database was sound at every check. The first two showed defects that no shorter test had shown: memory that kept growing, and
backups that grew with deleted projects. They were corrected. **The third run had no unexpected event at all**, and its memory rose by 4 MB per hour instead of 35. After it only the sign-in was changed
(two passwords are checked at a time), which these runs hardly use. These are three separate runs with three versions, not one of 15 hours;
each of them is one piece without a gap.

## What happened in these hours

Five simulated people work at the same time under three accounts, with synthetic data and models that are scripts:

| Who | Work, again and again |
|---|---|
| two who chat | new conversations with one to four questions: read to the end, left in the middle, cancelled, with a provider that breaks. An earlier conversation is compared with what was confirmed |
| one with documents | a project with 40 documents and an upload; index; search for words that exist only once, in this and older projects; files and uploads are compared with their checksums |
| one who codes | a repository with six commits, patches, commands in the Docker sandbox, a complete run of the coding agent. Each command adds a line to a file, so a command that ran twice would be seen |
| one with many open tabs | lists, administration page, state of the login |

The operator makes and checks a backup every 12 minutes and looks at the integrity of the database. The model server disappears for 45 seconds every 17 minutes. The application is restarted in an orderly way and **killed with SIGKILL**, by turns: after 15, 30, 45 and 60 minutes, then every 80 minutes in
the first run and after 200 minutes in the others.
Every 25 minutes everybody rests for three minutes while 20 browsers at a time ask for pages. Old projects and conversations are deleted, so that the amount of data stays bounded and memory that keeps growing would be a leak.

Every 30 seconds memory, open files, threads, processor time, the size of the database, temporary files and sandbox containers are written down, read from outside the container.

| | |
|---|---|
| Machine | cloud development container, x86-64, 4 processors, 16 GB. Not the laptop, not ARM64 |
| Installation | made with `airagctl`: profile `standard` with sandbox, limited to 2 processors and 2 GB |
| Versions | first run: application code of `01e6b0d`; second: of `0da021f`, with the corrections that the first one led to; third: of `bded2bb`, with those of the second. The final application differs from it only in the sign-in (`ac433a6`) |

## First run: 5.0 hours, three defects

Nothing was lost, nothing ran twice, no answer hung, the database was sound at every check, and the log held no error. 24 backups were made and checked; the application answered 5 to 6 seconds after the beginning of an orderly restart, and 2.3 seconds after a kill.
The work got no slower: a search took 5.9 ms after an hour and 5.5 ms at the end. **But two curves went up that should not:**

| | First | Last | Cause | Corrected |
|---|---|---|---|---|
| Memory of the server, 10 and 80 minutes after a restart | 118 MB | 165 to 167 MB, in each of the three long stretches | The C library keeps separate memory pools for the threads, up to eight for each processor core. What was given back stayed in them, with gaps | `MALLOC_ARENA_MAX=2` in the image and the systemd unit |
| Time of a backup | 2.5 s | 19 s | The files as they were before each patch stayed when their project was deleted: 17,524 directories, 201 MB, also in every backup | They go with the project; what is left from earlier versions is removed at the start |

While looking for the first cause a third one was found: a small object stayed in memory for every project that had ever been indexed, about 200 bytes each.

**How the cause was found.** Each kind of work was repeated alone, then all of it together, against a server outside of containers that reported its own memory. Python's objects grew by 1 MB, SQLite stayed at 10 MB; the rest was free memory
that the C library did not return. The same work with and without the correction (24 rounds, about as many files as in 75 minutes of the long run):

| Round | 1 | 4 | 8 | 12 | 16 | 20 | 24 |
|---|---|---|---|---|---|---|---|
| before, MB | 112 | 132 | 142 | 144 | 147 | 149 | 151 |
| `MALLOC_ARENA_MAX=2`, MB | 102 | 110 | 114 | 117 | 118 | 120 | 122 |

The 20 MB that are still added are mostly caches with a fixed number of entries: after they had been emptied, there were fewer objects than after the first round.

**RC6** has the first two defects as well, and one that weighs more: it never closed the database connections of threads that had ended. In a comparison of 32 rounds it grew evenly from 112 to 200 MB, where RC7 stayed under 135.

Raw data: [results/stability-1.json](results/stability-1.json), [results/memory-growth.json](results/memory-growth.json).

## Second run, with the corrections: 5.0 hours

Again nothing was lost, nothing ran twice, no answer hung, the database was sound at every check, and the log held no error. Both runs did the same work: 144,000 files written, 27,000 answers, 15,500 commands, 2,260 runs of the coding agent.

| | First run | Second run |
|---|---|---|
| Restarts, of these killed | 6, 3 | 5, 2; one stretch of 200 minutes without a restart |
| Outages of the model server, pauses with 20 browsers | 17, 11 | 17, 11 |
| Memory, first and last value of a stretch | 98 to 167 MB in 80 minutes | 95 to 157 MB in 200 minutes |
| **Memory added per hour**, from the tenth minute on | 33 to 36 MB | **14 MB** |
| Open files, most; threads, most | 78; 32 | 81; 33. Neither grew |
| Data at the end; without the database | 292 MB; 242 MB | 86 MB; 35 MB |
| Time of a backup, first and longest | 2.5 s; 22 s | 1.5 s; 4.9 s |
| Processor, share of one | 13 to 19 % | 12 to 14 % |
| Answers again after an orderly restart; after a kill | 4.8 to 5.8 s; 2.2 to 2.3 s | 4.8 to 6.4 s; 2.2 s |

| Median, ms | After an hour | At the end |
|---|---|---|
| search | 5.0 | 5.6 |
| write a file | 3.9 | 4.2 |
| new conversation | 5.0 | 5.3 |
| commit with Git | 17.6 | 18.6 |
| index of 40 documents | 133 | 146 |
| delete a project | 13.3 | 14.6 |

**One unexpected event, and it was the script's.** An agent run was refused because its provider was "temporarily unavailable after repeated failures". The script had asked whether the model server is there, was told to wait by the rate limit, and began six
seconds after an outage had begun. The application was right to refuse. The script knows this case now.

**Memory still grew, more slowly, and two more causes were found.** The same work was repeated in the same image without most of the waiting, so that it could be watched to the end:

| | Cause | Corrected |
|---|---|---|
| Caches counted entries, not bytes | A cache of 4,096 texts holds little if they are sentences and a lot if they are pages. With very long texts one of them could have reached several hundred MB | Long texts get few places, very long ones almost none. The answers stay the same: 2,306 checks of answers gave the same result with old and new caches |
| Large blocks in the memory pools | After some time the C library puts large blocks into the pools too, where they leave gaps | `MALLOC_MMAP_THRESHOLD_=131072` in the image and the systemd unit: they stay outside and go back at once |

Then both settings ran side by side for 95 minutes, each with 1.6 times the work of the five hours:

| Minute | 5 | 15 | 30 | 45 | 60 | 75 | 90 | 95 |
|---|---|---|---|---|---|---|---|---|
| only `MALLOC_ARENA_MAX=2`, MB | 122 | 147 | 156 | 164 | 172 | 178 | 180 | 182 |
| with the new setting, MB | 119 | 137 | 141 | 142 | 144 | 148 | 150 | 150 |

With the new setting memory **stops at 150 MB**: from about minute 65 on the number of Python's objects no longer grew, and the two caches that hold the most were full. Processor time was 1 % higher and the times of the requests the same.
With the old setting the unused memory in the pools still grew at the end. This comparison shows where memory ends; it is no stability run, because it had no hours and no restarts.

Raw data: [results/stability-2.json](results/stability-2.json), [results/memory-settings.json](results/memory-settings.json).

## Third run: 5.0 hours, nothing unexpected

The same plan as the second run and almost exactly as much work: 144,331 files written, 26,590 answers, 15,472 commands, 2,255 runs of the coding agent; 24 backups made and checked, 5 restarts (2 of them kills), 17 outages of the model server, 11 pauses
with 20 browsers.

* **No unexpected event.** Nothing was lost, nothing ran twice, no answer hung, the log held no error. At the end the database was sound, with no broken reference and no unfinished answer.
* **Memory**, in the stretch of 200 minutes without a restart:

| Minute after the restart | 0 | 20 | 40 | 60 | 80 | 100 | 120 | 140 | 160 | 180 |
|---|---|---|---|---|---|---|---|---|---|---|
| second run, MB | 95 | 111 | 119 | 125 | 131 | 135 | 138 | 141 | 148 | 153 |
| **third run, MB** | 95 | 109 | 113 | 115 | 116 | 117 | 118 | 121 | 120 | 121 |

* It still rises a little: 3.9 MB per hour from the tenth minute on (2.9 in the last 80 minutes), against 14 in the second run and 33 to 36 in the first. The caches are still filling at this pace of work; the comparison above shows where that ends, at about 150 MB.
* **Nothing else grew**: open files at most 87, threads at most 33, no temporary file left. The data ended at 84 MB, as in the second run. A backup took 1.5 s at the beginning and 4.8 s at most.
* **It did not get slower** (table). Processor: 14 to 17 % of one.
* Answers came again 5.6 to 6.4 s after the beginning of an orderly restart, and 2.2 to 2.3 s after a kill.

| Median, ms | After an hour | At the end |
|---|---|---|
| search | 6.2 | 5.3 |
| write a file | 5.3 | 4.2 |
| new conversation | 5.9 | 5.4 |
| commit with Git | 21.2 | 18.8 |
| index of 40 documents | 162 | 153 |
| delete a project | 16.0 | 16.0 |

The first half hour was a little disturbed: small experiments with other containers ran on the same machine. The first hour is therefore no good measure of speed.

Raw data: [results/stability-3.json](results/stability-3.json).

## Short run with the final application: 46 minutes

After the third run the sign-in was changed. The same work ran once more with that code (`ac433a6`): 22,382 files written, 4,267 answers, 360 runs of the coding agent, 3 backups, an orderly restart and a kill, two outages of the model server. Nothing unexpected; the
database was sound at the end. Memory was the same as in the first 45 minutes of the third run: 107 to 109 MB at the end of each stretch. This run is much too short to show slow growth.

Raw data: [results/stability-final-short.json](results/stability-final-short.json).

## What these runs do not show

Weeks of use, a real model, large amounts of data, a laptop that gets warm or goes to sleep, a slow disk, a power cut. Everything was synthetic and on a cloud machine.
