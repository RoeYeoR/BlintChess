"""The week's plan: one pattern all week, chosen by what costs games, with a goal and the week's progress."""

import datetime as dt

from fastapi.testclient import TestClient
from test_flash import analysis, store

from coach import server, weekplan
from coach.flash import FlashBook

DAY = 86400
WED = dt.datetime(2026, 12, 2, 15, 0, tzinfo=dt.timezone.utc).timestamp()  # a Wednesday afternoon, UTC


def row(p, games, last_seen=1):
    return {"pattern": p, "games": games, "count": games, "last_seen": last_seen}


def test_a_week_starts_on_sunday_in_hebrew_and_monday_otherwise_in_the_players_time():
    assert dt.datetime.fromtimestamp(weekplan.week_start(WED), dt.timezone.utc).strftime("%a %d %H") == "Mon 30 00"
    assert dt.datetime.fromtimestamp(weekplan.week_start(WED, sunday=True), dt.timezone.utc).strftime("%a %d") == "Sun 29"
    # Israel (2 hours ahead, getTimezoneOffset -120): the week starts at local midnight, 22:00 UTC the day before
    il = weekplan.week_start(WED, tz=-120, sunday=True)
    assert dt.datetime.fromtimestamp(il, dt.timezone.utc).strftime("%a %d %H") == "Sat 28 22"


def test_the_pattern_that_costs_most_games_and_is_not_strong_is_chosen():
    rows = [row("a", 5), row("b", 7), row("c", 7, last_seen=9)]
    levels = {"b": {"rank": 3}}  # b is strong already
    assert weekplan.choose(rows, levels, []) == "c"
    assert weekplan.choose(rows, {"b": {"rank": 3}, "c": {"rank": 3}, "a": {"rank": 3}}, []) == "b"  # all strong: keep sharp
    assert weekplan.choose([], {}, []) is None


def test_a_goal_not_reached_carries_over_once_never_a_third_week():
    rows = [row("a", 9), row("b", 5)]
    one = [{"week": 1, "pattern": "b", "start_rank": 1}]
    assert weekplan.choose(rows, {"b": {"rank": 1}}, one) == "b"  # still practicing: another week
    assert weekplan.choose(rows, {"b": {"rank": 2}}, one) == "a"  # reached reliable: something new
    two = [{"week": 0, "pattern": "b", "start_rank": 1}, *one]
    assert weekplan.choose(rows, {"b": {"rank": 1}}, two) == "a"


def test_the_week_keeps_its_pattern_and_a_coach_sets_it():
    rows = [row("a", 9), row("b", 5)]
    entry, new = weekplan.current({}, rows, {}, start=100)
    assert entry == {"week": 100, "pattern": "a", "start_rank": 0} and new
    stored = weekplan.save({}, entry)
    rows.append(row("z", 50))  # a new pattern costs more games mid-week: the week does not change
    assert weekplan.current(stored, rows, {}, start=100) == (entry, False)
    coach, new = weekplan.current(stored, rows, {"b": {"rank": 1}}, start=100, forced="b")
    assert coach["pattern"] == "b" and coach["start_rank"] == 1 and new
    assert weekplan.current(stored, rows, {}, start=100 + 7 * DAY)[0]["pattern"] == "a"  # goal not reached: carries over
    assert weekplan.current(stored, rows, {"a": {"rank": 2}}, start=100 + 7 * DAY)[0]["pattern"] == "z"  # reached: chosen again


def test_progress_says_the_goal_this_weeks_answers_and_the_days_trained():
    entry = {"week": 0, "pattern": "a", "start_rank": 1}
    evs = [(-DAY, "1", True), (DAY, "1", True), (2 * DAY, "2", False)]
    p = weekplan.progress(entry, {"rank": 1}, evs, [-DAY, DAY, 2 * DAY + 5], start=0, now=2 * DAY + 60)
    assert p["goal"] == "reliable" and not p["reached"] and (p["right"], p["n"]) == (1, 2)
    assert p["days"] == [False, True, True, False, False, False, False] and p["today"] == 2
    assert weekplan.progress({**entry, "start_rank": 2}, {"rank": 3}, [], [], 0, 0)["reached"]
    assert weekplan.progress({**entry, "start_rank": 3}, {"rank": 3}, [], [], 0, 0)["goal"] is None


def test_today_brings_the_weeks_pattern_and_keeps_it_all_week(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_flash_jobs", {})
    monkeypatch.setattr(server, "_build_flash", lambda name: None)
    monkeypatch.setattr(server, "_flash_book", lambda username, account=None: (FlashBook(tmp_path, username, account), records))
    monkeypatch.setattr(server, "_game_lists", {"roey": (1e18, 25, [])})
    records = store(tmp_path, 3)
    for r in records:
        for les in r["lessons"]:
            les["clock_left_s"] = None
    book = FlashBook(tmp_path, "roey")
    for lid, _ in book.pending(records):
        book.save_analysis(lid, analysis())
    c = TestClient(server.app)
    d = c.get("/api/today/roey?lang=en&tz=-120").json()
    w = d["week"]
    assert w["pattern"] == "threat:bishop" and w["name"] == "A threat on the bishop" and w["by"] == "plan"
    assert w["goal_name"] == "Reliable" and w["n"] == 0 and len(w["days"]) == 7
    assert d["items"][0]["why"] == "week" and d["plan"]["focus"] >= 1
    c.post("/api/flash/roey/100000-15", json={"correct": True, "ms": 900, "lang": "en"})
    again = c.get("/api/today/roey?lang=en&tz=-120").json()["week"]
    assert again["pattern"] == w["pattern"] and (again["right"], again["n"]) == (1, 1) and any(again["days"])
