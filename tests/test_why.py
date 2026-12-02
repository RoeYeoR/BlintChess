import chess.engine
import pytest

from coach import i18n
from coach.analysis import find_stockfish
from coach.motifs import _Probe
from coach.why import explain


@pytest.fixture(scope="module")
def probe():
    try:
        path = find_stockfish()
    except FileNotFoundError:
        pytest.skip("Stockfish is not installed")
    engine = chess.engine.SimpleEngine.popen_uci(path)
    yield _Probe(engine, depth=12)
    engine.quit()


def test_the_point_of_a_queen_trade_comes_a_few_moves_later(probe):
    # After the queens come off, the rook lands on c7 and forks the bishop and the knight.
    w = explain("r3q1k1/1b1n2pp/p4r2/1p1p1p1Q/3Pp3/P3P2P/NP1N1PP1/2R2RK1 w - - 0 22", "Qxe8+", probe, i18n.EN)
    assert w["now"].startswith("Qxe8+: takes the queen on e8")
    assert w["later"].startswith("Then, after Qxe8+ Rxe8, Rc7 attacks the bishop on b7 and the knight on d7 at once")


def test_the_explanation_speaks_hebrew_too(probe):
    w = explain("rnbqk2r/ppp2ppp/8/4N3/8/8/PPP2PPP/RNBQKB1R w KQkq - 0 1", "Qxd8+", probe, i18n.HE)
    assert w["later"].startswith("ואז, אחרי Qxd8+ Kxd8, Nxf7+")
    assert "תוקף בבת אחת את המלך על d8 והצריח על h8" in w["later"]
