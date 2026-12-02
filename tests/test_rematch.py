import chess
import pytest

from coach import rematch
from coach.analysis import find_stockfish


def test_strength_follows_the_players_rating():
    assert rematch.strength(1800) == {"UCI_LimitStrength": True, "UCI_Elo": 1800, "Skill Level": 20}
    weak = rematch.strength(900)
    assert weak["UCI_LimitStrength"] is False and 0 <= weak["Skill Level"] < 10
    assert rematch.strength(None)["UCI_Elo"] == 1500


@pytest.fixture(scope="module")
def engines():
    try:
        path = find_stockfish()
    except FileNotFoundError:
        pytest.skip("Stockfish is not installed")
    e = rematch.Engines(path)
    yield e
    for engine in (e.judge, e.opponent):
        if engine:
            engine.quit()


FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3"  # Black to move


def test_the_start_offers_the_legal_moves(engines):
    r = rematch.play(engines, FEN, [])
    assert r["reply"] is None and r["judged"] is None and not r["over"]
    assert set(r["legal"]["g8"]) == {"f6", "h6", "e7"}


def test_a_blunder_is_judged_and_the_engine_replies(engines):
    # Any move by Black gets a verdict, and White answers it.
    r = rematch.play(engines, FEN, ["g8f6"], rating=1500)
    assert r["judged"]["move"]["san"] == "Nf6" and r["reply"] is not None
    board = chess.Board(FEN)
    for uci in r["moves"]:
        board.push_uci(uci)
    assert board.turn == chess.BLACK and r["fen"] == board.fen() and r["legal"]


def test_illegal_moves_are_refused(engines):
    with pytest.raises(ValueError):
        rematch.play(engines, FEN, ["e1g1"])
