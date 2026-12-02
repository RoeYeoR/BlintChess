"""Proof that a chess.com player is yours (a code in the profile), renames, and asking not to be analysed."""

import pytest
from fastapi.testclient import TestClient

from coach import accounts, identity, server
from coach import db as dbs


class Chesscom:
    """chess.com's public profiles, editable by the test as a player would edit theirs."""

    def __init__(self):
        self.profiles = {"roey": {"player_id": 111, "username": "Roey", "location": "Tel Aviv", "status": "basic"},
                         "rival": {"player_id": 222, "username": "rival", "location": "", "status": "basic"}}
        self.reads = 0

    def profile(self, username):
        self.reads += 1
        return self.profiles.get(username.lower())

    def rename(self, old, new):
        p = self.profiles.pop(old)
        p["username"] = new
        self.profiles[new.lower()] = p


@pytest.fixture
def cc(monkeypatch):
    site = Chesscom()
    monkeypatch.setattr(server, "ChessComClient", lambda: site)
    return site


@pytest.fixture
def db(tmp_path):
    return dbs.Database(tmp_path / "blint.db")


def test_the_code_in_the_location_proves_the_player(db, cc):
    acc = accounts.new_account(db)
    code = identity.start(db, cc, acc, "roey", now=0)["code"]
    assert identity.CODE_RE.fullmatch(code)
    assert identity.check(db, cc, acc, "roey", now=10) == "not_yet"
    cc.profiles["roey"]["location"] = f"Tel Aviv {code.upper()}"  # pasted next to the old text, any case
    assert identity.check(db, cc, acc, "roey", now=20) == "verified"
    assert identity.owns(db, acc, "roey") and identity.owned(db, acc) == ["roey"]
    assert identity.check(db, cc, acc, "roey", now=30) == "no_code"  # used once


def test_someone_elses_code_or_an_old_code_proves_nothing(db, cc):
    me, other = accounts.new_account(db), accounts.new_account(db)
    mine = identity.start(db, cc, me, "roey", now=0)["code"]
    identity.start(db, cc, other, "roey", now=0)
    cc.profiles["roey"]["location"] = mine
    assert identity.check(db, cc, other, "roey", now=5) == "not_yet"  # my code is not theirs
    assert identity.check(db, cc, me, "rival", now=5) == "other_player"  # made for another player
    assert identity.check(db, cc, me, "roey", now=identity.CHALLENGE_MINUTES * 60 + 1) == "expired"
    fresh = identity.start(db, cc, me, "roey", now=100)["code"]
    assert fresh != mine and identity.check(db, cc, me, "roey", now=101) == "not_yet"  # the first code stopped working


def test_checks_are_limited(db, cc):
    acc = accounts.new_account(db)
    identity.start(db, cc, acc, "roey", now=0)
    for _ in range(identity.MAX_CHECKS):
        assert identity.check(db, cc, acc, "roey", now=1) == "not_yet"
    assert identity.check(db, cc, acc, "roey", now=1) == "too_many"


def test_one_owner_at_a_time_the_later_proof_wins(db, cc):
    first, second = accounts.new_account(db), accounts.new_account(db)
    for acc in (first, second):
        cc.profiles["roey"]["location"] = identity.start(db, cc, acc, "roey", now=0)["code"]
        assert identity.check(db, cc, acc, "roey", now=1) == "verified"
    assert identity.owns(db, second, "roey") and not identity.owns(db, first, "roey")


def test_a_new_username_keeps_the_analysis_and_the_proof(db, cc):
    acc = accounts.new_account(db)
    db.put(dbs.user_owner("roey"), "game:1", {"lessons": []})
    accounts.connect(db, acc, "roey")
    cc.profiles["roey"]["location"] = identity.start(db, cc, acc, "roey", now=0)["code"]
    identity.check(db, cc, acc, "roey", now=1)
    cc.rename("roey", "RoeyNew")
    assert identity.resolve(db, cc, "roeynew", now=2) == "111"
    assert db.get(dbs.user_owner("roeynew"), "game:1") == {"lessons": []}
    assert db.get(dbs.user_owner("roey"), "game:1") is None
    assert identity.owns(db, acc, "roeynew") and not identity.owns(db, acc, "roey")
    assert [c["username"] for c in accounts.info(db, acc)["connections"]] == ["roeynew"]


def test_a_lookup_is_kept_for_a_day(db, cc):
    identity.resolve(db, cc, "rival", now=0)
    identity.resolve(db, cc, "rival", now=60)
    assert cc.reads == 1
    identity.resolve(db, cc, "rival", now=identity.RECHECK_SECONDS + 1)
    assert cc.reads == 2
    with pytest.raises(identity.NoSuchPlayer):
        identity.resolve(db, cc, "nobody")


def test_through_the_app_verify_then_ask_not_to_be_analysed(cc):
    c = TestClient(server.app)
    assert c.get("/api/players/roey").json() == {"username": "roey", "mine": False, "excluded": False}
    assert c.post("/api/players/nobody/verify").status_code == 404
    started = c.post("/api/players/roey/verify").json()
    assert started["minutes"] == identity.CHALLENGE_MINUTES
    assert c.post("/api/players/roey/check").json() == {"status": "not_yet", "mine": False}
    cc.profiles["roey"]["location"] = started["code"]
    assert c.post("/api/players/roey/check").json() == {"status": "verified", "mine": True}
    assert c.get("/api/me").json()["players"] == [{"username": "roey", "excluded": False}]

    stranger = TestClient(server.app)
    assert stranger.post("/api/players/roey/exclude").status_code == 403  # only the player can ask
    db = dbs.for_root(server.REVIEWS_DIR)
    db.put(dbs.user_owner("roey"), "patterns", {"x": 1})
    assert c.post("/api/players/roey/exclude").json() == {"excluded": True}
    assert db.get(dbs.user_owner("roey"), "patterns") is None
    for path in ("/api/today/roey", "/api/atlas/Roey", "/api/flash/roey", "/label/roey"):
        r = stranger.get(path)
        assert r.status_code == 403 and r.json()["detail"] == "excluded"
    assert stranger.post("/api/reviews", json={"username": "roey", "game_id": "123456789"}).status_code == 403
    assert stranger.get("/api/players/roey").json()["excluded"] is True
    assert stranger.get("/api/today/rival").status_code != 403  # nobody else is affected

    assert c.delete("/api/players/roey/exclude").json() == {"excluded": False}
    assert stranger.get("/api/players/roey").json()["excluded"] is False
    assert c.delete("/api/players/roey").json() == {"mine": False}
    assert c.get("/api/me").json()["players"] == []
