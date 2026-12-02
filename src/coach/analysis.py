"""Run the engine over every position of a game."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Protocol

import chess
import chess.engine
import chess.pgn

from .models import Eval, Ply

PV_LENGTH = 8
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def find_stockfish(explicit: str | None = None) -> str:
    """--stockfish, then STOCKFISH_PATH, then PATH, then a binary unpacked into bin/."""
    bundled = sorted((PROJECT_ROOT / "bin").glob("stockfish/stockfish*"))
    path = (
        explicit
        or os.environ.get("STOCKFISH_PATH")
        or shutil.which("stockfish")
        or (str(bundled[0]) if bundled else None)
    )
    if not path:
        raise FileNotFoundError("Stockfish not found. Pass --stockfish PATH or set STOCKFISH_PATH.")
    return path


class Engine(Protocol):
    """The subset of chess.engine.SimpleEngine we use (lets tests pass a fake)."""

    def analyse(
        self, board: chess.Board, limit: chess.engine.Limit, *, multipv: int = 1
    ) -> list[dict]: ...


def san_line(board: chess.Board, moves: list[chess.Move]) -> tuple[str, ...]:
    b = board.copy(stack=False)
    out = []
    for move in moves:
        if move not in b.legal_moves:
            break
        out.append(b.san(move))
        b.push(move)
    return tuple(out)


def evaluate(
    board: chess.Board,
    engine: Engine,
    limit: chess.engine.Limit,
    cache: dict[str, Eval],
) -> Eval:
    outcome = board.outcome()
    if outcome is not None:
        if outcome.winner is None:
            return Eval(terminal="draw")
        return Eval(terminal="white_won" if outcome.winner == chess.WHITE else "black_won")

    key = board.epd()  # ignores move counters, so transpositions share an entry
    if key in cache:
        return cache[key]

    # Two lines: the second best tells us whether the best move was the only good one.
    infos = engine.analyse(board, limit, multipv=2)
    best = infos[0]
    score = best["score"].white()
    alt = infos[1] if len(infos) > 1 else None
    alt_score = alt["score"].white() if alt else None
    ev = Eval(
        cp=score.score(),
        mate=score.mate(),
        best_line=san_line(board, best.get("pv", [])[:PV_LENGTH]),
        alt_cp=alt_score.score() if alt_score else None,
        alt_mate=alt_score.mate() if alt_score else None,
        alt_move=san_line(board, alt.get("pv", [])[:1])[0] if alt and alt.get("pv") else None,
    )
    cache[key] = ev
    return ev


def analyze_game(
    game: chess.pgn.Game,
    engine: Engine,
    depth: int = 14,
    cache: dict[str, Eval] | None = None,
    on_ply=None,
) -> list[Ply]:
    """Every ply with the evaluation before and after it.

    on_ply(done, total, eval_after), if given, is called as each position is
    evaluated (done=0 for the starting position), so a caller can show progress.
    """
    cache = {} if cache is None else cache
    limit = chess.engine.Limit(depth=depth)
    board = game.board()
    current = evaluate(board, engine, limit, cache)
    total = sum(1 for _ in game.mainline_moves())
    if on_ply:
        on_ply(0, total, current)

    plies = []
    for index, node in enumerate(game.mainline(), start=1):
        move = node.move
        color = board.turn
        san = board.san(move)
        fen_before = board.fen()
        board.push(move)
        after = evaluate(board, engine, limit, cache)
        plies.append(
            Ply(
                index=index,
                color=color,
                san=san,
                uci=move.uci(),
                fen_before=fen_before,
                clock_s=node.clock(),
                before=current,
                after=after,
            )
        )
        current = after
        if on_ply:
            on_ply(index, total, after)
    return plies
