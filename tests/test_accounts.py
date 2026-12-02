import json

import pytest
from fastapi.testclient import TestClient

from coach import accounts
from coach import db as dbs
from coach import server

DRILL = "100001-12"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_flash_book", lambda username, account=None: (
        server.FlashBook(tmp_path, username, account), []))
    monkeypatch.delenv("BLINT_SMTP_HOST", raising=False)
    monkeypatch.delenv("BLINT_PUBLIC", raising=False)
    return tmp_path


def sid(c):
    """The session cookie (after a redirect the test client may hold an older copy too: the last is current)."""
    return [x.value for x in c.cookies.jar if x.name == "blint_sid"][-1]


def answer(c, correct, ms=1000):
    r = c.post(f"/api/flash/roey/{DRILL}", json={"correct": correct, "ms": ms})
    assert r.status_code == 200
    return r.json()


def test_two_people_train_at_once_and_keep_separate_histories_across_a_restart(root):
    a, b = TestClient(server.app), TestClient(server.app)
    answer(a, True)
    answer(a, True)
    answer(b, False)
    ida, idb = (accounts.session_account(dbs.for_root(root), c.cookies.get("blint_sid")) for c in (a, b))
    assert ida and idb and ida != idb
    # a restart: a new connection to the same file still knows both
    fresh = dbs.Database(root / "blint.db")
    assert [x["correct"] for x in fresh.get(dbs.account_owner(ida), "flash")] == [True, True]
    assert [x["correct"] for x in fresh.get(dbs.account_owner(idb), "flash")] == [False]
    assert accounts.session_account(fresh, a.cookies.get("blint_sid")) == ida


def test_the_first_visit_gets_an_anonymous_account(root):
    c = TestClient(server.app)
    me = c.get("/api/me").json()
    assert me["signed_in"] is False and me["email"] is None
    assert c.cookies.get("blint_sid")
    assert c.get("/api/me").json()["since"] == me["since"]  # the same account the next time


def test_signing_in_by_email_keeps_what_was_trained_and_follows_to_another_device(root):
    laptop = TestClient(server.app)
    answer(laptop, True)
    link = laptop.post("/api/auth/email", json={"email": "Player@Example.com"}).json()["dev_link"]
    r = laptop.get(link.replace("http://testserver", ""), follow_redirects=False)
    assert r.status_code == 303 and "signin=ok" in r.headers["location"]
    assert laptop.get("/api/me").json() == {**laptop.get("/api/me").json(), "signed_in": True, "email": "player@example.com"}
    # another device: anonymous, trains a little, then signs in with the same email
    phone = TestClient(server.app)
    answer(phone, False)
    link2 = phone.post("/api/auth/email", json={"email": "player@example.com"}).json()["dev_link"]
    phone.get(link2.replace("http://testserver", ""), follow_redirects=False)
    me = phone.get("/api/me").json()
    assert me["email"] == "player@example.com"
    flash = phone.get("/api/flash/roey").json()["score"]
    assert flash is not None
    owner = dbs.account_owner(accounts.session_account(dbs.for_root(root), sid(phone)))
    assert [x["correct"] for x in dbs.for_root(root).get(owner, "flash")] == [True]  # the email account's own wins


def test_a_sign_in_link_works_once(root):
    c = TestClient(server.app)
    link = c.post("/api/auth/email", json={"email": "a@b.co"}).json()["dev_link"].replace("http://testserver", "")
    c.get(link, follow_redirects=False)
    assert "expired" in c.get(link, follow_redirects=False).headers["location"]


def test_a_bad_email_is_refused(root):
    assert TestClient(server.app).post("/api/auth/email", json={"email": "not-an-email"}).status_code == 400


def test_a_public_server_never_hands_out_the_link(root, monkeypatch):
    monkeypatch.setenv("BLINT_PUBLIC", "1")
    r = TestClient(server.app).post("/api/auth/email", json={"email": "a@b.co"})
    assert r.status_code == 503 and "dev_link" not in r.text  # no mail server: not offered, no link made


def test_progress_kept_before_accounts_is_claimed_once_and_only_by_the_link(root):
    folder = root / "profiles" / "roey"
    folder.mkdir(parents=True)
    (folder / "flash.json").write_text(json.dumps([{"id": DRILL, "correct": True, "ms": 1, "at": 1}]), encoding="utf-8")
    d = dbs.for_root(root)
    assert accounts.legacy_players(root, d) == ["roey"]
    stranger = TestClient(server.app)
    assert stranger.get("/api/flash/roey").json()["score"]["recent"]["n"] == 0  # typing the name claims nothing
    token = accounts.claim_link(d, "roey")
    owner = TestClient(server.app)
    assert "claimed=1" in owner.get(f"/auth/claim?token={token}", follow_redirects=False).headers["location"]
    assert owner.get("/api/flash/roey").json()["score"]["recent"]["n"] == 1
    assert accounts.legacy_players(root, d) == []
    again = accounts.claim_link(d, "roey")
    assert "claimed=0" in stranger.get(f"/auth/claim?token={again}", follow_redirects=False).headers["location"]


def test_export_and_delete(root):
    c = TestClient(server.app)
    answer(c, True)
    data = c.get("/api/me/export")
    assert data.headers["content-disposition"].startswith("attachment")
    assert data.json()["training"]["flash"][0]["id"] == DRILL
    before = accounts.session_account(dbs.for_root(root), c.cookies.get("blint_sid"))
    assert c.delete("/api/me").json() == {"deleted": True}
    d = dbs.for_root(root)
    assert d.one("SELECT 1 FROM accounts WHERE id=?", (before,)) is None
    assert d.docs(dbs.account_owner(before)) == {}
    assert c.get("/api/me/export").json()["training"] == {}  # the device goes on as a new, empty account


def test_signing_out_starts_a_new_anonymous_account(root):
    c = TestClient(server.app)
    answer(c, True)
    first = c.cookies.get("blint_sid")
    assert c.post("/api/auth/logout").json()["signed_in"] is False
    assert c.cookies.get("blint_sid") != first
    assert c.get("/api/me/export").json()["training"] == {}
