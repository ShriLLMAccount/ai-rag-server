# Design note 0003: the spool

Status: **superseded** by note 0007 (spool format 2, released with 0.5.0). Kept for the reasoning.
Written: May 2024

## Problem

The bench version kept readings in memory. A brown-out during the March trial lost nine hours of temperature data. We
need something on disk that survives a power cut and does not wear out the flash.

## Decision

* One directory with *segments*. A segment is a gzip file with one JSON document per line.
* A segment is closed when it reaches 2 MiB. Larger files take too long to rewrite on the bench board.
* At most 30 segments. When the limit is reached, the oldest one is deleted.
* An Adler-32 checksum over the whole file is stored next to it as `<name>.sum`.
* `fsync` after every single record. Slow, but simple to reason about.

## Alternatives considered

**SQLite.** Robust and well known. Rejected for now: the write-ahead log doubled the number of flash erases in our
measurement, and we do not need queries.

**A ring buffer in one preallocated file.** Attractive for the flash, but a single damaged header would lose
everything, and copying data off a buoy by hand becomes difficult.

**Keeping data in the instrument.** Only the newer probes have a memory, and it holds two days.

## Open questions

* A torn write at the end of a segment makes the whole gzip member unreadable. Is one checksum per record worth the
  space?
* Should the sender be told how old the oldest reading is?
* Who empties a full quarantine directory?

## Outcome

Used at sea from 0.4.0 to 0.5.0. The first open question turned out to be the important one: three of eleven buoys had
an unreadable last segment after the winter. Note 0007 replaces the format.
