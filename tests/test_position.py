"""Trying moves on a review's board: the rules, from the server."""

from fastapi.testclient import TestClient

from coach import report, server
from coach import i18n

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def test_legal_moves_and_a_move():
    c = TestClient(server.app)
    r = c.get("/api/position", params={"fen": START}).json()
    assert sorted(r["legal"]["g1"]) == ["f3", "h3"] and r["san"] is None
    r = c.get("/api/position", params={"fen": START, "move": "e2e4"}).json()
    assert r["san"] == "e4" and r["fen"].split(" ")[1] == "b" and "e7" in r["legal"]


def test_a_pawn_on_the_last_rank_becomes_a_queen_and_bad_input_is_refused():
    c = TestClient(server.app)
    r = c.get("/api/position", params={"fen": "8/P7/8/8/8/8/8/k6K w - - 0 1", "move": "a7a8"}).json()
    assert r["san"].startswith("a8=Q")
    assert c.get("/api/position", params={"fen": START, "move": "e2e5"}).status_code == 400
    assert c.get("/api/position", params={"fen": "not a fen"}).status_code == 400


def test_a_moment_board_carries_what_the_try_needs():
    m = {"fen_before": START, "played": "e4", "best": "d4", "ply": 1, "severity": "mistake", "phase": "opening",
         "move_label": "1.", "tags": [], "clock_left_s": None,
         "win_prob_before": .5, "win_prob_after": .4, "best_line": ["d4"], "refutation": []}
    out = report.moment_html(m, None, True, i18n.get("en"))
    assert 'class="rboard try"' in out and 'data-best="d2d4"' in out and 'data-played="e2e4"' in out
    assert 'data-sq="e2"' in out and "Drag a piece" in out
