# Known limitations of RC7

Limits of deployment, backup and operation. Limits of search, models and the coding agent did not change: [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md).

## Not tested

1. **No physical machine.** Everything ran in containers of a cloud development machine and on GitHub's runners. A laptop differs: heat, sleep, lid, battery, a slower disk, power cuts.
2. **No power cut.** Files and database are flushed before something is confirmed, and kills at any moment were tested. A real loss of power, and a disk that reports a flush too early, were not. A part of the search index may be
   missing after one; it is made again when the index is updated.
3. **Not run for weeks.** The longest continuous run is in [STABILITY_TEST_REPORT.md](STABILITY_TEST_REPORT.md).
4. No large real installation: the largest test had 10,000 small synthetic documents, not years of use.
5. Rootless Docker (the owner of the data directory is another number there), Podman and Docker Desktop.
6. No outside provider was contacted; "provider is down" was simulated.

## Backup and move

7. There is no copy to another machine and no reminder other than the one on the page. A backup on the same disk is not a backup against losing that disk.
8. Archives are not encrypted and not signed. Whoever can write an archive decides who is an administrator after its restore: restore only your own.
9. A backup is always complete; there are no increments. Its size and time grow with the data.
10. A restore needs free space for a second copy of the data, because the present data is kept. `cleanup --previous-data` removes it when you no longer need it.
11. `.env` and the configuration files are not in a backup, on purpose. If you do not keep them yourself, keys and settings have to be entered again.
12. **A restore brings the past back**, with what was deleted since, and on another machine with the passwords of that time, which since RC10D.3A let nobody in before you have confirmed them. Since RC10D.2B rules that protect privacy and money, locked accounts and what was used do not go back; on another machine, where nothing can be compared, nothing leaves the own network until you have confirmed it. Provider addresses are in the backup too: an address in a private network can belong to another machine after a move; the application cannot know that. Look at them before you use them.
13. Files that are changed by other programs during a backup can be from two moments. The archive names them.

## Upgrade

14. One previous image is kept, so `rollback` reaches back one upgrade. After a rollback to RC6 some commands of `airagctl` do not work, because RC6 does not have them; the message says so.
15. If the schema has changed, a rollback restores the backup from before the upgrade. Later work is moved aside, not merged, and everybody signs in again.
16. During an upgrade the application is not available: a few seconds, and longer with much data, because a backup is made in that time.

## Operation

17. One server process for each data directory. Two servers cannot share one, and there is no fail-over.
18. Docker does not restart an "unhealthy" container. Monitoring has to ask `./airagctl health`.
19. An answer that could not be stored because the disk was full is kept in memory. An orderly stop tries once more to store it; it is lost if there is still no room, or if the process is killed.
20. After a restart a review sends the question of its interrupted step again, also to a paid provider. It counts against the number of requests that was allowed for the review. The coding agent asks first.
21. Load and memory of the "whole machine" on the page come from `/proc` in the container. They are right on Linux; inside a virtual machine they describe that virtual machine.
22. The sandbox broker needs the Docker socket and is as powerful as root. This is a property of the design; without the sandbox nothing has the socket. The broker also gets all variables of `.env`, provider keys included; it does not
    use them, and does not pass them to commands.
23. The file system has to support locks: a data directory on NFS, SMB or a FAT disk is refused by `preflight`.
24. The audit log is never shortened. An entry takes about 200 bytes: 100 MB are half a million actions, which one person hardly reaches in years.
25. Memory of the server reaches 150 MB in long use, and more with many documents. That holds in the image and with the systemd unit, which give two settings to the C library (`MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=131072`). If you start
    `airag serve` yourself, set both too: without the first one, 118 MB became 167 MB in 80 minutes of work. A restart gives the memory back.
