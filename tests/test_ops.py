"""The work behind the scenes: the engine's cache, the jobs log, usage and budgets, and the limits."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from coach import db as dbs
from coach import jobs, limits, server, usage
from coach.enginecache import EngineCache
from coach.models import Eval


@pytest.fixture
def db(tmp_path):
    return dbs.Database(tmp_path / "blint.db")


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.delenv("BLINT_PUBLIC", raising=False)
    server._buckets.clear()
    yield tmp_path
    server._buckets.clear()


def an_eval():
    return Eval(cp=35, best_line=("e4", "e5"), alt_cp=10, alt_move="d4")


def test_the_engine_cache_survives_a_restart_and_keeps_settings_apart(tmp_path, db):
    ev = an_eval()
    EngineCache(db, "depth14/multipv2", "sf:1")["fen1"] = ev
    fresh = dbs.Database(tmp_path / "blint.db")
    again = EngineCache(fresh, "depth14/multipv2", "sf:1")
    assert "fen1" in again and again["fen1"] == ev and isinstance(again["fen1"].best_line, tuple)
    assert again.hits == 1
    assert "fen1" not in EngineCache(fresh, "depth12/multipv2", "sf:1")  # another depth
    assert "fen1" not in EngineCache(fresh, "depth14/multipv2", "sf:2")  # another engine
    assert len(again) == 1


def test_llm_budgets_per_account_per_day_and_for_the_app_per_month(db, monkeypatch):
    monkeypatch.setenv("BLINT_LLM_DAILY_TOKENS", "1000")
    monkeypatch.setenv("BLINT_LLM_MONTHLY_TOKENS", "5000")
    now = 1_000_000_000.0
    usage.record(db, "a", "review.llm", tokens_in=600, tokens_out=500, now=now - 60)
    assert not usage.llm_allowed(db, "a", now=now)
    assert usage.llm_allowed(db, "b", now=now)
    assert usage.llm_allowed(db, "a", now=now + usage.DAY)  # a new day
    usage.record(db, "c", "review.llm", tokens_in=4000, now=now - 60)
    assert not usage.llm_allowed(db, "b", now=now)  # the whole app is over its month


def test_metered_records_every_messages_call(db):
    response = SimpleNamespace(model="claude-x", usage=SimpleNamespace(input_tokens=120, output_tokens=30))
    messages = SimpleNamespace(create=lambda **kw: response, parse=lambda **kw: response)
    client = SimpleNamespace(messages=messages, beta=SimpleNamespace(messages=messages))
    m = usage.Metered(client, db, "acc", "review.llm")
    assert m.messages.create(model="claude-x") is response
    m.beta.messages.parse(model="claude-x")
    assert usage.tokens_since(db, 0, "acc") == 300
    s = usage.summary(db, 30)
    assert s["by_feature"][0]["key"] == "review.llm" and s["by_feature"][0]["calls"] == 2


def test_jobs_running_at_a_stop_are_marked_interrupted(db):
    done, cut = jobs.start(db, "review", "1"), jobs.start(db, "profile", "roey")
    jobs.update(db, cut, total=10, done=4)
    jobs.finish(db, done)
    assert jobs.interrupt_running(db) == 1
    by = {j["id"]: j for j in jobs.recent(db)}
    assert by[done]["status"] == "ready"
    assert by[cut]["status"] == "interrupted" and by[cut]["done"] == 4


def test_too_many_analyses_at_once_is_busy(root, monkeypatch):
    monkeypatch.setattr(server, "MAX_QUEUED_REVIEWS", 1)
    monkeypatch.setattr(server, "_jobs", {"999": {"status": "running", "stage": "engine", "started": 0}})

    class Archive:
        def find_game(self, username, game_id):
            return {"pgn": "", "end_time": 1}

    monkeypatch.setattr(server, "ChessComClient", Archive)
    r = TestClient(server.app).post("/api/reviews", json={"username": "roey", "game_id": "123456789"})
    assert r.status_code == 503 and r.headers["retry-after"] == "60"


def test_usage_report_only_from_this_computer(root, monkeypatch):
    c = TestClient(server.app)
    assert set(c.get("/api/admin/usage").json()) >= {"by_feature", "jobs", "cache"}
    monkeypatch.setenv("BLINT_PUBLIC", "1")
    assert c.get("/api/admin/usage").status_code == 403


def test_buckets_refill_with_time():
    b = limits.Buckets({"x": (2, 10.0)})
    assert b.take("ip", "x", now=0) == 0 and b.take("ip", "x", now=0) == 0
    assert b.take("ip", "x", now=0) == pytest.approx(5.0)
    assert b.take("other", "x", now=0) == 0  # each address its own
    assert b.take("ip", "x", now=5.0) == 0


def test_kinds_of_request():
    assert limits.kind_of("GET", "/app.js") is None
    assert limits.kind_of("POST", "/api/auth/email") == "signin"
    assert limits.kind_of("POST", "/api/reviews") == "analyse"
    assert limits.kind_of("POST", "/api/flash/roey/1-2") == "write"
    assert limits.kind_of("GET", "/api/today/roey") == "read"


def test_too_many_requests_and_too_large_bodies(root, monkeypatch):
    monkeypatch.setattr(server, "_buckets", limits.Buckets({**limits.RULES, "signin": (2, 600.0)}))
    c = TestClient(server.app)
    for _ in range(2):
        assert c.post("/api/auth/email", json={"email": "not an email"}).status_code != 429
    r = c.post("/api/auth/email", json={"email": "a@b.co"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    big = c.post("/api/flash/roey/1-2", content=b"x" * (limits.MAX_BODY + 1), headers={"content-type": "application/json"})
    assert big.status_code == 413
