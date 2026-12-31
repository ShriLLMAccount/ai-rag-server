# Owner-operated synthetic trial

**Conditional pass for an isolated experiment.** Keep original files elsewhere. Do not use private documents or rely on AIRAG as the only copy. Leave cloud credentials, research, notebooks, remote Git and sandbox absent. No physical power interruption.

## Before bootstrapping

1. Preserve the current installation and disks. Make a verified independent copy before any OS change. Inspect battery for swelling, fans, charger and vents. Use a hard ventilated surface. Preserve Turbo Boost disabled. Earlier stress numbers are comparison data only.
2. Use maintained headless Debian, a dedicated non-root account, patched SSH, Python 3.12 with venv, Git, lm-sensors, smartmontools and normal system monitoring. Check uname -m, lscpu, free -h, df -h, df -i, SSD health, sensors, battery telemetry, system time, available ports and service restart policy. Require at least 30 GiB free and room for three data copies plus models. Record idle baseline for 15 minutes. Restrict SSH to trusted access.
3. Prefer the tested development checkout for the first native CPU trial. Check out the exact frozen RC9 hash from HANDOFF. Use a new venv and locked dependencies, then install editable with --no-deps. Set an absolute empty owner-only AIRAG_DATA_DIR outside checkout, AIRAG_CONNECTIONS=this_computer, AIRAG_SANDBOX__BACKEND=disabled and umask 077 in the service environment. Confirm with airag check-config and airag connections. Use airag user create --admin OWNER interactively and airag serve on loopback. Check both listeners with ss -ltn. Use SSH local forwarding to loopback for the UI. No router forwarding. Keep first session supervised.
4. Create Winter workshop. Upload two distinct synthetic notes one at a time. Include “Violet spindle inspection is every 37 hours” and unrelated cargo hours. Compare hashes, index twice, search spindle, inspect passage and citation. Try an absent warranty question. Start simulated, then verified local 1–2B instruct Q4 with CPU-compatible runtime, two threads, one slot, 4096 context, no GPU dependency. Confirm available memory, correct loopback destination and local-only classification approval. Pin embedding revision and prefixes if used. Save a known query set.
5. Follow [the two-host drill](DATABASE_AND_RECOVERY.md) before leaving it running. Restart normally twice. Stop only the test model, check terminal error, history and keyword access. Restore model, confirm no duplicate work. Simulate internet absence without cutting off SSH. Use a local console or scheduled safe maintenance window. Never use a hard power cut.

## Gates proposed for this hardware

|Period|Proceed only if|
|---|---|
|Install|No public listener, no keys or outbound inference, two correct downloads, repeated index consistent, two clean restarts and one verified off-device recovery|
|24 hours|At least 20 chats and 20 searches, one cancellation and outage test. No lost acknowledged work, OOM or unexplained restart. At least 2 GiB available after idle.|
|7 days|Daily synthetic import, citation review and backup. Seven verified copies or retained verification records. One fresh restore and one normal reboot. No growing queues, disk forecast above 30 days.|
|30 days|Weekly restore samples match hashes and account/approval state. Compare identical workload each week. Warm search p95 below 2 s for 40 probes and idle RSS within 25% of day 2 after equal workload. Review failed requests.|
|Longer|Monthly restore on another host, patch and credential review, weekly disk and SMART check, repeat after model or runtime change. Private use still requires separate engineering clearance.|

Log CPU and battery sensors each minute under load, free memory, swap, process RSS, load and latency every five minutes, disk and DB size daily. Separate model from application. Proposed conservative pauses are CPU at or above 85 C for five minutes or 95 C once, battery at or above 40 C, sustained swapping or free disk below 15 GiB. Use stricter manufacturer limits where applicable. Stop immediately for swelling, unusual odor, fan failure, SMART deterioration, integrity errors, unexpected egress, orphan execution or missing data. If telemetry is absent avoid unattended load.

Stop application and model gracefully, isolate the host, preserve sanitized timestamps and copies, and return to the known prior installation on its own data path. Never point RC8 at schema 18. Restore a verified pre-upgrade archive into a fresh location. Recheck network policy and quota before restarting. Do not trust undo alone.
