"""Message templates."""

INVOICE_SUBJECT = "Your FleetDesk invoice is ready"
WELCOME_SUBJECT = "Welcome aboard"


def render_invoice_email(customer_name: str, total: float) -> str:
    return f"Hello {customer_name}, your invoice total is {total:.2f}."
