"""Fuel-price dependent extra charges."""

FUEL_BASELINE_INDEX = 100.0
SURCHARGE_PER_POINT = 0.004


def apply_fuel_surcharge(base_price, fuel_index):
    """Add a percentage to the price when diesel is dearer than the baseline."""
    if fuel_index <= FUEL_BASELINE_INDEX:
        return base_price
    return round(base_price * (1 + (fuel_index - FUEL_BASELINE_INDEX) * SURCHARGE_PER_POINT), 2)
