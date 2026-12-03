from coach import i18n, profile
from coach.puzzles import DAY, PuzzleBook, puzzle_from

FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3"  # Black to move


def lesson(category, ply=6, unique=True, played="Nf6", killer="Ng5", best="Bc5"):
    return {"category": category, "ply": ply, "move_number": 3, "fen_before": FEN, "played": played,
            "killer": killer, "best": best, "unique": unique, "clock_left_s": None}


def book(tmp_path, *lessons_per_game):
    store = profile.ProfileStore(tmp_path, "roey")
    for i, lessons in enumerate(lessons_per_game):
        store.save(str(700000 + i), profile.record(color="black", result="1-0", end_time=1000 - i, lessons=list(lessons)))
    return PuzzleBook(tmp_path, "roey")


def test_an_allowed_mistake_asks_for_the_opponents_punishment():
    p = puzzle_from({"game_id": "700000", "end_time": 0}, lesson("allowed:fork"), i18n.EN, now=2 * DAY + 5)
    assert p["id"] == "700000-6" and p["kind"] == "theirs" and p["orientation"] == "black"
    assert p["fen"].split()[1] == "w"  # after the player's Nf6, the opponent moves
    assert p["answer"] == {"san": "Ng5", "from": "f3", "to": "g5", "promotion": None}
    assert p["prompt"] == "You played Nf6 here. Now you're the opponent: how do you punish it?"
    # The hint is worked out from the answer on the board: Ng5 is quiet, and the f7 pawn it hits is defended
    # by the king, so it is not called an attack.
    assert p["hint"] == "Not a check and not a capture: look for a quiet move with the knight."
    assert p["source"] == "From your game 2 days ago"


def test_a_missed_move_asks_for_the_move_that_held():
    p = puzzle_from({"game_id": "700000", "end_time": 0}, lesson("missed:forcing"), i18n.HE, now=10)
    assert p["kind"] == "mine" and p["answer"]["san"] == "Bc5" and p["prompt"] == "מה היית משחק כאן?"


def test_a_position_with_two_good_answers_is_not_a_puzzle():
    assert puzzle_from({"game_id": "700000"}, lesson("allowed:fork", unique=False), i18n.EN, now=0) is None


def test_spaced_repetition_moves_puzzles_through_the_boxes(tmp_path):
    b = book(tmp_path, [lesson("allowed:fork", ply=6)], [lesson("missed:quiet", ply=8)])
    today = b.due(i18n.EN, now=5000)
    assert today["due"] == 2 and today["total"] == 2 and today["puzzles"][0]["id"] == "700000-6"  # newest game first

    r = b.answer("700000-6", True, i18n.EN, now=5000)
    assert r["box"] == 1 and r["text"] == "This puzzle comes back tomorrow."
    assert [p["id"] for p in b.due(i18n.EN, now=5000)["puzzles"]] == ["700001-8"]
    assert [p["id"] for p in b.due(i18n.EN, now=5000 + DAY)["puzzles"]][0] == "700000-6"  # back after a day, first in line

    r = b.answer("700000-6", True, i18n.HE, now=5000 + DAY)
    assert r["box"] == 2 and r["text"] == "הפאזל יחזור אליך בעוד 3 ימים."
    assert b.answer("700000-6", False, i18n.EN, now=5000 + DAY)["box"] == 1  # a miss starts over


def test_five_right_answers_and_it_is_learned(tmp_path):
    b = book(tmp_path, [lesson("allowed:fork")])
    for _ in range(4):
        b.answer("700000-6", True, i18n.EN, now=0)
    last = b.answer("700000-6", True, i18n.EN, now=0)
    assert last["learned"] and last["text"] == "Learned! This puzzle leaves the rotation."
    state = b.due(i18n.EN, now=10 ** 10)
    assert state["due"] == 0 and state["learned"] == 1


def test_a_puzzle_knows_what_happened_last_time(tmp_path):
    b = book(tmp_path, [lesson("allowed:fork", ply=6)])
    first = b.due(i18n.EN, now=5000)["puzzles"][0]
    assert first["last"] is None and first["game"]["game_id"] == "700000" and first["game"]["ply"] == 6
    b.answer("700000-6", False, i18n.EN, now=5000)
    again = b.due(i18n.EN, now=5000 + DAY)["puzzles"][0]
    assert again["last"] == {"at": 5000, "correct": False}


def test_a_puzzle_carries_its_legal_moves_for_dragging():
    from coach.moves import legal_map
    p = puzzle_from({"game_id": "700000", "end_time": 0}, lesson("missed:quiet"), i18n.EN, now=0)
    assert p["legal"] == legal_map(FEN) and "c5" in p["legal"]["f8"]  # the answer, Bc5, can be dragged
    m = legal_map("8/P7/8/8/8/8/8/k6K w - - 0 1")
    assert m["a7"] == ["a8"]  # four promotions, one target
    assert legal_map(None) == {}
