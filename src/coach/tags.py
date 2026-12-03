"""Heuristic labels for a mistake, computed with python-chess.

These are deliberately simple and deterministic. They give the LLM (later)
facts to explain instead of asking it to find the tactic on its own.
"""

from __future__ import annotations

import chess

from .models import Ply

VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,
}
_START_NON_PAWN_MATERIAL = 62


def non_pawn_material(board: chess.Board) -> int:
    return sum(
        VALUES[p.piece_type]
        for p in board.piece_map().values()
        if p.piece_type not in (chess.PAWN, chess.KING)
    )


def game_phase(board: chess.Board) -> str:
    npm = non_pawn_material(board)
    if npm <= 26:
        return "endgame"
    if board.fullmove_number <= 12 and npm >= _START_NON_PAWN_MATERIAL - 8:
        return "opening"
    return "middlegame"


def captured_value(board: chess.Board, move: chess.Move) -> int:
    if board.is_en_passant(move):
        return 1
    victim = board.piece_at(move.to_square)
    return VALUES[victim.piece_type] if victim else 0


def real_target(board: chess.Board, attacker: chess.Square, target: chess.Square) -> bool:
    """An attack worth naming: the piece on `attacker` attacks `target` and that is a threat. True for the
    king, a piece worth more than the attacker, or a piece nobody defends. A queen "attacking" a rook its
    king defends threatens nothing, so it is not said."""
    a, t = board.piece_at(attacker), board.piece_at(target)
    if a is None or t is None or a.color == t.color:
        return False
    if t.piece_type == chess.KING:
        return True
    av = 100 if a.piece_type == chess.KING else VALUES[a.piece_type]
    return VALUES[t.piece_type] > av or not board.is_attacked_by(t.color, target)


def is_fork(board: chess.Board, move: chess.Move) -> bool:
    """After `move`, the moved piece attacks two or more worthwhile targets.

    A target is the king, or a piece worth at least a minor piece that is
    either more valuable than the attacker or undefended.
    """
    mover = board.piece_at(move.from_square)
    if mover is None:
        return False
    after = board.copy(stack=False)
    after.push(move)
    enemy = not mover.color
    targets = 0
    for square in after.attacks(move.to_square):
        piece = after.piece_at(square)
        if piece is None or piece.color != enemy:
            continue
        if piece.piece_type == chess.KING:
            targets += 1
        elif VALUES[piece.piece_type] >= 3 and (
            VALUES[piece.piece_type] > VALUES[mover.piece_type]
            or not after.is_attacked_by(enemy, square)
        ):
            targets += 1
    return targets >= 2


def wins_hanging_piece(board: chess.Board, move: chess.Move) -> bool:
    """`move` captures an undefended piece worth at least a minor piece."""
    victim = board.piece_at(move.to_square)
    if victim is None or VALUES[victim.piece_type] < 3:
        return False
    return not board.is_attacked_by(victim.color, move.to_square)


def _pov_mate(mate: int | None, color: chess.Color) -> int | None:
    if mate is None:
        return None
    return mate if color == chess.WHITE else -mate


def _first_move(board: chess.Board, line: tuple[str, ...] | list[str]) -> chess.Move | None:
    if not line:
        return None
    try:
        return board.parse_san(line[0])
    except ValueError:
        return None


def time_trouble_threshold(base_time_s: int) -> float:
    return max(10.0, 0.1 * base_time_s)


def tag_ply(ply: Ply, base_time_s: int | None = None) -> list[str]:
    board = chess.Board(ply.fen_before)
    played = board.parse_san(ply.san)
    after = board.copy(stack=False)
    after.push(played)
    color = ply.color
    tags = []

    if captured_value(board, played) >= 3:
        tags.append("greedy_capture")

    mate_before = _pov_mate(ply.before.mate, color)
    mate_after = _pov_mate(ply.after.mate, color)
    if mate_before is not None and mate_before > 0 and not (mate_after and mate_after > 0):
        tags.append("missed_mate")
    if mate_after is not None and mate_after < 0:
        tags.append("allowed_mate")

    best = _first_move(board, ply.before.best_line)
    if best is not None and best != played:
        if is_fork(board, best):
            tags.append("missed_fork")
        if captured_value(board, best) >= 3:
            tags.append("missed_capture")

    reply = _first_move(after, ply.after.best_line)
    if reply is not None:
        if wins_hanging_piece(after, reply):
            tags.append("hanging_piece")
        if is_fork(after, reply):
            tags.append("allowed_fork")

    if (
        base_time_s
        and ply.clock_s is not None
        and ply.clock_s < time_trouble_threshold(base_time_s)
    ):
        tags.append("time_trouble")

    return tags
