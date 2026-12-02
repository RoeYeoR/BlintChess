import chess
import pytest

from coach.models import Eval
from coach.moments import severity
from coach.winprob import win_prob, win_prob_white


def test_equal_position_is_even():
    assert win_prob_white(Eval(cp=0)) == pytest.approx(0.5)


def test_symmetric_between_colors():
    ev = Eval(cp=200)
    assert win_prob(ev, chess.WHITE) + win_prob(ev, chess.BLACK) == pytest.approx(1.0)
    assert win_prob(ev, chess.WHITE) > 0.6


def test_large_advantage_is_clamped_below_mate():
    assert win_prob_white(Eval(cp=5000)) < win_prob_white(Eval(mate=3)) == 1.0


def test_mate_and_terminal():
    assert win_prob_white(Eval(mate=-2)) == 0.0
    assert win_prob_white(Eval(terminal="black_won")) == 0.0
    assert win_prob_white(Eval(terminal="draw")) == 0.5


def test_same_cp_loss_matters_less_when_already_winning():
    decided = win_prob_white(Eval(cp=800)) - win_prob_white(Eval(cp=500))
    balanced = win_prob_white(Eval(cp=0)) - win_prob_white(Eval(cp=-300))
    assert balanced > 2 * decided


@pytest.mark.parametrize(
    "drop,expected",
    [(0.02, None), (0.06, "inaccuracy"), (0.12, "mistake"), (0.4, "blunder")],
)
def test_severity(drop, expected):
    assert severity(drop) == expected
