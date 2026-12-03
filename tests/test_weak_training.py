"""The day leans on the player's weakest themes: chances missed in their games come back as puzzles."""

from fastapi.testclient import TestClient

from coach import i18n, profile, server
from coach.puzzles import PuzzleBook

FORK = "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1"  # Nc7+ forks the king and the rook
PIN = "4k3/8/2n5/8/8/8/8/4KB2 w - - 0 1"  # Bb5 pins the knight


def chance(ply, fen, best, themes, found=False, who="me"):
    return {"ply": ply, "who": who, "kind": "attack", "found": found, "themes": themes, "phase": "endgame",
            "clock": None, "fen": fen, "best": best, "line": [best]}


def save(tmp_path, game, tactics, lessons=(), end=1):
    profile.ProfileStore(tmp_path, "roey").save(game, {**profile.record(color="white", result="1-0", end_time=end,
                                                                         lessons=list(lessons)), "tactics": tactics})


def test_a_missed_chance_is_a_puzzle_and_a_found_one_is_not(tmp_path):
    save(tmp_path, "600001", [chance(30, FORK, "Nc7+", ["fork", "endgame_tactic"]), chance(40, PIN, "Bb5", ["pin"], found=True)])
    [p] = PuzzleBook(tmp_path, "roey").all(i18n.EN, now=1)
    assert p["id"] == "600001-c30" and p["answer"]["san"] == "Nc7+" and p["name"] == "Fork"
    assert p["category"] == "chance:fork" and p["prompt"] == "You had a winning move here in this game. Find it."


def test_a_lesson_at_the_same_move_is_asked_once_and_carries_the_themes(tmp_path):
    lesson = {"category": "missed:forcing", "ply": 30, "fen_before": FORK, "best": "Nc7+", "played": "Kd1", "unique": True}
    save(tmp_path, "600002", [chance(30, FORK, "Nc7+", ["fork"])], lessons=[lesson])
    [p] = PuzzleBook(tmp_path, "roey").all(i18n.EN, now=1)
    assert p["id"] == "600002-30" and p["themes"] == ["fork"]


def test_new_puzzles_for_the_weakest_themes_come_first_and_say_so(tmp_path):
    save(tmp_path, "600003", [chance(30, FORK, "Nc7+", ["fork"])], end=1)
    save(tmp_path, "600004", [chance(30, PIN, "Bb5", ["pin"])], end=2)  # newer, so first without a priority
    book = PuzzleBook(tmp_path, "roey")
    assert [p["id"] for p in book.due(i18n.EN, now=10)["puzzles"]] == ["600004-c30", "600003-c30"]
    got = book.due(i18n.EN, now=10, priority=["fork", "pin"])["puzzles"]
    assert [p["id"] for p in got] == ["600003-c30", "600004-c30"]
    assert got[0]["focus_theme"] == {"theme": "fork", "name": "Fork"}
    save(tmp_path, "600005", [chance(30, "r3k3/8/8/1N6/8/8/8/3K4 w - - 0 1", "Nc7+", ["fork"])], end=3)
    got = book.due(i18n.EN, now=10, priority=["fork", "pin"])["puzzles"]
    assert [p["focus_theme"]["theme"] for p in got] == ["fork", "pin", "fork"]  # the themes take turns


def test_today_brings_the_weak_spots_and_an_answer_says_how_the_theme_goes(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_flash_jobs", {})
    monkeypatch.setattr(server, "_build_flash", lambda name: None)
    monkeypatch.setattr(server, "_game_lists", {"roey": (1e18, 25, [])})
    for i in range(4):  # the fork missed in four games: the weakest theme, so the week's
        save(tmp_path, f"60001{i}", [chance(30, FORK, "Nc7+", ["fork"])], end=i)
    save(tmp_path, "600020", [chance(30, PIN, "Bb5", ["pin"])], end=9)  # the pin once: a weak spot, not the week's
    c = TestClient(server.app)
    d = c.get("/api/today/roey?lang=en").json()
    assert d["practice"][0] == {"theme": "fork", "name": "Fork"}
    w = d["week"]
    assert w["pattern"] == "theme:fork" and w["theme"] == "fork" and w["name"] == "Fork" and w["level"]["level"] == "new"
    assert w["example"]["kernel"] == FORK
    week = [x for x in d["items"] if x["why"] == "week"]
    assert [x["id"] for x in week] == ["600013-c30"] and week[0]["kind"] == "puzzle" and d["plan"]["focus"] == 1
    weak = [x for x in d["items"] if x["why"] == "weak"]
    assert [x["focus_theme"]["name"] for x in weak] == ["Pin"] and d["plan"]["weak"] == 1
    out = c.post(f"/api/puzzles/roey/{week[0]['id']}", json={"correct": True, "lang": "en"}).json()
    assert out["theme"] == {"theme": "fork", "name": "Fork", "right": 1, "tries": 1}
    w = c.get("/api/today/roey?lang=en").json()["week"]  # the same theme all week, its answer counted
    assert w["pattern"] == "theme:fork" and (w["right"], w["n"]) == (1, 1) and w["level"]["level"] == "practicing"


def test_a_week_under_way_keeps_its_atlas_pattern_and_the_next_one_is_a_theme():
    from coach import weekplan
    rows = [{"pattern": "theme:fork", "weight": 2, "games": 0, "last_seen": 0},
            {"pattern": "theme:pin", "weight": 1, "games": 0, "last_seen": 0}]
    stored = {"weeks": [{"week": 100, "pattern": "fork:won", "start_rank": 0}]}
    entry, new = weekplan.current(stored, rows, {}, 100, known={"fork:won", "theme:fork", "theme:pin"})
    assert entry["pattern"] == "fork:won" and not new  # not changed in the middle of a week
    entry, new = weekplan.current(stored, rows, {}, 200, known={"fork:won", "theme:fork", "theme:pin"})
    assert entry["pattern"] == "theme:fork" and new  # the next week: the most needed theme
