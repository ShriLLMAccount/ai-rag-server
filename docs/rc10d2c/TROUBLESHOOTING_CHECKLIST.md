# Checklist: something was not stored

Go from top to bottom. Each line ends with what to do.

- [ ] **Read the message to its end.** It says whether something was changed. "Nothing was changed": solve the cause, then repeat it. Anything else: look at what is there first.
- [ ] **`curl -s http://127.0.0.1:8080/livez` gives no answer?** The process does not run: `./airagctl status`, `./airagctl logs`.
- [ ] **`/healthz` is 503?** The database cannot be read, or the server waits for room before its start. `./airagctl logs` names the reason.
- [ ] **`/readyz` is 503?** `storage` names the kind: [FULL_DISK_RUNBOOK.md](FULL_DISK_RUNBOOK.md#when-making-room-did-not-help). Make room or repair; then wait half a minute.
- [ ] **"The database is busy"?** Another program holds the write lock for more than ten seconds: a copy tool, a database browser. End it. `/healthz` stays 200 meanwhile.
- [ ] **A message about a missing entry in the audit log?** The action is done. Do not repeat it. The entry is written when there is room; Admin → Status counts what waits.
- [ ] **An answer is shown and "not stored yet"?** Make room and do not end the server before. Copy the text if it matters.
- [ ] **An answer says that no model was asked?** Nothing was sent and nothing was charged. Ask again when there is room.
- [ ] **An answer is `interrupted`?** It may have been charged if the provider is outside. Admin → Costs shows it; asking again is a new request.
- [ ] **A patch is `applying`, and the message names files?** [PATCH_RECOVERY.md](PATCH_RECOVERY.md).
- [ ] **Two projects with the same name?** An earlier version could do that when the disk was full: it reported a failure after the project was made. Look into both, delete the empty one.
- [ ] **The index is `interrupted`?** Update it again. Nothing is done twice.
- [ ] **A review has `failed` because of the storage?** Resume it. Answers that arrived are kept; only missing ones are asked for.
- [ ] **Everything is in order?** `./airagctl preflight`, then `./airagctl backup`.

**To report a problem:** `./airagctl diagnostics report.json`, and the lines with `storage:` from `./airagctl logs`. Each says the kind, the request and the outcome, without any content.
