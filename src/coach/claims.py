"""Check what the coach says about a position, one claim at a time.

Next to its prose, the model returns every statement it makes about the board
as a structured claim: which piece, on which square, what it does, at which
point of an engine line. python-chess decides whether each claim is true.

Two rules make this hard to dodge:
- every claim quotes the words that state it, and the quote must be in the text;
- every square the text mentions must be covered by a claim (or be a pawn
  move from the engine lines), so a statement about the board cannot be made
  without declaring it.
"""

from __future__ import annotations

import re
from typing import Literal

import chess
from pydantic import BaseModel, Field


def normalize_san(san: str) -> str:
    return san.rstrip("+#!?")

PIECES = {
    "pawn": chess.PAWN,
    "knight": chess.KNIGHT,
    "bishop": chess.BISHOP,
    "rook": chess.ROOK,
    "queen": chess.QUEEN,
    "king": chess.KING,
}

ClaimKind = Literal[
    "occupies",  # the piece stands on `square` (use it when the text just names a piece)
    "attacks",  # the piece on `square` attacks `target`
    "attacked",  # the piece on `square` is attacked (by `target`, when given)
    "defended",  # the piece on `square` is defended (by `target`, when given)
    "undefended",  # nothing defends the piece on `square`
    "hanging",  # attacked by a piece that can really take, and undefended
    "safe",  # no enemy piece can really take the piece on `square`
    "pinned",  # the piece on `square` is pinned to its king
    "can_capture",  # the piece on `square` can legally capture on `target` now
    "cannot_capture",  # the piece on `square` cannot legally capture on `target` now
    "in_check",  # the king on `square` is in check
]


KIND_HELP = (
    "occupies: the piece stands on square (use it when the text only names a piece). "
    "attacks: the piece on square attacks target. "
    "attacked: the piece on square is attacked (by the piece on target, when given). "
    "defended: the piece on square is defended (by the piece on target, when given). "
    "undefended: nothing defends the piece on square. "
    "hanging: attacked by a piece that can really take, and undefended. "
    "safe: no enemy piece can take the piece on square (pinned attackers do not count). "
    "pinned: the piece on square is pinned to its king. "
    "can_capture / cannot_capture: the piece on square can / cannot legally capture on target, "
    "with that side to move. "
    "in_check: the king on square is in check."
)


class Claim(BaseModel):
    kind: ClaimKind = Field(description=KIND_HELP)
    after: list[str] = Field(
        description="Moves (SAN) from the position before the move this card is about, following one of "
        "the card's engine lines from its start. [] = that position itself."
    )
    square: str = Field(description="The square of the piece the claim is about, e.g. 'g7'.")
    piece: Literal["pawn", "knight", "bishop", "rook", "queen", "king"]
    color: Literal["white", "black"]
    target: str = Field(description="The second square for attacks / attacked / defended / captures, else ''.")
    quote: str = Field(description="The exact words in the text that state this claim.")


# A square or pawn move in prose: "e4", "5.f3", "the knight on e4". Piece moves
# and captures ("Nxe5", "gxh6") are moves, not square mentions; they are
# checked by the move-order rules.
_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])(\d+\.(?:\.\.)?)?"
    r"(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)"
    r"[+#]?[!?]*(?![A-Za-z0-9])"
)
_BARE = re.compile(r"^[a-h][1-8]$")


def mentioned_squares(text: str, pawn_moves: set[str]) -> list[str]:
    """Squares the text talks about, leaving out pawn moves from the engine lines."""
    squares = []
    for m in _TOKEN.finditer(text):
        number, token = m.group(1), m.group(2)
        if not _BARE.match(token):
            continue  # a piece move or a capture
        if number or token in pawn_moves:
            continue  # "5.f3", or a pawn push the lines contain
        squares.append(token)
    return squares


def _board_after(fen: str, moves: list[str], start_lines: list[list[str]]) -> tuple[chess.Board | None, str | None]:
    wanted = [normalize_san(m) for m in moves]
    if moves and not any([normalize_san(m) for m in line[: len(wanted)]] == wanted for line in start_lines):
        return None, f"'after' {' '.join(moves)} does not follow an engine line from its start"
    board = chess.Board(fen)
    for san in moves:
        try:
            board.push_san(san)
        except ValueError:
            return None, f"'after' contains an illegal move {san!r}"
    return board, None


def _name(board: chess.Board, square: chess.Square) -> str:
    piece = board.piece_at(square)
    if piece is None:
        return f"nothing on {chess.square_name(square)}"
    color = "white" if piece.color == chess.WHITE else "black"
    return f"the {color} {chess.piece_name(piece.piece_type)} on {chess.square_name(square)}"


