"""Re-verify Yale's owner token end to end, reading the emailed code from IMAP.

Shared by the yale_home.reauth service (and, later, the coordinator's self-heal):
sign in, ask Yale to email the 6-digit code, read it from the mailbox, submit it,
and return the fresh (token, expiry). If the installID is still trusted, signin
returns the token directly and no code is needed.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from .auth import YaleAppAuth, YaleAuthError, _token_expiry
from .email_code import fetch_code

_LOGGER = logging.getLogger(__name__)


async def reverify_with_email_code(
    hass, session, *, api_key: str, install_id: str | None,
    email: str, password: str, imap_cfg: dict, timeout: float = 120.0,
) -> tuple[str, datetime]:
    """Return a fresh (token, expiry). Raises YaleAuthError on failure."""
    auth = YaleAppAuth(session, api_key=api_key, install_id=install_id)
    signin = await auth.signin(email, password)
    # Install still trusted: signin already carried the token, no code needed.
    if signin.access_token:
        return signin.access_token, _token_expiry(signin.access_token)
    if not signin.need_verify or "email" not in (signin.verify_types or []):
        raise YaleAuthError(401, "sign-in did not offer email verification")
    sent_at = time.time()
    step_token = await auth.send_email_code(signin.step_token, email)
    code = await fetch_code(hass, imap_cfg, sent_at, timeout=timeout)
    if not code:
        raise YaleAuthError(408, "no verification code found in the mailbox in time")
    return await auth.verify_email(step_token, email, code)
