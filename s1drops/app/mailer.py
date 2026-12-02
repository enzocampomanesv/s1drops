"""Email from the tool (only: telling super-admins about access requests).

Any SMTP server works: a Gmail account with an app password (the default host),
Resend (smtp.resend.com, user "resend", password = API key) or Brevo. Set on the
VM in deploy/.env:

  S1DROPS_SMTP_USER       the account (for Gmail, the address)
  S1DROPS_SMTP_PASSWORD   its app password or API key
  S1DROPS_SMTP_HOST       default smtp.gmail.com
  S1DROPS_SMTP_PORT       default 465 (SSL); 587 uses STARTTLS
  S1DROPS_MAIL_FROM       default S1DROPS_SMTP_USER

Without a user and password nothing is sent. Sending never raises: a failure
is logged, so a mail problem can't stop someone asking for access.
"""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from typing import Iterable

log = logging.getLogger(__name__)

TOOL_URL = "https://space4all.web.app/tools/demolitions/"


def enabled() -> bool:
    return bool(os.environ.get("S1DROPS_SMTP_USER") and os.environ.get("S1DROPS_SMTP_PASSWORD"))


def send(to: Iterable[str], subject: str, body: str) -> bool:
    """Send a plain-text email; True if it went (False if off or it failed)."""
    to = [t for t in to if t]
    if not to or not enabled():
        return False
    user, password = os.environ["S1DROPS_SMTP_USER"], os.environ["S1DROPS_SMTP_PASSWORD"]
    host = os.environ.get("S1DROPS_SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("S1DROPS_SMTP_PORT", "465"))
    msg = EmailMessage()
    msg["From"] = os.environ.get("S1DROPS_MAIL_FROM") or user
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg.set_content(body)
    try:
        ctx = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=20) as s:
                s.login(user, password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls(context=ctx)
                s.login(user, password)
                s.send_message(msg)
        return True
    except Exception:  # noqa: BLE001 - never let mail break the request
        log.exception("Could not send email %r to %s", subject, to)
        return False


def access_request(to: Iterable[str], *, name: str, email: str, affiliation: str, reason: str) -> bool:
    """Tell the super-admins that someone asked for access."""
    body = (f"{name} ({email}) asked for access to Demolition detection.\n\n"
            f"Organisation: {affiliation or '(not given)'}\n"
            f"Why: {reason}\n\n"
            f"Approve or decline them under Admin > Users:\n{TOOL_URL}\n")
    return send(to, f"Access request: {name}", body)
