"""Access credentials for partner integrations."""
import secrets
import time

TOKEN_TTL_HOURS = 24


def rotate_api_token(partner_id, store):
    """Replace a partner's access credential with a fresh one and retire the old one.

    New credentials stay valid for TOKEN_TTL_HOURS.
    """
    token = secrets.token_urlsafe(32)
    store[partner_id] = {"token": token, "expires_at": time.time() + TOKEN_TTL_HOURS * 3600}
    return token
