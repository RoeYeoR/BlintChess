"""What each mistake teaches, as a category the coach can count across games.

A "lesson" is one critical moment reduced to the habit behind it:

    allowed:<pattern>   the opponent's reply is what hurt, and its pattern is
                        mate, fork, hanging (a piece left to be taken), check,
                        quiet (a quiet move that exposes a piece), trapped (a
                        piece with nowhere to go), threat (one piece attacked),
                        pawn (a pawn lost) or other (a positional move)
    missed:<forcing|quiet>  the position was lost whatever the opponent did:
                        the player had a move that held, forcing or quiet

All of it is read off the board and the engine's lines; nothing is guessed.
Counting these across games is the player's blind-spot profile (profile.py).
"""

from __future__ import annotations

import chess

from .clock import speed
from .models import CriticalMoment, Eval, GameReview, Ply
from .motifs import _Probe, moment_kind
from .tags import VALUES
from .winprob import win_prob

ONLY_ANSWER_GAP = 0.15  # the engine's second choice must be this much worse for a puzzle to have one answer

PATTERNS = ("mate", "fork", "hanging", "check", "quiet", "trapped", "threat", "pawn", "other")
CATEGORIES = tuple(f"allowed:{p}" for p in PATTERNS) + ("missed:forcing", "missed:quiet")


def _targets(board: chess.Board, move: chess.Move) -> list[chess.Square]:
    """The player's pieces (minor or better, or the king) that `move` attacks once played."""
    after = board.copy(stack=False)
    after.push(move)
    victim = after.turn
    return [
        s
        for s in after.attacks(move.to_square)
        if after.piece_at(s) and after.piece_at(s).color == victim
        and (after.piece_at(s).piece_type == chess.KING or VALUES[after.piece_at(s).piece_type] >= 3)
    ]


def _newly_hanging(board: chess.Board, move: chess.Move) -> list[chess.Square]:
    """The player's pieces that `move` leaves attacked (by pieces that can really take) and undefended."""
    victim = not board.turn

    def hanging(b: chess.Board) -> set[chess.Square]:
        out = set()
        for s, p in b.piece_map().items():
            if p.color != victim or VALUES[p.piece_type] < 3:
                continue
            real = [a for a in b.attackers(not victim, s) if not b.is_pinned(not victim, a)]
            if real and not b.is_attacked_by(victim, s):
                out.add(s)
        return out

    after = board.copy(stack=False)
    after.push(move)
    return sorted(hanging(after) - hanging(board))


def _losing(board: chess.Board, square: chess.Square) -> bool:
    """The piece on `square` can be taken at a profit: by something cheaper, or for free."""
    piece = board.piece_at(square)
    attackers = [a for a in board.attackers(not piece.color, square) if not board.is_pinned(not piece.color, a)]
    if not attackers:
        return False
    cheapest = min(VALUES[board.piece_at(a).piece_type] or 100 for a in attackers)
    return cheapest < VALUES[piece.piece_type] or not board.is_attacked_by(piece.color, square)


def trapped_after(after: chess.Board, killer: chess.Move) -> list[chess.Square]:
    """The player's pieces that `killer` attacks at a profit and that have no safe square left."""
    board = after.copy(stack=False)
    board.push(killer)
    me = board.turn
    out = []
    for sq, piece in board.piece_map().items():
        if piece.color != me or piece.piece_type in (chess.KING, chess.PAWN) or not _losing(board, sq):
            continue
        safe = False
        for move in board.legal_moves:
            if move.from_square != sq:
                continue
            b = board.copy(stack=False)
            b.push(move)
            if not _losing(b, move.to_square):
                safe = True
                break
        if not safe:
            out.append(sq)
    return out


def threatens(after: chess.Board, killer: chess.Move) -> bool:
    """`killer` attacks one of the player's pieces, which it could then take at a profit."""
    board = after.copy(stack=False)
    board.push(killer)
    return any(board.piece_at(t).piece_type != chess.KING and _losing(board, t) for t in _targets(after, killer))


