from fastapi.testclient import TestClient

from coach import i18n, server
from coach.flash import FlashBook, pattern_name
from coach.patterns import ANALYSIS_VERSION
from coach.profile import ProfileStore, record

DAY = 86400
FEN = "rnbq1rk1/1p2bppp/p2ppn2/2p5/2B1P3/2NP1N1P/PPP2PP1/R1BQ1RK1 w - - 1 8"


def lesson(ply, killer="d5"):
    return {"category": "allowed:threat", "ply": ply, "move_number": 8, "played": "Be3", "killer": killer,
            "best": "a4", "fen_before": FEN}


def analysis(won="bishop", danger=("c4",)):
    return {"status": "ok", "v": ANALYSIS_VERSION, "fen": FEN, "kernel": "r5k1/8/3pp3/8/2B5/8/8/6K1 b - - 0 8",
            "killer": {"san": "d5", "from": "d6", "to": "d5"}, "motif": "threat", "won": won,
            "danger": list(danger), "pattern": f"threat:{won}"}


def store(tmp_path, n_games=2):
    s = ProfileStore(tmp_path, "roey")
    for g in range(n_games):
        s.save(f"10000{g}", record(color="white", result="0-1", end_time=10 * DAY + g, lessons=[lesson(15)]))
    return s.records()


def test_pattern_names_say_what_kind_of_move_and_what_it_wins():
    assert pattern_name("threat", "bishop", i18n.EN) == "A threat on the bishop"
    assert pattern_name("check", "knight", i18n.EN) == "A check that wins a knight"
    assert pattern_name("quiet", "mate", i18n.EN) == "A quiet move that threatens mate"
    assert pattern_name("capture", "pawn", i18n.HE) == "לוקחים את הרגלי"


def test_new_mistakes_wait_for_analysis_and_only_clear_ones_become_drills(tmp_path):
    records = store(tmp_path)
    book = FlashBook(tmp_path, "roey")
    assert [lid for lid, _ in book.pending(records)] == ["100001-15", "100000-15"]
    book.save_analysis("100001-15", analysis())
    book.save_analysis("100000-15", {"status": "weak"})  # no single move made the advantage
    assert book.pending(records) == []
    drills = book.drills(records, i18n.EN, now=12 * DAY + 10)
    assert [d["id"] for d in drills] == ["100001-15"]
    d = drills[0]
    assert d["danger"] == ["c4"] and d["orientation"] == "white" and d["name"] == "A threat on the bishop"
    assert d["source"] == "From your game 2 days ago"


def test_missed_or_slow_patterns_come_back_first(tmp_path):
    records = store(tmp_path, 3)
    book = FlashBook(tmp_path, "roey")
    for lid, _ in book.pending(records):
        book.save_analysis(lid, analysis())
    book.record("100002-15", True, 900, now=11 * DAY)  # seen, quickly
    book.record("100000-15", False, 1800, now=11 * DAY)  # missed
    order = [d["id"] for d in book.drills(records, i18n.EN, now=12 * DAY)]
    assert order == ["100000-15", "100001-15", "100002-15"]


def test_the_intuition_score_is_accuracy_and_the_median_time_to_see(tmp_path):
    book = FlashBook(tmp_path, "roey")
    book.record("100000-15", True, 1000, now=DAY)
    book.record("100000-15", True, 2000, now=DAY + 5)
    s = book.record("100000-15", False, 900, now=2 * DAY)
    assert s["recent"] == {"n": 3, "accuracy": 0.67, "median_ms": 1500}
    assert [(h["day"], h["accuracy"]) for h in s["history"]] == [(1, 1.0), (2, 0.0)]


def test_the_flash_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_flash_jobs", {})
    started = []
    monkeypatch.setattr(server, "_build_flash", lambda name: started.append(name))
    records = store(tmp_path, 1)
    client = TestClient(server.app)
    r = client.get("/api/flash/roey?lang=en").json()
    assert started == ["roey"] and r["build"]["status"] == "running" and r["drills"] == []
    FlashBook(tmp_path, "roey").save_analysis("100000-15", analysis())
    server._flash_jobs["roey"]["status"] = "ready"
    r = client.get("/api/flash/roey?lang=en").json()
    assert [d["id"] for d in r["drills"]] == ["100000-15"] and len(records) == 1
    s = client.post("/api/flash/roey/100000-15", json={"correct": True, "ms": 1200}).json()
    assert s["recent"]["n"] == 1 and s["recent"]["median_ms"] == 1200
    assert client.post("/api/flash/roey/not-an-id", json={"correct": True, "ms": 1}).status_code == 400


