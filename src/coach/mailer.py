"""Sending the one-time sign-in link.

With an SMTP server configured in .env (BLINT_SMTP_HOST, BLINT_SMTP_PORT, BLINT_SMTP_USER,
BLINT_SMTP_PASSWORD, BLINT_MAIL_FROM) the link goes by email. Without one (development), it is printed
in the server's console instead, and the server may hand it to a browser on the same computer.
"""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage


def configured() -> bool:
    return bool(os.environ.get("BLINT_SMTP_HOST") and os.environ.get("BLINT_MAIL_FROM"))


def send_login(email: str, link: str) -> bool:
    """True if the email was sent; False if there is no mail server (the link is printed instead)."""
    if not configured():
        print(f"[BlintChess] sign-in link for {email}: {link}", flush=True)
        return False
    msg = EmailMessage()
    msg["Subject"] = "Your BlintChess sign-in link"
    msg["From"] = os.environ["BLINT_MAIL_FROM"]
    msg["To"] = email
    msg.set_content(f"Open this link to sign in to BlintChess (it works once, for 30 minutes):\n\n{link}\n\n"
                    "If you did not ask for it, ignore this email.")
    port = int(os.environ.get("BLINT_SMTP_PORT", "587"))
    with smtplib.SMTP(os.environ["BLINT_SMTP_HOST"], port, timeout=20) as s:
        s.starttls()
        if os.environ.get("BLINT_SMTP_USER"):
            s.login(os.environ["BLINT_SMTP_USER"], os.environ.get("BLINT_SMTP_PASSWORD", ""))
        s.send_message(msg)
    return True
