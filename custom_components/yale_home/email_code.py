"""Read Yale's one-time verification code from an IMAP mailbox (e.g. Gmail).

Lets Home Assistant finish Yale's email verification by itself: after the
integration asks Yale to email the 6-digit code, it polls the mailbox for that
fresh email and extracts the code, instead of a person reading it and typing it.

Dependency-free: stdlib imaplib/email, run in the executor (blocking IO).
Use a Gmail *app password* (Google account -> Security -> App passwords), never
the main account password, and make sure IMAP is enabled on the mailbox.
"""
from __future__ import annotations

import asyncio
import datetime as _dt
import email
import imaplib
import logging
import re
import time
from email.header import decode_header
from email.utils import parsedate_to_datetime

_LOGGER = logging.getLogger(__name__)

# Yale's code is six digits; match it as a whole token so we don't grab part of
# an order number or a year.
_CODE_RE = re.compile(r"\b(\d{6})\b")


def _decoded_subject(msg) -> str:
    try:
        parts = []
        for chunk, enc in decode_header(msg.get("Subject", "")):
            if isinstance(chunk, bytes):
                parts.append(chunk.decode(enc or "utf-8", "replace"))
            else:
                parts.append(chunk)
        return "".join(parts)
    except Exception:  # noqa: BLE001
        return msg.get("Subject", "") or ""


def _body_text(msg) -> str:
    out = []
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True)
                if payload:
                    out.append(payload.decode(part.get_content_charset() or "utf-8", "replace"))
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            out.append(payload.decode(msg.get_content_charset() or "utf-8", "replace"))
    return "\n".join(out)


def _fetch_once(host: str, port: int, user: str, password: str,
                folder: str, sender_match: str, since_epoch: float) -> str | None:
    """One IMAP pass. Returns the newest matching code, or None. Blocking."""
    mail = imaplib.IMAP4_SSL(host, port)
    try:
        mail.login(user, password)
        mail.select(folder, readonly=True)
        # IMAP SINCE is day-granular, so widen by a day and filter precisely below.
        since_day = _dt.datetime.utcfromtimestamp(max(since_epoch - 86400, 0)).strftime("%d-%b-%Y")
        typ, data = mail.search(None, f"(SINCE {since_day})")
        if typ != "OK" or not data or not data[0]:
            return None
        ids = data[0].split()[-40:]  # newest ~40 only
        for num in reversed(ids):
            typ, md = mail.fetch(num, "(RFC822)")
            if typ != "OK" or not md or not md[0]:
                continue
            msg = email.message_from_bytes(md[0][1])
            # Only codes that arrived at/after we asked for one (120s slack for
            # clock skew), so an older Yale email is never reused.
            try:
                ts = parsedate_to_datetime(msg.get("Date")).timestamp()
            except Exception:  # noqa: BLE001
                ts = None
            if ts is not None and ts < since_epoch - 120:
                continue
            sender = (msg.get("From", "") or "").lower()
            subject = _decoded_subject(msg)
            body = _body_text(msg)
            if sender_match and sender_match.lower() not in f"{sender}\n{subject}\n{body}".lower():
                continue
            found = _CODE_RE.search(subject) or _CODE_RE.search(body)
            if found:
                return found.group(1)
        return None
    finally:
        try:
            mail.logout()
        except Exception:  # noqa: BLE001
            pass


async def fetch_code(hass, cfg: dict, since_epoch: float,
                     timeout: float = 120.0, poll: float = 6.0) -> str | None:
    """Poll the mailbox until the code arrives or `timeout` seconds pass."""
    deadline = time.time() + timeout
    while True:
        try:
            code = await hass.async_add_executor_job(
                _fetch_once, cfg["host"], int(cfg.get("port", 993)), cfg["user"],
                cfg["password"], cfg.get("folder", "INBOX"),
                cfg.get("sender", "yale"), since_epoch)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("IMAP read failed: %s", err)
            code = None
        if code:
            return code
        if time.time() >= deadline:
            return None
        await asyncio.sleep(poll)
