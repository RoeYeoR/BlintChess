"""Win probability from engine evaluations.

Critical moments are measured as drops in win probability rather than in
centipawns: going from +8 to +5 changes nothing, going from 0 to -3 decides
the game. The curve is the one Lichess uses for its move annotations.
"""

import math

import chess

from .models import Eval

_LICHESS_K = 0.00368208
_CP_CLAMP = 1000


def win_prob_white(ev: Eval) -> float:
    if ev.terminal == "white_won":
        return 1.0
    if ev.terminal == "black_won":
        return 0.0
    if ev.terminal == "draw":
        return 0.5
    if ev.mate is not None:
        return 1.0 if ev.mate > 0 else 0.0
    cp = max(-_CP_CLAMP, min(_CP_CLAMP, ev.cp or 0))
    return 1 / (1 + math.exp(-_LICHESS_K * cp))


def win_prob(ev: Eval, color: chess.Color) -> float:
    p = win_prob_white(ev)
    return p if color == chess.WHITE else 1 - p