def pattern_of(after: chess.Board, killer: chess.Move, mated: bool) -> str:
    """The pattern of the opponent's punishing move, in the position after the player's mistake."""
    if mated:
        return "mate"
    if len(_targets(after, killer)) >= 2:
        return "fork"
    captured = after.piece_at(killer.to_square) if after.is_capture(killer) else None
    if captured is not None and VALUES[captured.piece_type] >= 3:
        return "hanging"
    if after.gives_check(killer):
        return "check"
    if trapped_after(after, killer):
        return "trapped"  # more telling than "exposed": it can't even run
    if _newly_hanging(after, killer):
        return "quiet"
    if threatens(after, killer):
        return "threat"
    if captured is not None and captured.piece_type == chess.PAWN:
        return "pawn"
    return "other"


def is_forcing(board: chess.Board, move: chess.Move) -> bool:
    """A check, a capture, or a move that attacks two pieces at once."""
    return board.gives_check(move) or board.is_capture(move) or len(_targets(board, move)) >= 2


def mated_after(ply: Ply, color: chess.Color) -> bool:
    """The engine sees a forced mate against the player after this move."""
    mate = ply.after.mate
    return mate is not None and (mate < 0 if color == chess.WHITE else mate > 0)


def _one_answer(ev: Eval, side: chess.Color) -> bool:
    """The best move in this position is clearly better than the second best, for `side` to move."""
    alt = ev.alternative()
    return alt is None or win_prob(ev, side) - win_prob(alt, side) >= ONLY_ANSWER_GAP


def lesson(m: CriticalMoment, ply: Ply, color: chess.Color, probe: _Probe | None) -> dict | None:
    """The category of one critical moment, with what is needed to show it again later."""
    before = chess.Board(m.fen_before)
    after = before.copy(stack=False)
    after.push_san(m.played)
    if m.kind == "missed_chance":
        kind = "missed"  # the opponent had just erred, and the player's move let it go
    elif not m.refutation:
        return None
    else:
        kind = moment_kind(m.fen_before, m.played, probe) if probe is not None and m.best else "allowed"
    if kind == "missed" and not m.best:
        return None
    if kind == "missed":
        best = before.parse_san(m.best)
        category = "missed:forcing" if is_forcing(before, best) else "missed:quiet"
    else:
        try:
            killer = after.parse_san(m.refutation[0])
        except ValueError:
            return None
        category = f"allowed:{pattern_of(after, killer, mated_after(ply, color))}"
    return {
        "category": category,
        "ply": m.ply,
        "move_number": (m.ply + 1) // 2,
        "move_label": m.move_label,
        "phase": m.phase,
        "played": m.played,
        "best": m.best,
        "killer": m.refutation[0] if m.refutation else None,
        "fen_before": m.fen_before,
        "drop": round(m.drop, 3),
        "severity": m.severity,
        "clock_left_s": m.clock_left_s,
        # As a puzzle later: the move to find (the opponent's punishment, or the player's missed move)
        # and whether it is the only good one, so a puzzle never rejects an equally good answer.
        "unique": _one_answer(ply.before, color) if kind == "missed" else _one_answer(ply.after, not color),
    }


def game_lessons(review: GameReview, plies: list[Ply], probe: _Probe | None, think: dict[int, float] | None = None) -> list[dict]:
    """One lesson per critical moment of the game, the costliest first, with the time spent on it."""
    color = chess.WHITE if review.player_color == "white" else chess.BLACK
    by_index = {p.index: p for p in plies}
    out = [x for x in (lesson(m, by_index[m.ply], color, probe) for m in review.moments) if x]
    for x in out:
        x["think_s"] = (think or {}).get(x["ply"])
        x["speed"] = speed(x["think_s"], review.clock, x["clock_left_s"])
    return sorted(out, key=lambda x: -x["drop"])
