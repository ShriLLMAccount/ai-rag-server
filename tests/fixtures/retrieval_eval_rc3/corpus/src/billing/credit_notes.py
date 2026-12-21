"""Compensation for parcels that arrive broken or never arrive."""


def issue_credit_note(order, damage_report):
    """Give money back to the customer when goods were damaged in transit.

    The refunded amount is capped at the declared value of the parcel.
    """
    amount = min(damage_report["claimed_amount"], order["declared_value"])
    return {"order_id": order["id"], "amount": amount, "reason": damage_report["summary"]}
