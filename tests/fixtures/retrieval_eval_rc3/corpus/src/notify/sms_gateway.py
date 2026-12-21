"""Customer text messages."""


def send_delivery_sms(phone_number, parcel_code, client):
    """Tell the recipient by text message that their parcel has been handed over."""
    body = f"Your parcel {parcel_code} was delivered. Thank you for choosing Tideline."
    return client.send(phone_number, body)
