"""Refund rules: customers may return a purchase within a fixed window."""

REFUND_WINDOW_DAYS = 30


class RefundPolicy:
    def is_eligible(self, days_since_purchase: int, opened: bool) -> bool:
        """A purchase is refundable for 30 days, unless the product was opened and used."""
        if opened:
            return False
        return days_since_purchase <= REFUND_WINDOW_DAYS
