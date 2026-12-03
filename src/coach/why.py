"""Why a move is good: what it does now, and where the engine's line pays off.

describe_move names what a move does on the spot (takes, checks, forks,
threatens...). Often the point comes a few moves later: after the trades,
a rook lands on the seventh and forks two pieces. So this follows the
engine's best line from the move and stops at the first move of ours that
does something decisive (a mate, a fork, a pin or skewer, a discovered
attack, a promotion, or winning a piece), and says it in words.
If nothing like that comes, it says how much material the line wins.
"""

from __future__ import annotations

import chess

from . import i18n
from .motifs import _Probe, describe_move
from .tags import VALUES

LINE_PLIES = 7  # how far into the engine's line to look for the payoff
STRONG = {"mate", "double_check", "fork", "pin", "skewer", "discovered_attack", "promotion"}


def _material(board: chess.Board, color: chess.Color) -> int:
    return sum(VALUES[p.piece_type] for p in board.piece_map().values() if p.color == color)


def _decisive(board: chess.Board, move: chess.Move, motifs: list[str], threat: str | None = None) -> bool:
    if STRONG & set(motifs) or (threat or "").endswith("#"):  # a mate threat is the point of a line
        return True
    taken = board.piece_at(move.to_square)
    return bool(taken and VALUES[taken.piece_type] >= 3)


def _rest(idea_text: str, san: str) -> str:
    """'Rc7: attacks ... at once.' -> 'attacks ... at once'."""
    text = idea_text[len(san) + 1:] if idea_text.startswith(f"{san}:") else idea_text
    return text.strip().rstrip(".")


def explain(fen: str, san: str, probe: _Probe, L: i18n.Lang = i18n.DEFAULT) -> dict:
    """{"now": what the move does, "later": where the line pays off (or None), "line": the moves looked at}."""
    board = chess.Board(fen)
    me = board.turn
    move = board.parse_san(san)  # ValueError for an illegal move
    after = board.copy(stack=False)
    after.push(move)
    _, _, reply_line = probe.best(after)
    line = [move, *reply_line][:LINE_PLIES]

    sans, b = [], board.copy(stack=False)
    for m in line:
        sans.append(b.san(m))
        b.push(m)
    idea = describe_move(board, san, probe, pv=sans, lang=L)

    later = None
    b = after.copy(stack=False)
    for i, m in enumerate(line[1:], start=1):
        if b.turn == me:
            s = b.san(m)
            step = describe_move(b, s, probe, pv=sans[i:], lang=L)
            if _decisive(b, m, step.motifs, step.threat):
                later = L.t("why.later", line=" ".join(sans[:i]), san=s, rest=_rest(step.text, s))
                break
        b.push(m)

    if later is None:
        gained = (_material(b, me) - _material(b, not me)) - (_material(board, me) - _material(board, not me))
        if gained >= 2:
            later = L.n("why.gain", gained, line=" ".join(sans))
    return {"now": idea.text, "later": later, "line": sans}
