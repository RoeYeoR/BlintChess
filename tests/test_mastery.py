"""Review dates per position and mastery per pattern (mastery.py), and how they shape the day's session."""

from fastapi.testclient import TestClient
from test_flash import analysis, store

from coach import i18n, mastery, server
from coach.flash import FlashBook

DAY = 86400
A = {f"{g}-15": {"pattern": "threat:knight"} for g in range(1, 6)}  # five positions of one pattern


def ans(pid, day, ok, ms=900, **kw):
    return {"id": pid, "correct": ok, "ms": ms, "at": day * DAY, **kw}


def lvl(answers, puzzles=None):
    return mastery.level(mastery.events(answers, puzzles or {}, A).get("threat:knight", []))


def test_a_drill_comes_back_sooner_when_missed_and_later_when_seen():
    assert mastery.drill_state([]) == {"box": 0, "due": None, "seen": False}
    assert mastery.drill_state([ans("1-15", 10, False)])["due"] == 11 * DAY  # missed: tomorrow
    assert mastery.drill_state([ans("1-15", 10, True)])["due"] == 13 * DAY  # seen at once: in 3 days
    assert mastery.drill_state([ans("1-15", 10, True, ms=20000)])["due"] == 11 * DAY  # seen, slowly: tomorrow
    up = [ans("1-15", 1, True), ans("1-15", 4, True), ans("1-15", 11, True)]
    assert mastery.drill_state(up) == {"box": 4, "due": 32 * DAY, "seen": True}  # then 7, 21 days
    assert mastery.drill_state([*up, ans("1-15", 32, False)])["box"] == 1  # a miss starts over


def test_one_position_solved_again_and_again_is_still_practicing():
    m = lvl([ans("1-15", d, True) for d in range(1, 6)])
    assert m["level"] == "practicing"
    assert m["need"] == {"what": "positions", "have": 1, "of": 2}


def test_reliable_then_strong_then_a_miss_takes_it_back():
    assert lvl([])["level"] == "new"
    two = [ans("1-15", 1, True), ans("2-15", 2, True)]
    assert lvl(two)["level"] == "reliable"
    assert lvl(two)["need"] == {"what": "positions", "have": 2, "of": 3}
    strong = [*two, ans("3-15", 9, True)]  # a third position, a week after the first right answer
    assert lvl(strong)["level"] == "strong" and lvl(strong)["need"] is None
    assert lvl([*strong, ans("1-15", 10, False)])["level"] == "practicing"  # the last answer was wrong
    assert lvl([*strong, ans("1-15", 10, False)])["need"] == {"what": "next_right"}
    same_week = [*two, ans("3-15", 4, True)]
    assert lvl(same_week)["level"] == "reliable" and lvl(same_week)["need"] == {"what": "week"}


def test_puzzles_safe_positions_and_new_positions_count_as_they_should():
    puzzles = {"1-15": {"log": [[1 * DAY, True]]}}
    m = lvl([ans("2-15", 2, True), ans("9-s3", 2, True)], puzzles)  # a puzzle and a drill; the safe one is no pattern
    assert m["level"] == "reliable" and m["answers"] == 2
    # a never-seen position of the same pattern (the transfer stage) is one more position
    days = [ans("2-15", 4, True), ans("2-15", 9, True)]
    assert lvl([ans("1-15", 1, True, transfer=True), *days])["level"] == "strong"
    assert lvl([ans("1-15", 1, True), *days])["level"] == "reliable"  # without it: two positions
    old = {"1-15": {"last": 1 * DAY, "last_correct": True}}  # answered before the log existed
    assert lvl([ans("2-15", 2, True)], old)["level"] == "reliable"


def test_the_level_and_what_it_needs_are_said_in_words():
    m = mastery.describe(lvl([ans("1-15", 1, True)]), i18n.EN)
    assert m["name"] == "Practicing" and m["next"] == "Toward Reliable: right on 1 of 2 different positions"
    assert mastery.describe(mastery.level([]), i18n.HE)["next"] == "עוד לא תורגל"
    before = mastery.describe(lvl([ans("1-15", 1, True)]), i18n.EN)
    after = mastery.describe(lvl([ans("1-15", 1, True), ans("2-15", 2, True)]), i18n.EN)
    assert mastery.change(before, after)["up"] is True and mastery.change(after, after)["up"] is False


def test_the_day_brings_back_what_is_due_before_anything_new():
    puzzles = [{"id": "1-0", "last": {"at": 1}}, {"id": "1-1"}]
    drills = [{"id": "2-0", "why": "new"}, {"id": "2-1", "why": "due", "pattern": "p"}, {"id": "2-2", "why": "due", "pattern": "p"},
              {"id": "2-3", "why": "due", "pattern": "q"}]
    items = server.today_items(puzzles, drills, most=10)
    assert [x["why"] for x in items] == ["due"] * 4 + ["new"] * 2
    assert [x["id"] for x in items[:4]] == ["1-0", "2-1", "2-3", "2-2"]  # the same pattern not twice in a row
    full = server.today_items([], [{"id": f"3-{i}", "why": "due"} for i in range(12)] + [{"id": "4-0", "why": "new"}], most=10)
    assert len(full) == 10 and all(x["why"] == "due" for x in full)  # a backlog: nothing new today


def test_due_only_leaves_out_drills_not_due_yet(tmp_path):
    records = store(tmp_path, 3)
    book = FlashBook(tmp_path, "roey")
    for lid, _ in book.pending(records):
        book.save_analysis(lid, analysis())
    book.record("100002-15", True, 900, now=11 * DAY)  # back in 3 days
    book.record("100000-15", False, 1800, now=11 * DAY)  # back tomorrow
    got = [(d["id"], d["why"]) for d in book.drills(records, i18n.EN, now=12 * DAY, due_only=True)]
    assert got == [("100000-15", "due"), ("100001-15", "new")]


def test_an_answer_says_what_it_did_to_the_pattern_and_the_atlas_shows_levels(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_flash_jobs", {})
    monkeypatch.setattr(server, "_build_flash", lambda name: None)
    records = store(tmp_path, 2)
    book = FlashBook(tmp_path, "roey")
    for lid, _ in book.pending(records):
        book.save_analysis(lid, analysis())
    c = TestClient(server.app)
    first = c.post("/api/flash/roey/100000-15", json={"correct": True, "ms": 900, "lang": "en"}).json()
    assert first["mastery"]["level"] == "practicing" and first["mastery"]["up"] is False
    assert first["mastery"]["pattern_name"] == "A threat on the bishop"
    second = c.post("/api/puzzles/roey/100001-15", json={"correct": True, "lang": "en"}).json()
    # right on two positions, but on one day: reliable needs a second day
    assert second["mastery"]["next"] == "Toward Reliable: right on 1 of 2 different days"
    [p] = c.get("/api/atlas/roey?lang=en").json()["patterns"]
    assert p["mastery"]["name"] == "Practicing"