def test_the_atlas_counts_each_pattern_and_how_well_it_is_seen(tmp_path):
    from coach.flash import atlas
    records = store(tmp_path, 3)
    book = FlashBook(tmp_path, "roey")
    book.save_analysis("100002-15", analysis())
    book.save_analysis("100001-15", analysis())
    book.save_analysis("100000-15", {**analysis(won="knight"), "motif": "check", "pattern": "check:knight"})
    book.record("100002-15", True, 1200, now=11 * DAY)
    book.record("100001-15", False, 2000, now=11 * DAY)
    a = atlas(book, records, i18n.EN, now=12 * DAY + 10)
    assert [(p["pattern"], p["count"], p["games"]) for p in a] == [("threat:bishop", 2, 2), ("check:knight", 1, 1)]
    top = a[0]
    assert top["name"] == "A threat on the bishop" and top["last_seen"] == 2
    assert top["recognition"] == {"n": 2, "right": 1, "median_ms": 1200}
    assert top["example"]["danger"] == ["c4"] and top["example"]["orientation"] == "white"
    # a round on one pattern only
    assert {d["pattern"] for d in book.drills(records, i18n.EN, pattern="check:knight")} == {"check:knight"}


def test_older_analyses_are_redone_and_drills_carry_the_next_stages(tmp_path):
    from coach.patterns import ANALYSIS_VERSION
    records = store(tmp_path, 2)
    book = FlashBook(tmp_path, "roey")
    old = {k: v for k, v in analysis().items() if k != "v"}
    book.save_analysis("100001-15", old)  # an analysis from before the stages: redone
    book.save_analysis("100000-15", {"status": "weak"})  # weak stays weak
    assert [lid for lid, _ in book.pending(records)] == ["100001-15"]
    stages = {"v": ANALYSIS_VERSION, "punish_ok": ["d6d5"], "fen_before": FEN,
              "played": {"san": "Be3", "from": "c1", "to": "e3"}, "defend": {"best": {"san": "a4", "from": "a2", "to": "a4"}, "ok": ["a2a4"]}}
    book.save_analysis("100001-15", {**analysis(), **stages})
    assert book.pending(records) == []
    d = book.drills(records, i18n.EN)[0]
    assert d["punish"] == ["d6d5"] and d["before"] == FEN and d["defend"]["ok"] == ["a2a4"] and d["played"]["san"] == "Be3"


def test_an_answer_keeps_whether_the_threat_and_the_defence_were_found(tmp_path):
    book = FlashBook(tmp_path, "roey")
    book.record("100000-15", True, 1500, now=DAY, stages={"threat": True, "defend": False})
    book.record("100000-15", False, 900, now=DAY, stages={"threat": None, "defend": None, "other": True})
    assert [{k: a.get(k) for k in ("threat", "defend")} for a in book.answers()] == [
        {"threat": True, "defend": False}, {"threat": None, "defend": None}]


def test_safe_positions_are_mixed_into_a_round_and_answered_like_any_drill(tmp_path, monkeypatch):
    s = ProfileStore(tmp_path, "roey")
    for g in range(5):
        s.save(f"10000{g}", record(color="white", result="0-1", end_time=10 * DAY + g, lessons=[lesson(15)]))
    records = s.records()
    book = FlashBook(tmp_path, "roey")
    for g in range(5):
        book.save_analysis(f"10000{g}-15", analysis())
    # only games with a stored review (every move) are searched for safe positions
    (tmp_path / "100003.json").write_text("{}", encoding="utf-8")
    assert book.pending_decoys(records, tmp_path) == ["100003"]
    book.save_decoys("100003", [{"ply": 24, "fen": FEN, "lure": ["c4"]}])
    assert book.pending_decoys(records, tmp_path) == []
    drills = book.drills(records, i18n.EN, n=5, now=11 * DAY)
    safe = [d for d in drills if d.get("safe")]
    assert len(drills) == 5 and [d["id"] for d in safe] == ["100003-s24"]
    assert safe[0]["danger"] == [] and safe[0]["lure"] == ["c4"] and safe[0]["name"]
    assert drills[0] is not safe[0]  # never the first, so a round starts with a real one
    # a round on one pattern stays on that pattern
    assert not any(d.get("safe") for d in book.drills(records, i18n.EN, n=5, pattern="threat:bishop"))
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    assert TestClient(server.app).post("/api/flash/roey/100003-s24", json={"correct": True, "ms": 800}).status_code == 200
