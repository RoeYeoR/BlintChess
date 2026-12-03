"""Signing in by email for real: the link survives mail scanners, an inbox can't be flooded, a failed send
says so, and the link points to the public address."""

import smtplib

from conftest import use_link
from fastapi.testclient import TestClient

from coach import mailer, server


def ask(c, email="player@example.com", **kw):
    return c.post("/api/auth/email", json={"email": email}, **kw)


def test_opening_the_link_does_not_use_it_only_the_button_does():
    c = TestClient(server.app)
    link = ask(c).json()["dev_link"].replace("http://testserver", "")
    for _ in range(3):  # a mail scanner opening the link, more than once
        page = c.get(link)
        assert page.status_code == 200 and "Sign in" in page.text and 'method="post"' in page.text
    r = use_link(c, link)
    assert r.status_code == 303 and "signin=ok" in r.headers["location"]
    assert "no longer works" in c.get(link).text  # used: the page says so


def test_the_button_works_only_from_our_own_page():
    c = TestClient(server.app)
    token = ask(c).json()["dev_link"].split("token=")[1]
    r = c.post("/auth/verify", data={"token": token}, headers={"Origin": "https://evil.example"}, follow_redirects=False)
    assert r.status_code == 403
    assert "signin=ok" in use_link(c, f"x?token={token}").headers["location"]  # still unused


def test_at_most_three_emails_to_one_address_in_a_while():
    c = TestClient(server.app)
    assert [ask(c, "flood@example.com").status_code for _ in range(4)] == [200, 200, 200, 429]
    assert ask(c, "other@example.com").status_code == 200


def test_a_failed_send_says_so_and_the_link_uses_the_public_address(monkeypatch):
    monkeypatch.setenv("BLINT_SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("BLINT_MAIL_FROM", "BlintChess <hello@blintchess.com>")
    monkeypatch.setenv("BLINT_SMTP_PORT", "465")
    monkeypatch.setenv("BLINT_PUBLIC_URL", "https://blintchess.com")
    sent = []

    class Server:
        def __init__(self, host, port, timeout):
            assert (host, port) == ("smtp.example.com", 465)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)  # port 465: TLS from the start
    c = TestClient(server.app, base_url="http://attacker.example")
    assert ask(c).json() == {"sent": True}
    body = sent[0].get_body(("plain",)).get_content()
    assert "https://blintchess.com/auth/verify?token=" in body and "attacker" not in body
    assert sent[0].get_body(("html",)) is not None

    def broken(*a, **k):
        raise smtplib.SMTPAuthenticationError(535, b"bad key")

    monkeypatch.setattr(smtplib, "SMTP_SSL", broken)
    r = ask(c, "second@example.com")
    assert r.status_code == 502 and "mail_failed" in r.text


def test_the_email_escapes_the_link():
    msg = mailer.message("a@b.co", 'https://x/auth/verify?token=a"><script>')
    assert "<script>" not in msg.get_body(("html",)).get_content()
