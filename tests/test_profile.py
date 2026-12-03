import chess.engine

from coach import i18n, profile
from coach.review import lessons_pgn, review_pgn
from conftest import LEGAL_PGN, FakeEngine, board_after
from test_replay import FORK_PGN

Cp = chess.engine.Cp


def fork_engine():
    return FakeEngine({
        board_after(FORK_PGN, 9).epd(): (Cp(0), ["g8f6"]),
        board_after(FORK_PGN, 10).epd(): (Cp(250), ["c3d5"]),
    })


# ---------- lessons ----------

def test_a_review_names_the_lesson_behind_each_mistake():
    review = review_pgn(FORK_PGN, "roey", fork_engine())
    assert [x["category"] for x in review.lessons] == ["allowed:fork"]
    assert review.lessons[0]["played"] == "Qc7" and review.lessons[0]["killer"] == "Nd5"


def test_mate_is_its_own_lesson(legal_engine):
    assert lessons_pgn(LEGAL_PGN, "roey", legal_engine)["lessons"][0]["category"] == "allowed:mate"


# ---------- the profile ----------

def rec(game_id, end_time, *categories, outcome="loss", move=15, clock=None, tc="180"):
    lessons = [{"category": c, "move_number": move, "clock_left_s": clock, "fen_before": "8/8/8/8/8/8/8/8 w - - 0 1",
                "played": "Qc7", "best": "Nf6", "killer": "Nd5", "move_label": f"{move}..."} for c in categories]
    return {"game_id": game_id, "end_time": end_time, "outcome": outcome, "time_control": tc, "lessons": lessons}


def test_blind_spots_are_counted_per_game_and_ranked():
    records = [rec("100001", 10, "allowed:fork"), rec("100002", 9, "allowed:fork", "allowed:fork"),
               rec("100003", 8, "allowed:hanging"), rec("100004", 7, outcome="win")]
    p = profile.build(records, i18n.HE)
    assert p["games"] == 4 and p["mistakes"] == 4
    top = p["blind_spots"][0]
    assert top["category"] == "allowed:fork" and top["games"] == 2 and top["mistakes"] == 3 and top["last_seen"] == 0
    assert top["name"] == "אפשרת מזלג"
    assert p["focus"]["text"].startswith("לפני כל מסע: אילו לקיחות ושחים יש ליריב")
    assert p["record"] == {"win": 1, "draw": 0, "loss": 3}


def test_a_fading_blind_spot_is_called_improving():
    # Forks in the older half only.
    records = [rec(str(100000 + i), 100 - i, *(["allowed:fork"] if i >= 5 else [])) for i in range(10)]
    assert profile.build(records, i18n.EN)["blind_spots"][0]["trend"] == "better"
    records = [rec(str(100000 + i), 100 - i, *(["allowed:fork"] if i < 3 else [])) for i in range(10)]
    assert profile.build(records, i18n.EN)["blind_spots"][0]["trend"] == "worse"


def test_insights_say_when_and_whether_time_was_short():
    records = [rec(str(100000 + i), 100 - i, "allowed:fork", move=14, clock=150) for i in range(6)]
    texts = profile.build(records, i18n.EN)["insights"]
    assert texts == [
        "Most of your mistakes (100%) happen on moves 11–20.",
        "In 100% of them you had more than half your time left: it's not time pressure, it's what you check before moving.",
    ]


def test_memory_connects_this_game_to_the_ones_before():
    records = [rec("200000", 20, "allowed:fork"), rec("200001", 19), rec("200002", 18, "allowed:fork"), rec("200003", 17)]
    m = profile.build(records, i18n.HE, game_id="200000")["memory"]
    assert m["text"] == "זה קרה ב-2 מתוך 4 המשחקים האחרונים שלך. זו הנקודה העיוורת מספר 1 שלך."
    records = [rec("300000", 20, "allowed:check")] + [rec(str(300001 + i), 19 - i) for i in range(5)]
    assert profile.build(records, i18n.EN, game_id="300000")["memory"]["text"] == \
        "This one is new: it didn't come up in your previous 5 games."


def test_store_keeps_one_record_per_game(tmp_path):
    store = profile.ProfileStore(tmp_path, "RoeYeoR")
    store.save("123456789", profile.record(color="black", result="1-0", end_time=5, lessons=[]))
    store.save("123456790", profile.record(color="white", result="1-0", end_time=9, lessons=[]))
    assert [r["game_id"] for r in store.records()] == ["123456790", "123456789"]
    assert store.records()[1]["outcome"] == "loss" and store.has("123456789")