def _names(board: chess.Board, squares) -> str:
    return ", ".join(_name(board, s) for s in squares) or "none"


def check_claim(claim: Claim, fen: str, start_lines: list[list[str]]) -> str | None:
    """None if the claim is true, else what is actually the case."""
    board, problem = _board_after(fen, claim.after, start_lines)
    if problem:
        return problem
    where = f" (after {' '.join(claim.after)})" if claim.after else ""
    try:
        sq = chess.parse_square(claim.square)
        target = chess.parse_square(claim.target) if claim.target else None
    except ValueError:
        return f"bad square in claim {claim.square!r} / {claim.target!r}"

    piece = board.piece_at(sq)
    color = chess.WHITE if claim.color == "white" else chess.BLACK
    if piece is None or piece.piece_type != PIECES[claim.piece] or piece.color != color:
        return f"there is no {claim.color} {claim.piece} on {claim.square}{where}: {_name(board, sq)}"

    kind = claim.kind
    enemy = not color
    if kind == "occupies":
        return None
    if kind == "attacks":
        if target is None:
            return "'attacks' needs a target square"
        if target not in board.attacks(sq):
            return f"{_name(board, sq)} does not attack {claim.target}{where}; it attacks {_names(board, [s for s in board.attacks(sq) if board.piece_at(s)])}"
        return None
    if kind == "attacked":
        attackers = board.attackers(enemy, sq)
        if not attackers or (target is not None and target not in attackers):
            return f"{_name(board, sq)} is attacked by: {_names(board, attackers)}{where}"
        return None
    if kind in ("defended", "undefended"):
        defenders = board.attackers(color, sq)
        if kind == "undefended" and defenders:
            return f"{_name(board, sq)} is defended by: {_names(board, defenders)}{where}"
        if kind == "defended" and (not defenders or (target is not None and target not in defenders)):
            return f"{_name(board, sq)} is defended by: {_names(board, defenders)}{where}"
        return None
    if kind == "hanging":
        real = [a for a in board.attackers(enemy, sq) if not board.is_pinned(enemy, a)]
        defenders = board.attackers(color, sq)
        if not real or defenders:
            return (
                f"{_name(board, sq)} is not hanging{where}: attackers that can take {_names(board, real)}; "
                f"defenders {_names(board, defenders)}"
            )
        return None
    if kind == "safe":
        real = [a for a in board.attackers(enemy, sq) if not board.is_pinned(enemy, a)]
        if real:
            return f"{_name(board, sq)} can be taken{where} by: {_names(board, real)}"
        return None
    if kind == "pinned":
        if not board.is_pinned(color, sq):
            return f"{_name(board, sq)} is not pinned{where}"
        return None
    if kind in ("can_capture", "cannot_capture"):
        if target is None:
            return f"'{kind}' needs a target square"
        if board.turn != color:
            return f"it is not {claim.color}'s move{where}, so what it can capture right now is not defined"
        can = any(m.from_square == sq and m.to_square == target for m in board.legal_moves) and board.piece_at(target)
        if kind == "can_capture" and not can:
            reason = " (it is pinned)" if board.is_pinned(color, sq) else ""
            return f"{_name(board, sq)} cannot capture on {claim.target}{where}{reason}"
        if kind == "cannot_capture" and can:
            return f"{_name(board, sq)} can capture on {claim.target}{where}"
        return None
    if kind == "in_check":
        if piece.piece_type != chess.KING or not (board.is_check() and board.turn == color):
            return f"{_name(board, sq)} is not in check{where}"
        return None
    return f"unknown claim kind {kind!r}"


def _squashed(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def check_claims(
    claims: list[Claim],
    *,
    fen: str,
    start_lines: list[list[str]],
    texts: list[str],
    label: str = "",
) -> list[str]:
    """Errors for false claims, quotes not in the text, and squares mentioned without a claim."""
    errors = []
    prose = _squashed(" ".join(texts))
    covered = set()
    for c in claims:
        if c.quote and _squashed(c.quote) not in prose:
            errors.append(f"{label}claim quote {c.quote!r} is not in the text")
        problem = check_claim(c, fen, start_lines)
        if problem:
            errors.append(f"{label}false claim {c.quote or c.kind!r}: {problem}")
        covered.update(s for s in (c.square, c.target) if s)

    pawn_moves = {normalize_san(m) for line in start_lines for m in line if _BARE.match(normalize_san(m))}
    for sq in dict.fromkeys(mentioned_squares(" ".join(texts), pawn_moves)):
        if sq not in covered:
            errors.append(
                f"{label}the text mentions {sq} but no claim covers it; add a claim for what it says about {sq} "
                f"(kind 'occupies' if it only names the piece there)"
            )
    return errors
