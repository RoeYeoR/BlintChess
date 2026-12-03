"""A hint that is true by construction.

A hint used to be picked by the moment's category ("look for a capture or a check" when the
category was unknown), so it could point at the wrong kind of move. Here it is worked out from
the answer itself on the board: mate, check, capture, or a quiet move, which piece makes it,
and what it attacks. Every word of it can be checked with python-chess, and the tests do.
"""

from __future__ import annotations

import chess

from . import i18n
from .tags import real_target

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


def attacked_by_move(board: chess.Board, move: chess.Move) -> list[int]:
    """The opponent's pieces (not the king) the moved piece really threatens from its new square, most valuable first."""
    mover = board.color_at(move.from_square)
    after = board.copy(stack=False)
    after.push(move)
    hit = [sq for sq in after.attacks(move.to_square)
           if after.color_at(sq) == (not mover) and after.piece_type_at(sq) != chess.KING
           and real_target(after, move.to_square, sq)]  # a defended rook a queen "attacks" is no threat
    return sorted(hit, key=lambda sq: -VALUE[after.piece_type_at(sq)])


def fact_hint(board: chess.Board, move: chess.Move | str, L: i18n.Lang = i18n.DEFAULT) -> str:
    """The hint for finding `move` in `board` (the position before it)."""
    if isinstance(move, str):
        move = board.parse_san(move)
    piece = board.piece_type_at(move.from_square)
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return L.t("fh.mate")
    check, capture = after.is_check(), board.is_capture(move)
    if check and capture:
        return L.t("fh.check_capture")
    if check:
        return L.t("fh.check")
    if capture:
        return L.t("fh.capture", the=L.the(piece))
    hit = attacked_by_move(board, move)
    # A fork: two pieces worth at least a knight under attack at once.
    if len([sq for sq in hit if VALUE[board.piece_type_at(sq)] >= 3]) >= 2:
        return L.t("fh.fork", piece=L.piece(piece), the=L.the(piece))
    if hit:
        return L.t("fh.quiet_attack", piece=L.piece(piece), the=L.the(piece), target=L.the(board.piece_type_at(hit[0])))
    return L.t("fh.quiet", piece=L.piece(piece), the=L.the(piece))
