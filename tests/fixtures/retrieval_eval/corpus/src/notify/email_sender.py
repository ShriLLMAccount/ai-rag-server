"""Outgoing e-mail through an SMTP relay."""

import time

MAX_SEND_ATTEMPTS = 4


def send_with_retry(smtp, message, base_delay: float = 2.0) -> bool:
    """Try to deliver a message; wait exponentially longer after each failed attempt (backoff)."""
    for attempt in range(MAX_SEND_ATTEMPTS):
        try:
            smtp.send(message)
            return True
        except ConnectionError:
            time.sleep(base_delay * (2 ** attempt))
    return False
