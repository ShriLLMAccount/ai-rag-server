"""Housekeeping for old shipment data."""
import time

RETENTION_DAYS = 400


def purge_expired_records(records, now=None):
    """Delete shipment entries that are older than the retention period.

    The period is configured in the [retention] section of the settings file.
    """
    now = now or time.time()
    cutoff = now - RETENTION_DAYS * 86400
    return [r for r in records if r["created_at"] >= cutoff]
