"""Sending the one-time sign-in link.

With an SMTP server configured in .env (BLINT_SMTP_HOST, BLINT_SMTP_PORT, BLINT_SMTP_USER,
BLINT_SMTP_PASSWORD, BLINT_MAIL_FROM) the link goes by email: port 465 speaks TLS from the start, any
other port (587) upgrades with STARTTLS. Without one (development), it is printed in the server's console
instead, and the server may hand it to a browser on the same computer.

Any SMTP provider works; with Resend: host smtp.resend.com, port 465, user "resend", the password is the
API key, and the sender is an address on a domain verified there (see .env.example).
"""

from __future__ import annotations

import html
import os
import smtplib
from email.message import EmailMessage


class MailError(Exception):
    """The mail server could not take the message (wrong settings, or the service is down)."""


def configured() -> bool:
    return bool(os.environ.get("BLINT_SMTP_HOST") and os.environ.get("BLINT_MAIL_FROM"))


def message(email: str, link: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = "Your BlintChess sign-in link"
    msg["From"] = os.environ.get("BLINT_MAIL_FROM", "BlintChess <noreply@localhost>")
    msg["To"] = email
    msg.set_content(f"Open this link to sign in to BlintChess (it works once, for 30 minutes):\n\n{link}\n\n"
                    "If you did not ask for it, ignore this email: nothing happens without the link.")
    href = html.escape(link, quote=True)
    msg.add_alternative(f"""<!doctype html><html><body style="margin:0;padding:24px;background:#F6F3EC;font-family:Inter,Segoe UI,Arial,sans-serif;color:#17253B">
<div style="max-width:440px;margin:0 auto;background:#FFFFFF;border:1px solid #E2DCD0;border-radius:14px;padding:28px">
<h1 style="margin:0 0 10px;font-size:22px;color:#17253B">Sign in to BlintChess</h1>
<p style="margin:0 0 22px;color:#354358;font-size:15px;line-height:1.5">Tap the button to sign in. The link works once, for 30 minutes.</p>
<a href="{href}" style="display:inline-block;background:#F5B642;color:#17253B;font-weight:700;text-decoration:none;padding:12px 22px;border-radius:10px">Sign in</a>
<p style="margin:24px 0 0;color:#566274;font-size:13px;line-height:1.5">If you did not ask for this, ignore this email: nothing happens without the link.</p>
</div></body></html>""", subtype="html")
    return msg


def send_login(email: str, link: str) -> bool:
    """True if the email was sent; False if there is no mail server (the link is printed instead).
    Raises MailError if the server is set up but did not take the message."""
    if not configured():
        print(f"[BlintChess] sign-in link for {email}: {link}", flush=True)
        return False
    msg = message(email, link)
    host, port = os.environ["BLINT_SMTP_HOST"], int(os.environ.get("BLINT_SMTP_PORT", "587"))
    try:
        if port == 465:
            s = smtplib.SMTP_SSL(host, port, timeout=20)
        else:
            s = smtplib.SMTP(host, port, timeout=20)
            s.starttls()
        with s:
            if os.environ.get("BLINT_SMTP_USER"):
                s.login(os.environ["BLINT_SMTP_USER"], os.environ.get("BLINT_SMTP_PASSWORD", ""))
            s.send_message(msg)
    except (smtplib.SMTPException, OSError) as e:
        print(f"[BlintChess] could not send the sign-in email: {type(e).__name__}: {e}", flush=True)
        raise MailError(str(e)) from None
    return True