def test_a_trapped_piece_and_a_dropped_pawn_have_their_own_lesson():
    import chess
    from coach.lessons import pattern_of

    # The white knight went to c7 for the rook; ...Ra7 shuts it in (every escape square is covered).
    board = chess.Board("r4k2/2N2p2/2p5/8/8/8/8/7K b - - 0 1")
    assert pattern_of(board, board.parse_san("Ra7"), mated=False) == "trapped"
    board = chess.Board("4k3/8/8/4p3/5P2/8/8/4K3 b - - 0 1")
    assert pattern_of(board, board.parse_san("exf4"), mated=False) == "pawn"


def test_the_focus_skips_a_blind_spot_that_is_already_fading():
    records = [rec(str(100000 + i), 100 - i, *(["allowed:fork", "allowed:fork"] if i >= 5 else []), "allowed:hanging")
               for i in range(10)]
    p = profile.build(records, i18n.EN)
    assert p["blind_spots"][0]["category"] == "allowed:hanging"
    records = [rec(str(100000 + i), 100 - i, *(["allowed:fork"] * 3 if i >= 4 else []), *(["allowed:pawn"] if i % 3 == 0 else []))
               for i in range(10)]
    p = profile.build(records, i18n.EN)
    assert p["blind_spots"][0]["category"] == "allowed:fork" and p["blind_spots"][0]["trend"] == "better"
    assert p["focus"]["category"] == "allowed:pawn"


def test_briefing_gives_one_mission_and_a_warmup_from_your_own_game():
    import chess
    fen = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3").fen()
    records = [rec("500000", 9, "allowed:fork"), rec("500001", 8, "allowed:fork")]
    for r in records:
        r["lessons"][0].update(fen_before=fen, played="Nf6", killer="Ng5", best="Bc5")
    b = profile.briefing(records, i18n.EN, day=1)
    assert b["greeting"] == "New game, one mission. Just one:"
    assert b["mission"] == {"category": "allowed:fork", "title": "A game with no fork against you",
                            "how": i18n.EN.t("take.fork"), "why": "Because it happened in 2 of your last 2 games."}
    w = b["warmup"]
    assert w["answer"] == {"san": "Ng5", "from": "f3", "to": "g5"} and w["orientation"] == "black"
    assert w["fen"].split()[1] == "w" and w["source"] == "From your last game"
    assert b["games"] == 2 and b["spots"] == [{"category": "allowed:fork", "name": i18n.EN.t("cat.allowed:fork"), "games": 2, "trend": None}]
    assert profile.briefing([], i18n.EN) is None


def test_the_game_after_the_briefing_says_whether_the_mission_held():
    records = [rec("600000", 9, "allowed:hanging", move=17), rec("600001", 8, "allowed:fork")]
    assert profile.mission_result(records, "600000", "allowed:fork", i18n.HE)["done"] is True
    missed = profile.mission_result(records, "600000", "allowed:hanging", i18n.EN)
    assert missed["done"] is False and missed["text"] == "Not this time: it happened again on move 17. Keep at it."
    assert profile.mission_result(records, "600000", "nonsense", i18n.EN) is None


def test_move_label_and_game_ref_name_the_moment():
    from coach.profile import game_ref, move_label
    assert move_label(23) == "12." and move_label(24) == "12..." and move_label(1) == "1."
    ref = game_ref({"game_id": "123456", "opponent": "opp", "outcome": "loss", "color": "black", "end_time": 5, "time_class": "blitz"}, 24)
    assert ref == {"game_id": "123456", "ply": 24, "opponent": "opp", "move": "12...", "outcome": "loss", "color": "black", "end_time": 5, "time_class": "blitz"}


def test_recurring_links_the_same_mistake_across_games():
    from coach.profile import recurring
    fork = lambda ply: {"category": "allowed:fork", "ply": ply}  # noqa: E731
    records = [
        {"game_id": "300", "opponent": "c", "lessons": [fork(9)]},
        {"game_id": "200", "opponent": "b", "lessons": [fork(15), {"category": "allowed:other", "ply": 20}]},
        {"game_id": "100", "opponent": "a", "lessons": [{"category": "allowed:other", "ply": 4}, fork(30)]},
    ]
    r = recurring(records, "200")
    assert list(r) == [15]  # "other" links nothing
    assert [(g["game_id"], g["ply"], g["opponent"]) for g in r[15]["games"]] == [("300", 9, "c"), ("100", 30, "a")]
    assert recurring(records, "999") == {}
