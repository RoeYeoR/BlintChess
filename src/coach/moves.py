"""Legal moves for the app's boards, so a piece can be dragged only where the rules allow.

The app has no chess library of its own: each puzzle and drill carries a map of its position's legal
moves, from-square -> to-squares (a promotion counts once)."""

from __future__ import annotations

import chess


def legal_map(position: str | chess.Board | None) -> dict[str, list[str]]:
    if position is None:
        return {}
    board = chess.Board(position) if isinstance(position, str) else position
    out: dict[str, list[str]] = {}
    for move in board.legal_moves:
        targets = out.setdefault(chess.square_name(move.from_square), [])
        to = chess.square_name(move.to_square)
        if to not in targets:
            targets.append(to)
    return out
