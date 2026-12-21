"""Invoice totals for FleetDesk customers."""

DEFAULT_TAX_RATE = 0.21
LOYALTY_DISCOUNT = 0.05


class InvoiceCalculator:
    """Computes what a customer owes for one billing period."""

    def __init__(self, tax_rate: float = DEFAULT_TAX_RATE) -> None:
        self.tax_rate = tax_rate

    def compute_total(self, line_items: list[float], loyal: bool = False) -> float:
        subtotal = sum(line_items)
        if loyal:
            subtotal = self.apply_discount(subtotal, LOYALTY_DISCOUNT)
        return round(subtotal * (1 + self.tax_rate), 2)

    def apply_discount(self, amount: float, rate: float) -> float:
        return amount * (1 - rate)
