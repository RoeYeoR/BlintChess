"""Coach mode: a coach invites students with a link, sees their training on one player, and sets each one
a pattern to work on, which comes first in the student's Today."""

import pytest
from fastapi.testclient import TestClient

from coach import coaching, server
from coach import db as dbs
from coach.flash import FlashBook
from coach.patterns import ANALYSIS_VERSION
from coach.profile import ProfileStore, record

DAY = 86400
FEN = "rnbq1rk1/1p2bppp/p2ppn2/2p5/2B1P3/2NP1N1P/PPP2PP1/R1BQ1RK1 w - - 1 8"


def analysis(won):
    return {"status": "ok", "v": ANALYSIS_VERSION, "fen": FEN, "kernel": "r5k1/8/3pp3/8/2B5/8/8/6K1 b - - 0 8",
            "killer": {"san": "d5", "from": "d6", "to": "d5"}, "motif": "threat", "won": won,
            "danger": ["c4"], "pattern": f"threat:{won}"}


@pytest.fixture
def student_games(tmp_path, monkeypatch):
    """The student's player 'kid' with three analysed mistakes: two kinds of pattern."""
    monkeypatch.setattr(server, "_flash_book", lambda username, account=None: (
        FlashBook(tmp_path, username, account), ProfileStore(tmp_path, username).records()))
    monkeypatch.setattr(server, "_game_lists", {"kid": (1e18, 25, [])})  # no fetching from chess.com
    store = ProfileStore(tmp_path, "kid")
    book = FlashBook(tmp_path, "kid")
    for g, won in enumerate(["bishop", "bishop", "knight"]):
        lesson = {"category": "allowed:threat", "ply": 15, "move_number": 8, "played": "Be3", "killer": "d5",
                  "best": "a4", "fen_before": FEN, "clock_left_s": None}
        store.save(f"20000{g}", record(color="white", result="0-1", end_time=10 * DAY + g, lessons=[lesson]))
        book.save_analysis(f"20000{g}-15", analysis(won))
    return tmp_path


def signed_in(email):
    c = TestClient(server.app)
    link = c.post("/api/auth/email", json={"email": email}).json()["dev_link"]
    c.get(link.replace("http://testserver", ""), follow_redirects=False)
    return c


def test_a_coach_must_sign_in_and_name_themself_before_inviting():
    anon = TestClient(server.app)
    assert anon.post("/api/coach/invite").status_code == 403
    coach = signed_in("coach@example.com")
    assert coach.post("/api/coach/invite").status_code == 400  # students see a name first
    assert coach.post("/api/coach/name", json={"name": " Coach   Dana "}).json()["name"] == "Coach Dana"
    inv = coach.post("/api/coach/invite").json()
    assert coaching.CODE_RE.match(inv["code"])
    assert coach.get("/api/coach").json()["invite"]["code"] == inv["code"]
    again = coach.post("/api/coach/invite").json()  # a new link: the old one stops working
    assert TestClient(server.app).get(f"/api/join/{inv['code']}").status_code == 404
    assert TestClient(server.app).get(f"/api/join/{again['code']}").json() == {"coach": "Coach Dana"}


