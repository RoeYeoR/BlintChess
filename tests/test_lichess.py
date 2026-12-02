"""Signing in with Lichess: PKCE, one-use state bound to the browser, and an account per Lichess player."""

import base64
import hashlib
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from coach import accounts, server
from coach import db as dbs

DRILL = "100001-12"


class Reply:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data or {}

    def json(self):
        return self._data


class FakeLichess:
    """lichess.org's token and account endpoints, checking what a real server checks."""

    def __init__(self, user="DrNykterstein"):
        self.user, self.challenges, self.revoked = user, {}, []

    def authorize(self, url):
        """The player says yes on Lichess's page: a code for this challenge."""
        q = parse_qs(urlparse(url).query)
        assert q["response_type"] == ["code"] and q["code_challenge_method"] == ["S256"]
        code = f"code-{len(self.challenges)}"
        self.challenges[code] = (q["code_challenge"][0], q["redirect_uri"][0])
        return code, q["state"][0]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, url, data):
        challenge, redirect = self.challenges.pop(data["code"], (None, None))
        digest = base64.urlsafe_b64encode(hashlib.sha256(data["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        if challenge != digest or redirect != data["redirect_uri"]:
            return Reply(400, {"error": "invalid_grant"})
        return Reply(200, {"access_token": f"tok-{self.user}"})

    def get(self, url, headers):
        assert url.endswith("/api/account") and headers["Authorization"] == f"Bearer tok-{self.user}"
        return Reply(200, {"id": self.user.lower(), "username": self.user})

    def delete(self, url, headers):
        self.revoked.append(headers["Authorization"])
        return Reply(204)


@pytest.fixture
def site(tmp_path, monkeypatch):
    fake = FakeLichess()
    monkeypatch.setattr(server, "_lichess_client", lambda: fake)
    monkeypatch.setattr(server, "_flash_book", lambda username, account=None: (server.FlashBook(tmp_path, username, account), []))
    return fake


def sign_in(c, site):
    r = c.get("/auth/lichess", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://lichess.org/oauth?")
    code, state = site.authorize(r.headers["location"])
    return c.get(f"/auth/lichess/callback?code={code}&state={state}", follow_redirects=False)


def test_signing_in_binds_the_lichess_player_and_gives_the_token_back(site):
    c = TestClient(server.app)
    r = sign_in(c, site)
    assert r.headers["location"] == "/#/today?lichess=ok"
    me = c.get("/api/me").json()
    assert me["signed_in"] is True and me["lichess"] == "drnykterstein"
    assert site.revoked == ["Bearer tok-DrNykterstein"]  # nothing kept on Lichess's side


def test_the_same_player_on_another_device_gets_the_same_account_and_its_training(site):
    a, b = TestClient(server.app), TestClient(server.app)
    sign_in(a, site)
    b.post(f"/api/flash/roey/{DRILL}", json={"correct": True, "ms": 900})  # trained anonymously on device b
    assert sign_in(b, site).headers["location"] == "/#/today?lichess=ok"
    db = dbs.for_root(server.REVIEWS_DIR)
    ida, idb = (accounts.session_account(db, [x.value for x in c.cookies.jar if x.name == "blint_sid"][-1]) for c in (a, b))
    assert ida == idb
    assert [x["correct"] for x in db.get(dbs.account_owner(ida), "flash")] == [True]


def test_a_state_from_another_browser_or_used_twice_signs_nobody_in(site):
    starter, victim = TestClient(server.app), TestClient(server.app)
    r = starter.get("/auth/lichess", follow_redirects=False)
    code, state = site.authorize(r.headers["location"])
    victim.get("/api/me")
    assert victim.get(f"/auth/lichess/callback?code={code}&state={state}", follow_redirects=False).headers["location"] == "/#/today?lichess=expired"
    assert victim.get("/api/me").json()["signed_in"] is False
    assert starter.get(f"/auth/lichess/callback?code={code}&state={state}", follow_redirects=False).headers["location"] == "/#/today?lichess=expired"


def test_saying_no_on_lichess_and_a_wrong_verifier(site):
    c = TestClient(server.app)
    assert c.get("/auth/lichess/callback?error=access_denied", follow_redirects=False).headers["location"] == "/#/today?lichess=denied"
    r = c.get("/auth/lichess", follow_redirects=False)
    _, state = site.authorize(r.headers["location"])
    assert c.get(f"/auth/lichess/callback?code=forged&state={state}", follow_redirects=False).headers["location"] == "/#/today?lichess=expired"
    assert c.get("/api/me").json()["lichess"] is None


def test_an_email_account_that_signs_in_with_lichess_keeps_both(site, monkeypatch):
    monkeypatch.delenv("BLINT_SMTP_HOST", raising=False)
    c = TestClient(server.app)
    link = c.post("/api/auth/email", json={"email": "player@example.com"}).json()["dev_link"]
    c.get(link.replace("http://testserver", ""), follow_redirects=False)
    sign_in(c, site)
    me = c.get("/api/me").json()
    assert me["email"] == "player@example.com" and me["lichess"] == "drnykterstein"
