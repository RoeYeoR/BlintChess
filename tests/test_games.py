from coach import games, i18n

ME = "Roey"


def game(n, *, white="roey", black="opp", wres="win", bres="checkmated", end=None):
    return {"url": f"https://www.chess.com/game/live/{n}", "end_time": end or n, "time_class": "blitz", "time_control": "180",
            "white": {"username": white, "rating": 1200, "result": wres}, "black": {"username": black, "rating": 1250, "result": bres}}


def test_summary_from_the_players_side():
    row = games.summary(game(100001, white="opp", black="ROEY", wres="win", bres="resigned"), ME)
    assert row["color"] == "black" and row["outcome"] == "loss" and row["how"] == "resigned"
    assert row["opponent"] == "opp" and row["rating"] == 1250 and row["id"] == "100001"
    assert games.summary(game(100002, wres="stalemate", bres="stalemate"), ME)["outcome"] == "draw"
    assert games.summary(game(100003, wres="win", bres="timeout"), ME)["how"] == "timeout"  # how the win came
    assert games.summary(game(100004, white="a", black="b"), ME) is None


def test_listing_states_and_counts_newest_first():
    rows = games.listing(
        [game(100001), game(100003), game(100002)], ME,
        analysed={"100002": {"lessons": [{"severity": "blunder"}, {"severity": "mistake"}]}, "100003": {"lessons": []}},
        reviewed={"100003"})
    assert [(r["id"], r["state"]) for r in rows] == [("100003", "reviewed"), ("100002", "analysed"), ("100001", "pending")]
    assert rows[1]["mistakes"] == 2 and rows[1]["blunders"] == 1 and rows[0]["mistakes"] == 0
    assert "mistakes" not in rows[2]


def lesson(ply, drop, fen="r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"):
    return {"category": "missed:quiet", "ply": ply, "move_label": f"{ply}.", "played": "a3", "best": "Bb5",
            "fen_before": fen, "drop": drop, "unique": True}


def test_spotlight_is_the_costliest_mistake_of_the_newest_game_with_one():
    records = [
        {"game_id": "300", "end_time": 30, "lessons": []},  # newest, clean: skipped
        {"game_id": "200", "end_time": 20, "outcome": "loss", "lessons": [lesson(5, 0.1), lesson(7, 0.4)]},
        {"game_id": "100", "end_time": 10, "lessons": [lesson(9, 0.9)]},
    ]
    s = games.spotlight(records, i18n.get("en"), now=40)
    assert s["game"]["move"] == "4." and s["game"]["game_id"] == "200"
    assert s["game_id"] == "200" and s["id"] == "200-7" and s["played"] == "a3" and s["answer"]["san"] == "Bb5"
    assert games.spotlight([], i18n.get("en"), now=0) is None
