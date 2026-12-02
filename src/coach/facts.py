"""Plain-language facts about a position, computed with python-chess.

Language models are unreliable at reading a board: they miss pins, invent
captures, and misjudge what is defended. So the model never reads the board
itself. It gets these facts, computed exactly, and is told to base every
claim about the position on them.
"""

from __future__ import annotations

import chess

from .tags import VALUES

PIECE_NAMES = {
    chess.PAWN: "pawn",
    chess.KNIGHT: "knight",
    chess.BISHOP: "bishop",
    chess.ROOK: "rook",
    chess.QUEEN: "queen",
    chess.KING: "king",
}


def piece_on(board: chess.Board, square: chess.Square) -> str:
    piece = board.piece_at(square)
    color = "white" if piece.color == chess.WHITE else "black"
    return f"{color} {PIECE_NAMES[piece.piece_type]} on {chess.square_name(square)}"


def pins(board: chess.Board) -> list[str]:
    """Pieces that cannot leave a line because their king is behind them."""
    facts = []
    for square, piece in board.piece_map().items():
        if piece.piece_type == chess.KING or not board.is_pinned(piece.color, square):
            continue
        ray = board.pin(piece.color, square)
        pinner = next(
            (s for s in ray if board.piece_at(s) and board.piece_at(s).color != piece.color),
            None,
        )
        by = f" by the {piece_on(board, pinner)}" if pinner is not None else ""
        facts.append(f"The {piece_on(board, square)} is pinned to its king{by}; it cannot move off that line.")
    return facts


def real_attackers(board: chess.Board, color: chess.Color, square: chess.Square) -> list[chess.Square]:
    """Pieces of `color` attacking `square`, leaving out pinned ones (they cannot take)."""
    return [a for a in board.attackers(color, square) if not board.is_pinned(color, a)]


def hanging(board: chess.Board, color: chess.Color) -> list[str]:
    """Pieces of `color` (minor piece or better) that are attacked and not defended."""
    facts = []
    for square, piece in board.piece_map().items():
        if piece.color != color or VALUES[piece.piece_type] < 3:
            continue
        if real_attackers(board, not color, square) and not board.is_attacked_by(color, square):
            facts.append(f"The {piece_on(board, square)} is attacked and undefended.")
    return facts


def move_facts(board: chess.Board, san: str) -> list[str]:
    """What a move does, and what the opponent can and cannot do about it right away."""
    move = board.parse_san(san)
    facts = []
    if board.is_capture(move):
        captured = (
            move.to_square + (-8 if board.turn == chess.WHITE else 8)
            if board.is_en_passant(move)
            else move.to_square
        )
        facts.append(f"{san} captures the {piece_on(board, captured)}.")

    after = board.copy(stack=False)
    after.push(move)
    to = move.to_square
    mover = piece_on(after, to)
    if after.is_check():
        facts.append(f"{san} gives check.")

    targets = [
        piece_on(after, s)
        for s in after.attacks(to)
        if after.piece_at(s)
        and after.piece_at(s).color == after.turn
        and after.piece_at(s).piece_type != chess.PAWN
    ]
    if targets:
        facts.append(f"After {san}, the {mover} attacks: {', '.join(targets)}.")

    replies = {m.from_square for m in after.legal_moves if m.to_square == to}
    attackers = list(after.attackers(after.turn, to))
    for a in attackers:
        if a in replies:
            facts.append(f"After {san}, the {piece_on(after, a)} can capture on {chess.square_name(to)} immediately.")
        elif after.is_pinned(after.turn, a):
            facts.append(
                f"After {san}, the {piece_on(after, a)} attacks {chess.square_name(to)} "
                f"but cannot capture there right now, because it is pinned."
            )
        else:
            reason = "because it has to deal with the check" if after.is_check() else "because the move is illegal"
            facts.append(
                f"After {san}, the {piece_on(after, a)} attacks {chess.square_name(to)} "
                f"but cannot capture there right now, {reason}."
            )
    defenders = [piece_on(after, d) for d in after.attackers(not after.turn, to)]
    if not attackers:
        facts.append(f"After {san}, nothing can capture the {mover}.")
    elif defenders:
        facts.append(f"After {san}, the {mover} is defended by: {', '.join(defenders)}.")
    else:
        facts.append(f"After {san}, the {mover} is not defended.")

    facts += hanging(after, not after.turn)  # what the mover left hanging
    return facts


def position_facts(fen: str, moves: dict[str, str]) -> list[str]:
    """Facts for the position before a move, and for each named candidate move.

    moves: label -> SAN, e.g. {"move played": "Bh6", "engine's best move": "d5"}.
    """
    board = chess.Board(fen)
    facts = pins(board) + hanging(board, board.turn)
    for label, san in moves.items():
        if san:
            facts += [f"({label}) {f}" for f in move_facts(board, san)]
    return facts
