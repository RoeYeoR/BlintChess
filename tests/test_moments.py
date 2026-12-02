import chess.engine

from coach.review import review_pgn
from conftest import LEGAL_PGN, FakeEngine, board_after

Cp, Mate = chess.engine.Cp, chess.engine.Mate


def test_punishing_the_opponents_blunder_is_a_highlight(legal_engine):
    review = review_pgn(LEGAL_PGN, "opp", legal_engine)  # White this time
    assert [(h.played, h.kind) for h in review.highlights] == [("Bxf7+", "punished")]
    h = review.highlights[0]
    assert h.move_label == "6."
    assert h.score > 0.3
    assert h.best_line[0] == "Bxf7+"


def test_blunders_have_no_highlights_for_the_loser(legal_engine):
    assert review_pgn(LEGAL_PGN, "roey", legal_engine).highlights == []


def test_plain_mistake_is_not_a_missed_chance(legal_engine):
    moment = review_pgn(LEGAL_PGN, "roey", legal_engine).moments[0]
    assert moment.kind == "mistake"
    assert moment.opponent_gain == 0.0


MISSED_PGN = """[White "roey"]
[Black "opp"]
[Result "*"]

1. e4 e5 2. Nf3 d6 3. Bc4 Bg4 4. Nc3 g6 5. Nxe5 Bxd1 6. Kxd1 *
"""


def test_not_punishing_a_blunder_is_a_missed_chance():
    engine = FakeEngine(
        {
            board_after(MISSED_PGN, 9).epd(): (Cp(150), ["d6e5", "d1g4"]),
            board_after(MISSED_PGN, 10).epd(): (Mate(2), ["c4f7", "e8e7", "c3d5"]),
            board_after(MISSED_PGN, 11).epd(): (Cp(-450), ["d6e5"]),
        }
    )
    review = review_pgn(MISSED_PGN, "roey", engine)
    moment = next(m for m in review.moments if m.played == "Kxd1")
    assert moment.kind == "missed_chance"
    assert moment.best == "Bxf7+"
    assert moment.opponent_gain > 0.3


def test_finding_the_only_good_move_is_a_highlight():
    # After 4...g6 the position is level, and only 5.Nxe5 keeps it that way.
    engine = FakeEngine(
        {
            board_after(MISSED_PGN, 7).epd(): (Cp(0), ["b8c6"]),
            board_after(MISSED_PGN, 8).epd(): (Cp(0), ["f3e5"], Cp(-300), ["d2d3"]),
            board_after(MISSED_PGN, 9).epd(): (Cp(0), ["d6e5"]),
        }
    )
    review = review_pgn(MISSED_PGN, "roey", engine)
    only = [h for h in review.highlights if h.kind == "only_move"]
    assert [(h.played, h.alternative) for h in only] == [("Nxe5", "d3")]
    assert only[0].score >= 0.15


def test_recaptures_are_not_praised():
    # 1.e4 d5 2.exd5 Qxd5: the recapture is the only good move but too obvious to praise.
    pgn = '[White "opp"]\n[Black "roey"]\n[Result "*"]\n\n1. e4 d5 2. exd5 Qxd5 *\n'
    engine = FakeEngine({board_after(pgn, 3).epd(): (Cp(0), ["d8d5"], Cp(-300), ["g8f6"])})
    assert review_pgn(pgn, "roey", engine).highlights == []
