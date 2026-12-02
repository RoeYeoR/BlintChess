import pytest

from coach.review import parse_time_control, review_pgn
from conftest import LEGAL_PGN


def test_finds_the_decisive_blunder(legal_engine):
    review = review_pgn(LEGAL_PGN, "Roey", legal_engine)

    assert review.player_color == "black"
    assert [m.played for m in review.moments] == ["Bxd1"]
    m = review.moments[0]
    assert m.move_label == "5..."
    assert m.severity == "blunder"
    assert m.win_prob_after == 0.0
    assert m.best == "dxe5"
    assert m.best_line == ["dxe5", "Qxg4"]
    assert m.refutation == ["Bxf7+", "Ke7", "Nd5#"]
    assert m.phase == "opening"
    assert {"greedy_capture", "allowed_mate"} <= set(m.tags)


def test_lower_threshold_also_reports_the_root_cause(legal_engine):
    review = review_pgn(LEGAL_PGN, "roey", legal_engine, min_severity="inaccuracy")
    assert [(m.played, m.severity) for m in review.moments] == [
        ("g6", "inaccuracy"),
        ("Bxd1", "blunder"),
    ]
    assert review.moments[0].best == "Nc6"


def test_win_prob_curve_covers_every_position(legal_engine):
    review = review_pgn(LEGAL_PGN, "roey", legal_engine)
    assert len(review.win_probs) == 14  # start + 13 plies
    assert review.win_probs[-1] == 0.0  # checkmated


def test_engine_is_not_called_on_the_final_mate(legal_engine):
    import io
    import chess.pgn
    from coach.analysis import analyze_game

    analyze_game(chess.pgn.read_game(io.StringIO(LEGAL_PGN)), legal_engine)
    assert legal_engine.calls == 13  # start + 12 non-terminal positions; the mate needs no engine


def test_rejects_a_player_who_is_not_in_the_game(legal_engine):
    with pytest.raises(ValueError):
        review_pgn(LEGAL_PGN, "someone_else", legal_engine)


@pytest.mark.parametrize(
    "tc,expected", [("180+2", 180), ("600", 600), ("1/86400", None), (None, None), ("-", None)]
)
def test_parse_time_control(tc, expected):
    assert parse_time_control(tc) == expected


def test_review_carries_every_move_and_position(legal_engine):
    review = review_pgn(LEGAL_PGN, "roey", legal_engine)
    assert review.sans[:2] == ["e4", "e5"] and review.sans[-1] == "Nd5#"
    assert len(review.positions) == len(review.sans) + 1
    assert review.positions[0] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"


def test_progress_is_reported_ply_by_ply(legal_engine):
    seen = []
    review_pgn(LEGAL_PGN, "roey", legal_engine, progress=lambda done, total, win: seen.append((done, total, win)))
    assert [d for d, _, _ in seen] == list(range(14))  # the start, then each of the 13 plies
    assert all(t == 13 for _, t, _ in seen)
    assert seen[-1][2] == 0.0  # checkmated: no chance left
