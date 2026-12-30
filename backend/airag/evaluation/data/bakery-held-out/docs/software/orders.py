"""Orders of the shops."""

LAST_ORDER_HOUR = 18
FREE_DELIVERY_FROM = 80
DELIVERY_FEE = 6


def delivery_fee(total):
    return 0 if total > FREE_DELIVERY_FROM else DELIVERY_FEE
