# Stability test report

Hours of mixed work with failures on purpose: does memory grow, does something get lost, does something run twice, does it get slower? `scripts/stability.py` answers that with the real application in containers.

@@RESULT@@

## What happened in these hours

Five simulated people work at the same time under three accounts, with synthetic data and models that are scripts:

| Who | Work, again and again |
|---|---|
| two who chat | new conversations with one to four questions: read to the end, left in the middle, cancelled, with a provider that breaks. An earlier conversation is compared with what was confirmed |
| one with documents | a project with 40 documents and an upload; index; search for words that exist only once, in this and older projects; files and uploads are compared with their checksums |
| one who codes | a repository with six commits, patches, commands in the Docker sandbox, a complete run of the coding agent. Each command adds a line to a file, so a command that ran twice would be seen |
| one with many open tabs | lists, administration page, state of the login |

The operator makes and checks a backup every 12 minutes and looks at the integrity of the database. The model server disappears for 45 seconds every 17 minutes. The application is restarted in an orderly way and **killed with SIGKILL**, by turns.
Every 25 minutes everybody rests for three minutes while 20 browsers at a time ask for pages. Old projects and conversations are deleted, so that the amount of data stays bounded and memory that keeps growing would be a leak.

Every 30 seconds memory, open files, threads, processor time, the size of the database, temporary files and sandbox containers are written down, read from outside the container.

| | |
|---|---|
| Machine | cloud development container, x86-64, 4 processors, 16 GB. Not the laptop, not ARM64 |
| Installation | made with `airagctl`: profile `standard` with sandbox, limited to 2 processors and 2 GB |
| Version | commit `c748d21`; application code as in `01e6b0d` |

@@NUMBERS@@
