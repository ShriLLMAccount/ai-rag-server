# ADR 0007: Guard the data directory with a lease file

Status: accepted
Date: 2025-02-18
Replaces: ADR 0003 (PID file)

## Context

The daemon compacts in the background, and people run `marrow compact` by hand when a card is nearly full. Both rename
and delete files in the same directory. In January the two met at Low Saddle: one renamed a strand while the other was
reading it, and the ossicle that came out was missing 2,140 frames. The strands had only been renamed, so nothing was
lost for good, but it took an afternoon on snowshoes to find out.

The PID file from ADR 0003 did not help. After a power cut the file was still there and the number in it belonged to an
unrelated process, so the check was usually switched off by whoever had to get the station going again.

What we need:

- at most one process that renames or deletes files per data directory,
- recovery without a person after a crash or power cut,
- something that can be understood from a shell, in gloves.

## Options

**`flock` on the directory.** The obvious choice, and gone the moment a process dies. But two of our stations keep their
data on a network mount that is served by the logger box, and there `flock` reported success to both machines at the
same time. We could not find out in which kernel versions this is fixed.

**A small SQLite file with a lock table.** Works, but it has the same trouble underneath, because SQLite relies on
file locks itself. It would also be the only database in the project.

**A lease file.** A JSON file with the name of the owner and the time of the last renewal, replaced in one step by a
rename. If the time is too old, the lease is up for grabs.

## Decision

We use a lease file called `marrow.splint` in the data directory. The holder renews it three times per lease period.
The period is 45 seconds, which is longer than the longest pause we have seen on a station that was swapping.

Another process waits for the lease period plus a few seconds of slack before it takes over, because the clocks of the
two machines may disagree.

## Consequences

- After a crash, up to a minute passes before anybody compacts again. That is fine; compaction is never urgent.
- A holder that is suspended for a long time may wake up and believe that it still has the lease. It notices at the
  next renewal and stops. Between waking up and noticing it could still rename a file. We accept that, because source
  strands are only renamed at first and the merge can be repeated.
- Appending frames does not need the lease. Only one daemon runs per station and it is the only writer.
- `cat marrow.splint` answers the question "who is it?".

## Notes

We looked at the idea of letting the hub hand out leases. It would make a station depend on the radio link for local
housekeeping, which defeats the purpose of a station.
