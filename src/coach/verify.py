"""Check an LLM explanation against the engine before anyone sees it.

Two checks:
1. Every cited line replays legally with python-chess and is a prefix of a
   line Stockfish actually produced.
2. Moves mentioned in the free text follow the engine lines in order: a line
   is narrated from its first move, without skipping moves. Mentioning a
   move that exists somewhere in a line is not enough; "19.Bh6 ... gxh6"
   fails when the line is "19.Bh6 Bg6 20.d5 gxh6", because gxh6 is only
   possible after the bishop blocks the pin.

A failure here is a hallucination; the rate of failures is the headline eval metric.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import chess

from .claims import check_claims
from .models import CriticalMoment
from .schemas import Explanation

# A move token in free text: castling, piece moves, or captures. Bare squares
# ("the pawn on e5") are deliberately not treated as moves, so pawn pushes
# written without a capture go unchecked in prose (they are checked in lines).
_MOVE_RE = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?)"
    r"[+#]?[!?]*"
    r"(?![A-Za-z0-9])"
)


def normalize_san(san: str) -> str:
    return san.rstrip("+#!?")


def mentioned_moves(text: str) -> list[str]:
    return [m.group(1) for m in _MOVE_RE.finditer(text)]


_PAWN_PUSH = re.compile(r"^[a-h][1-8](?:=[QRBN])?$")


def check_prose_order(texts: list[str], lines: list[list[str]], label: str = "") -> list[str]:
    """Moves in `texts` must be narrated along `lines`, in order, from each line's start.

    A move is accepted when it is the next move of a line already being
    narrated, the first move of a line, or a move already narrated. Plain pawn
    pushes cannot be told apart from square names in prose ("the pawn on e5"),
    so they are never detected and may be skipped over.
    """
    lines = [[normalize_san(m) for m in line] for line in lines if line]
    progress = [0] * len(lines)

    def next_index(line: list[str], start: int, move: str) -> int | None:
        for j in range(start, len(line)):
            if line[j] == move:
                return j
            if not _PAWN_PUSH.match(line[j]):
                return None
        return None

    errors = []
    for text in texts:
        for san in mentioned_moves(text):
            move = normalize_san(san)
            ok = False
            for i, line in enumerate(lines):
                if move in line[: progress[i]]:
                    ok = True  # mentioned again
                    continue
                j = next_index(line, progress[i], move)
                if j is None and progress[i] > 0:
                    j = next_index(line, 0, move)  # starting the line over
                if j is not None:
                    progress[i] = j + 1
                    ok = True
            if ok:
                continue
            owner = next((line for line in lines if move in line), None)
            if owner:
                before = " ".join(owner[: owner.index(move)])
                errors.append(
                    f"{label}mentions {san!r} out of order: in the engine line it only comes after "
                    f"{before}. Narrate those moves first, or leave {san!r} out."
                )
            else:
                errors.append(f"{label}mentions {san!r}, which is not in any engine line")
    return errors


@dataclass
class Verification:
    errors: list[str] = field(default_factory=list)
    moves_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


def engine_lines(moment: CriticalMoment) -> dict[str, list[list[str]]]:
    """The lines the explanation may cite, keyed by starting position."""
    before = [moment.best_line, [moment.played, *moment.refutation]]
    return {
        "before_move": [[normalize_san(s) for s in line] for line in before if line],
        "after_move": [[normalize_san(s) for s in moment.refutation]] if moment.refutation else [],
    }


def _is_prefix(line: list[str], candidates: list[list[str]]) -> bool:
    return any(line == c[: len(line)] for c in candidates)


def verify(explanation: Explanation, moment: CriticalMoment) -> Verification:
    result = Verification()
    allowed = engine_lines(moment)

    for line in explanation.lines:
        board = chess.Board(moment.fen_before)
        if line.start == "after_move":
            board.push_san(moment.played)
        moves = [normalize_san(s) for s in line.moves]
        for san in moves:
            result.moves_checked += 1
            try:
                board.push_san(san)
            except ValueError:
                result.errors.append(f"illegal move {san!r} in line {' '.join(line.moves)} ({line.start})")
                break
        else:
            if not _is_prefix(moves, allowed[line.start]):
                result.errors.append(f"line {' '.join(line.moves)} ({line.start}) is not an engine line")

    prose = [explanation.headline, explanation.explanation, explanation.principle, explanation.question]
    narrated = [line for lines in allowed.values() for line in lines]
    result.moves_checked += sum(len(mentioned_moves(t)) for t in prose)
    result.errors += check_prose_order(prose, narrated)

    result.errors += check_claims(
        explanation.claims,
        fen=moment.fen_before,
        start_lines=[moment.best_line, [moment.played, *moment.refutation]],
        texts=prose,
    )

    if moment.best and normalize_san(moment.best) in {
        normalize_san(s) for s in mentioned_moves(explanation.question)
    }:
        result.errors.append(f"question gives away the best move {moment.best!r}")

    return result