def test_a_student_joins_the_coach_sees_their_training_and_sets_a_focus(student_games):
    coach = signed_in("coach@example.com")
    coach.post("/api/coach/name", json={"name": "Coach Dana"})
    code = coach.post("/api/coach/invite").json()["code"]

    kid = TestClient(server.app)  # no sign-in needed to be a student
    assert kid.post("/api/flash/kid/200000-15", json={"correct": False, "ms": 3000}).status_code == 200
    j = kid.post(f"/api/join/{code}", json={"username": "Kid"}).json()
    assert j["coach"] == "Coach Dana"
    assert [c["name"] for c in kid.get("/api/me").json()["coaches"]] == ["Coach Dana"]

    home = coach.get("/api/coach?lang=en").json()
    [s] = home["students"]
    assert s["username"] == "kid" and s["games"] == 3 and s["activity"]["total"] == 1
    assert s["activity"]["days"][-1] is True and s["activity"]["week_right"] == 0
    assert "example.com" not in str(home)  # the coach never sees the student's email
    assert s["top"][0]["pattern"] == "threat:bishop"

    detail = coach.get(f"/api/coach/students/{s['id']}?lang=en").json()
    assert [p["pattern"] for p in detail["patterns"]] == ["threat:bishop", "threat:knight"]
    assert coach.post(f"/api/coach/students/{s['id']}/focus", json={"pattern": "threat:queen"}).status_code == 400
    f = coach.post(f"/api/coach/students/{s['id']}/focus?lang=en",
                   json={"pattern": "threat:knight", "note": "Look at every knight move"}).json()["focus"]
    assert f["name"] == "A threat on the knight" and f["progress"] == {"n": 0, "right": 0}

    # the student's Today: the coach's pattern first, with the note and how it is going
    today = kid.get("/api/today/kid?lang=en").json()
    assert today["coach"]["coach"] == "Coach Dana" and today["coach"]["note"] == "Look at every knight move"
    drills = [i for i in today["items"] if i["kind"] == "drill"]
    assert drills[0]["pattern"] == "threat:knight"
    kid.post("/api/flash/kid/200002-15", json={"correct": True, "ms": 900})
    assert kid.get("/api/today/kid?lang=en").json()["coach"]["progress"] == {"n": 1, "right": 1}


def test_only_the_coach_sees_a_student_and_either_side_can_end_it(student_games):
    coach = signed_in("coach@example.com")
    coach.post("/api/coach/name", json={"name": "Coach Dana"})
    code = coach.post("/api/coach/invite").json()["code"]
    kid = TestClient(server.app)
    link = kid.post(f"/api/join/{code}", json={"username": "kid"}).json()["id"]

    other = signed_in("other@example.com")
    assert other.get(f"/api/coach/students/{link}").status_code == 404
    assert other.post(f"/api/coach/students/{link}/focus", json={"pattern": None}).status_code == 404
    assert coach.post(f"/api/join/{code}", json={"username": "kid"}).status_code == 400  # not your own invite

    assert kid.delete(f"/api/me/coaches/{link}").json() == {"left": True}
    assert coach.get("/api/coach").json()["students"] == []
    link = kid.post(f"/api/join/{code}", json={"username": "kid"}).json()["id"]
    assert coach.delete(f"/api/coach/students/{link}").json() == {"removed": True}
    assert kid.get("/api/me").json()["coaches"] == []


def test_deleting_an_account_ends_its_coaching(student_games):
    coach = signed_in("coach@example.com")
    coach.post("/api/coach/name", json={"name": "Coach Dana"})
    code = coach.post("/api/coach/invite").json()["code"]
    kid = TestClient(server.app)
    kid.post(f"/api/join/{code}", json={"username": "kid"})
    kid.delete("/api/me")
    assert coach.get("/api/coach").json()["students"] == []
    db = dbs.for_root(student_games)
    assert db.one("SELECT COUNT(*) AS n FROM coaching")["n"] == 0


def test_activity_counts_only_this_players_training():
    now = 100 * DAY + 3600
    answers = [{"id": "1-5", "correct": True, "ms": 900, "at": now - 60},
               {"id": "1-7", "correct": False, "ms": 900, "at": now - 3 * DAY},
               {"id": "9-5", "correct": True, "ms": 900, "at": now - 60}]  # another player's game
    a = coaching.activity(answers, [now - 9 * DAY], {"1"}, now=now)
    assert a["week"] == 2 and a["week_right"] == 1 and a["total"] == 3
    assert a["days"] == [False, False, False, True, False, False, True]


def test_a_student_who_signs_in_later_keeps_their_coach(student_games):
    coach = signed_in("coach@example.com")
    coach.post("/api/coach/name", json={"name": "Coach Dana"})
    code = coach.post("/api/coach/invite").json()["code"]
    signed_in("kid@example.com")  # the student's account from another device
    kid = TestClient(server.app)  # anonymous on this one, joins here
    kid.post(f"/api/join/{code}", json={"username": "kid"})
    link = kid.post("/api/auth/email", json={"email": "kid@example.com"}).json()["dev_link"]
    kid.get(link.replace("http://testserver", ""), follow_redirects=False)
    assert [c["name"] for c in kid.get("/api/me").json()["coaches"]] == ["Coach Dana"]
    assert len(coach.get("/api/coach").json()["students"]) == 1
