"""Receives position reports from vehicle trackers."""
import time

STALE_PING_SECONDS = 90


def ingest_gps_ping(ping, store, now=None):
    """Store a tracker message unless it arrived too late to be useful.

    Messages older than STALE_PING_SECONDS are ignored because the vehicle has moved on.
    """
    now = now or time.time()
    if now - ping["sent_at"] > STALE_PING_SECONDS:
        return False
    store.append(ping)
    return True
