"""Predicts when a vehicle will reach its next stop."""


def estimate_arrival(distance_km, average_speed_kmh, congestion_factor=1.0):
    """Work out how many minutes remain until the van reaches the customer.

    The congestion factor stretches the driving time on busy roads.
    """
    if average_speed_kmh <= 0:
        raise ValueError("speed must be positive")
    hours = (distance_km / average_speed_kmh) * congestion_factor
    return round(hours * 60)
