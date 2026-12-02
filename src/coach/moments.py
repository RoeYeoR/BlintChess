"""Pick the few moves that actually decided the game, good and bad."""

from __future__ import annotations

import chess

from .models import CriticalMoment, Highlight, Ply
from .tags import game_phase, tag_ply
from .winprob import win_prob

# Win-probability drop (0..1 scale). Same thresholds Lichess uses for ?!, ? and ??.
SEVERITIES = (("blunder", 0.15), ("mistake", 0.10), ("inaccuracy", 0.05))
_SEVERITY_ORDER = [name for name, _ in SEVERITIES]

# The opponent's move handed the player at least this much win probability.
OPPORTUNITY = 0.10
# A move "kept" an advantage if it gave back no more than this.
KEPT = 0.03
# Found the only move: the engine's second choice would have cost at least this much.
ONLY_MOVE_GAP = 0.15


def severity(drop: float) -> str | None:
    for name, threshold in SEVERITIES:
        if drop >= threshold:
            return name
    return None


def _strip(san: str) -> str:
    return san.rstrip("+#!?")


def opponent_gain(plies: list[Ply], i: int, color: chess.Color) -> float:
    """How much the opponent's move right before plies[i] raised the player's win chance."""
    if i == 0 or plies[i - 1].color == color:
        return 0.0
    prev = plies[i - 1]
    return win_prob(prev.after, color) - win_prob(prev.before, color)


def find_critical_moments(
    plies: list[Ply],
    color: chess.Color,
    *,
    limit: int = 3,
    min_severity: str = "mistake",
    base_time_s: int | None = None,
) -> list[CriticalMoment]:
    allowed = _SEVERITY_ORDER[: _SEVERITY_ORDER.index(min_severity) + 1]
    candidates = []
    for i, ply in enumerate(plies):
        if ply.color != color:
            continue
        best = ply.before.best_line[0] if ply.before.best_line else None
        if best == ply.san:
            continue
        before = win_prob(ply.before, color)
        after = win_prob(ply.after, color)
        drop = before - after
        sev = severity(drop)
        if sev not in allowed:
            continue
        gain = opponent_gain(plies, i, color)
        # The opponent had just opened a door and this move closed most of it.
        missed = gain >= OPPORTUNITY and drop >= gain / 2
        candidates.append(
            CriticalMoment(
                ply=ply.index,
                kind="missed_chance" if missed else "mistake",
                move_label=ply.move_label,
                played=ply.san,
                best=best,
                best_line=list(ply.before.best_line),
                refutation=list(ply.after.best_line),
                win_prob_before=round(before, 3),
                win_prob_after=round(after, 3),
                drop=round(drop, 3),
                severity=sev,
                phase=game_phase(chess.Board(ply.fen_before)),
                tags=tag_ply(ply, base_time_s),
                clock_left_s=ply.clock_s,
                fen_before=ply.fen_before,
                opponent_gain=round(max(gain, 0.0), 3),
            )
        )

    top = sorted(candidates, key=lambda m: m.drop, reverse=True)[:limit]
    return sorted(top, key=lambda m: m.ply)


def _is_recapture(plies: list[Ply], i: int, board: chess.Board, move: chess.Move) -> bool:
    """Taking back on the square where the opponent just captured: correct, but not worth praise."""
    if i == 0 or not board.is_capture(move):
        return False
    prev = plies[i - 1]
    prev_board = chess.Board(prev.fen_before)
    prev_move = chess.Move.from_uci(prev.uci)
    return prev_board.is_capture(prev_move) and prev_move.to_square == move.to_square


def find_highlights(plies: list[Ply], color: chess.Color, *, limit: int = 2) -> list[Highlight]:
    """Moves to praise: punishing an opponent's mistake, or finding the only good move."""
    candidates = []
    for i, ply in enumerate(plies):
        if ply.color != color:
            continue
        before = win_prob(ply.before, color)
        after = win_prob(ply.after, color)
        drop = before - after
        board = chess.Board(ply.fen_before)
        move = board.parse_san(ply.san)
        if board.legal_moves.count() == 1:
            continue

        gain = opponent_gain(plies, i, color)
        best = ply.before.best_line[0] if ply.before.best_line else None
        alt = ply.before.alternative()
        alt_gap = before - win_prob(alt, color) if alt else 0.0
        is_best = best is not None and _strip(best) == _strip(ply.san)

        # Punished: the opponent handed over a real advantage and this move kept most of it.
        if gain >= OPPORTUNITY and after >= 0.5 and drop <= gain / 3:
            kind, score = "punished", gain - max(drop, 0.0)
        # Only move: the best move, when the engine's second choice was much worse.
        # A recapture is usually obvious, so it doesn't count.
        elif (
            is_best
            and drop <= KEPT
            and alt_gap >= ONLY_MOVE_GAP
            and 0.2 <= before <= 0.98
            and not _is_recapture(plies, i, board, move)
        ):
            kind, score = "only_move", alt_gap
        else:
            continue

        candidates.append(
            Highlight(
                ply=ply.index,
                kind=kind,
                move_label=ply.move_label,
                played=ply.san,
                best_line=list(ply.before.best_line) if is_best else [ply.san, *ply.after.best_line],
                alternative=ply.before.alt_move if kind == "only_move" else None,
                win_prob_before=round(before, 3),
                win_prob_after=round(after, 3),
                score=round(score, 3),
                phase=game_phase(board),
                clock_left_s=ply.clock_s,
                fen_before=ply.fen_before,
            )
        )

    top = sorted(candidates, key=lambda h: h.score, reverse=True)[:limit]
    return sorted(top, key=lambda h: h.ply)
