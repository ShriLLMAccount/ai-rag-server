# Portability

Findings: CLAUDE-077 to CLAUDE-081. The moves between machines and versions are in [DATABASE_AND_RECOVERY.md](DATABASE_AND_RECOVERY.md).

* requirements.lock: with `--require-hashes --only-binary` 20 of 20 packages for Python 3.12, 3.13, 3.14 on x86-64 and aarch64. For 3.11 the resolution chooses NumPy 2.4.6 for both; nothing was downloaded there. Only 3.12 was run.
* The digest of the base image is an index with linux/amd64 and linux/arm64/v8.
* NumPy 2.5.5 has the baseline x86-64-v2; a fourth-generation Core i7 is above it. Not run on such a processor.
* Vectors are stored as float32 in the byte order of the machine: the same on x86-64 and ARM64, wrong only on big-endian machines, which are not supported.
* Times are stored as UTC seconds. Limits are read from cgroup v2 and v1 (read, v1 not run).
* airagctl needs bash (stated); it does not run in dash or BusyBox sh.
* Ports are published on 127.0.0.1 only, so not on ::1.

