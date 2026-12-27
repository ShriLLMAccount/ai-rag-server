# Hardware compatibility

How something was tested is part of the result:

* **native**: ran on a processor of this kind. **emulated**: ran under QEMU, which shows that it works and nothing about speed. **checked**: follows from the published packages. **not tested** means that.
* No physical machine of the owner was used. "Native" is a cloud machine or a GitHub runner.

## Architectures

| | x86-64 | ARM64 |
|---|---|---|
| Image is built from the locked packages | native (here and on GitHub) | @@ARM_BUILD@@ |
| Installation with `airagctl`, start, backup, restart, removal | native (here and on GitHub) | @@ARM_CTL@@ |
| Move over three machines with sandbox and coding agent | native (here and on GitHub) | @@ARM_DRILL@@ |
| Test suite | native: Python 3.11, 3.12, 3.13 | @@ARM_SUITE@@ |
| Browser tests | native | not tested; the browser runs on another machine anyway |
| Move between the architectures | @@ARM_MOVE@@ | |
| 32-bit ARM, RISC-V, macOS or Windows without a Linux VM | not supported | |

## Processor

| | |
|---|---|
| Needed | x86-64 with SSE4.2 and POPCNT ("x86-64-v2", Intel since about 2009, AMD since about 2011), because the published NumPy packages need it; or any 64-bit ARM (ARMv8-A) |
| AVX, AVX2 | not needed: NumPy chooses at run time. @@NOAVX@@ |
| Without SSE4.2 | NumPy refuses to start. `preflight` says so |
| GPU | not used |
| Processors | 2 or more. With one it works, but indexing and answers wait for each other. `AIRAG_CPUS` may not be larger than what the machine has; `init` takes care of it |

A laptop from 2015 with a fourth- or fifth-generation Intel Core has AVX2 and is above every one of these limits.

## Memory

| Machine | Profile | Expectation |
|---|---|---|
| 2 GB | minimal | Possible for one person. `init` gives the application what the machine has less 768 MB. No sandbox, no local model |
| 4 GB | minimal | Comfortable without sandbox |
| 6 to 8 GB | standard | With sandbox: one command may use up to a quarter of the memory, at least 2 GB |
| 16 GB | standard | The first target. A small local model fits beside it |
| less than 1.7 GB | | `preflight` refuses |

What the application really used is in [RESOURCE_BENCHMARKS.md](RESOURCE_BENCHMARKS.md): @@MEM@@. The minimal profile was tested with a container limited to 2 processors and 2 GB: @@MINIMAL@@.

Not practical: a language model for coding in the memory of a 4 GB machine, the sandbox with less than 6 GB, 10,000 documents and more on an SD card.

## Disk and file system

* ext4, XFS, Btrfs: used through Docker's bind mounts here on ext4, and tmpfs in tests. XFS and Btrfs are not tested.
* NFS, SMB, FAT, exFAT are refused by `preflight`: SQLite's locks and Linux permissions do not work reliably there.
* An SSD is advised. Room: 10 GB for images and their build, and four times the data ([how to calculate](BACKUP_AND_RECOVERY.md#how-a-backup-is-made)).
* Writes: see the measurements; the database is written only when something happens, plus one small write for each worker that reports.

## Differences between machines that do not matter

| | Tested |
|---|---|
| Other path of the data directory | yes: no path is stored in the data |
| Other user and group (`AIRAG_UID`, `AIRAG_GID`) | yes: 1000, 1234 and 20007 in the drill |
| Other limits for memory and processors | yes |
| Other host name, other ports | yes: only `.env` knows them |
| No internet after the installation | yes: the network of the test containers has no way out except to a scripted model |
