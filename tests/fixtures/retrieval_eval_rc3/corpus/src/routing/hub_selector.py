"""Chooses where a parcel changes vehicles."""


def choose_transfer_hub(candidates, unloading_bays_free):
    """Return the nearest warehouse that still has a free unloading bay.

    Warehouses without a free bay are skipped even when they are closer.
    """
    usable = [c for c in candidates if unloading_bays_free.get(c["id"], 0) > 0]
    if not usable:
        raise LookupError("no warehouse has a free bay")
    return min(usable, key=lambda c: c["distance_km"])
