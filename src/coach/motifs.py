"""Name the idea behind a move, with the reason, computed.

For any move the coach asks three questions and answers them with
python-chess and Stockfish, never with a language model:

- what it does right away: check, capture, a double attack, a pin or skewer
  it creates, an attack it uncovers, a piece it defends;
- what it threatens: give the mover a second move in a row (a "null move")
  and see what Stockfish would play and how much it would gain;
- what it prevents: the opponent's threat before the move, and whether it
  still works after it.

From those answers come the named ideas: fork, pin, skewer, discovered
attack, double check, in-between move, quiet move, prophylaxis, zugzwang,
queen trade, and a few positional ones (rooks on the second rank).

It also tells two kinds of decisive moment apart: a tactic the player
allowed (the opponent's reply is what hurts) and a resource the player
missed (the position was already lost whatever the opponent does next).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import chess
import chess.engine

from . import i18n
from .analysis import Engine
from .tags import VALUES, real_target

MOTIFS = (
    "mate", "double_check", "discovered_check", "check", "fork", "pin", "skewer", "discovered_attack",
    "intermezzo", "capture", "threat", "prophylaxis", "defense", "unpin", "quiet", "zugzwang",
    "queen_trade", "rooks_on_second", "promotion",
)


THREAT_CP = 150  # an extra move must gain at least this much to count as a threat
MATE_CP = 10_000


def _on(L: i18n.Lang, board: chess.Board, square: chess.Square) -> str:
    return L.t("on", the=L.the(board.piece_at(square).piece_type), sq=chess.square_name(square))


def _clean(board: chess.Board) -> chess.Board:
    """The same position without move history (Stockfish is not sent null moves)."""
    return chess.Board(board.fen())


def _passed(board: chess.Board) -> chess.Board | None:
    """The side to move skips its turn. None when it is in check (a pass is illegal then)."""
    if board.is_check() or board.is_game_over():
        return None
    b = board.copy(stack=False)
    b.push(chess.Move.null())
    return _clean(b)


class _Probe:
    """Small, cached engine questions."""

    def __init__(self, engine: Engine, depth: int):
        self.engine, self.limit, self.cache = engine, chess.engine.Limit(depth=depth), {}

    def best(self, board: chess.Board) -> tuple[chess.Move | None, int, list[chess.Move]]:
        """Best move, its value for the side to move (centipawns, mate = ±10000), and the line."""
        key = board.fen()
        if key not in self.cache:
            if board.is_game_over():
                outcome = board.outcome()
                value = 0 if outcome.winner is None else (MATE_CP if outcome.winner == board.turn else -MATE_CP)
                self.cache[key] = (None, value, [])
            else:
                info = self.engine.analyse(_clean(board), self.limit, multipv=1)[0]
                pv = info.get("pv", [])
                value = info["score"].pov(board.turn).score(mate_score=MATE_CP)
                self.cache[key] = (pv[0] if pv else None, value, pv)
        return self.cache[key]

    def value(self, board: chess.Board) -> int:
        return self.best(board)[1]


# ---------- what a move does right away ----------

def _valuable(piece: chess.Piece | None) -> bool:
    return piece is not None and (piece.piece_type == chess.KING or VALUES[piece.piece_type] >= 3)


def _line_pieces(board: chess.Board, square: chess.Square, direction: tuple[int, int]) -> list[chess.Square]:
    """Occupied squares along a ray from `square`, nearest first."""
    df, dr = direction
    f, r = chess.square_file(square), chess.square_rank(square)
    out = []
    while True:
        f, r = f + df, r + dr
        if not (0 <= f < 8 and 0 <= r < 8):
            return out
        s = chess.square(f, r)
        if board.piece_at(s):
            out.append(s)


_DIRS = {
    chess.ROOK: [(1, 0), (-1, 0), (0, 1), (0, -1)],
    chess.BISHOP: [(1, 1), (1, -1), (-1, 1), (-1, -1)],
}
_DIRS[chess.QUEEN] = _DIRS[chess.ROOK] + _DIRS[chess.BISHOP]


def _pins_and_skewers(L: i18n.Lang, after: chess.Board, square: chess.Square) -> tuple[list[str], list[str]]:
    """Enemy pieces the slider on `square` pins (to something more valuable) or skewers."""
    piece = after.piece_at(square)
    pins, skewers = [], []
    for d in _DIRS.get(piece.piece_type, []):
        line = _line_pieces(after, square, d)
        if len(line) < 2:
            continue
        front, back = after.piece_at(line[0]), after.piece_at(line[1])
        if front.color == piece.color or back.color == piece.color:
            continue
        fv = 100 if front.piece_type == chess.KING else VALUES[front.piece_type]
        bv = 100 if back.piece_type == chess.KING else VALUES[back.piece_type]
        # Only a pin or skewer that costs something: with the front piece gone, the slider must really
        # threaten the back one (the king, a piece worth more than the slider, or an undefended one). A queen
        # "pinning" a pawn to a rook the king defends pins nothing. A pawn on the line's file can still push.
        gone = after.copy(stack=False)
        gone.remove_piece_at(line[0])
        if not real_target(gone, square, line[1]):
            continue
        if front.piece_type == chess.PAWN and d[0] == 0 and back.piece_type != chess.KING:
            continue
        if bv > fv and _valuable(back) and front.piece_type != chess.KING:
            pins.append(L.t("pin_target", front=_on(L, after, line[0]), back=L.piece(back.piece_type)))
        elif fv > bv and _valuable(front) and _valuable(back):
            skewers.append(L.t("skewer_target", front=_on(L, after, line[0]), back=_on(L, after, line[1])))
    return pins, skewers


def _attacked_valuable(board: chess.Board, attacker_sq: chess.Square) -> set[chess.Square]:
    """Valuable enemy pieces the piece on `attacker_sq` really threatens (see tags.real_target): a defended
    piece worth no more than the attacker is not under attack in any way worth saying."""
    color = board.piece_at(attacker_sq).color
    return {s for s in board.attacks(attacker_sq) if board.piece_at(s) and board.piece_at(s).color != color
            and _valuable(board.piece_at(s)) and real_target(board, attacker_sq, s)}


@dataclass
class MoveIdea:
    san: str
    motifs: list[str] = field(default_factory=list)  # from MOTIFS, most telling first
    parts: list[str] = field(default_factory=list)  # what it does, in the review's language
    threat: str | None = None  # SAN of what it threatens next
    prevents: str | None = None  # SAN of the opponent's threat it stops
    text: str = ""  # one sentence: "<san>: <what it does>"
    names: list[str] = field(default_factory=list)  # the motifs' names in the review's language

    def to_dict(self) -> dict:
        return asdict(self)


def describe_move(
    board: chess.Board,
    san: str,
    probe: _Probe,
    *,
    pv: list[str] | None = None,
    last_capture_square: chess.Square | None = None,
    lang: i18n.Lang = i18n.DEFAULT,
) -> MoveIdea:
    """Everything the coach can say for sure about one move in one position."""
    L = lang
    move = board.parse_san(san)
    mover = board.piece_at(move.from_square)
    me, them = mover.color, not mover.color
    after = board.copy(stack=False)
    after.push(move)
    idea = MoveIdea(san=san)
    m, parts = idea.motifs, idea.parts

    # checks, captures, promotion
    if after.is_checkmate():
        m.append("mate")
    checkers = after.checkers()
    if len(checkers) >= 2:
        m.append("double_check")
    elif checkers and move.to_square not in checkers:
        m.append("discovered_check")
        parts.append(L.t("part.discovered_check", piece=_on(L, after, next(iter(checkers)))))
    elif checkers and not after.is_checkmate():
        m.append("check")
    if board.is_capture(move):
        captured_sq = move.to_square if not board.is_en_passant(move) else chess.square(chess.square_file(move.to_square), chess.square_rank(move.from_square))
        m.append("capture")
        parts.append(L.t("part.takes", piece=_on(L, board, captured_sq)))
    if move.promotion:
        m.append("promotion")

    # double attack by the moved piece
    targets = _attacked_valuable(after, move.to_square)
    new_targets = [s for s in targets if s not in (_attacked_valuable(board, move.from_square) if mover.piece_type != chess.PAWN else set())]
    if len(targets) >= 2:
        m.append("fork")
        parts.append(L.t("part.forks", pieces=L.join([_on(L, after, s) for s in sorted(targets)])))
    elif new_targets and not checkers:
        parts.append(L.t("part.attacks", piece=_on(L, after, new_targets[0])))

    # pins and skewers by the moved piece
    if mover.piece_type in _DIRS:
        pins, skewers = _pins_and_skewers(L, after, move.to_square)
        if pins:
            m.append("pin")
            parts.append(L.t("part.pins", target=pins[0]))
        if skewers:
            m.append("skewer")
            parts.append(L.t("part.skewers", target=skewers[0]))

    # an attack uncovered by moving out of a friendly slider's way
    uncovered = []
    for s, p in after.piece_map().items():
        # Only pieces that were already there: castling moves a rook too, and it uncovers nothing.
        if p.color != me or s == move.to_square or p.piece_type not in _DIRS or board.piece_at(s) != p:
            continue
        new = _attacked_valuable(after, s) - _attacked_valuable(board, s)
        uncovered += [(s, t) for t in new if after.piece_at(t).piece_type != chess.KING]
    if uncovered and "discovered_check" not in m:
        s, t = uncovered[0]
        m.append("discovered_attack")
        parts.append(L.t("part.discovers", piece=L.piece(after.piece_at(s).piece_type), sq=chess.square_name(s), target=_on(L, after, t)))

    # a friendly piece that was pinned and no longer is (the move blocks or removes the pin)
    unpinned = [
        sq for sq, p in after.piece_map().items()
        if p.color == me and sq != move.to_square and p.piece_type != chess.KING
        and board.is_pinned(me, sq) and not after.is_pinned(me, sq)
    ]
    if unpinned:
        m.append("unpin")
        parts.append(L.t("part.unpins", piece=_on(L, after, unpinned[0])))

    # a friendly piece under attack that this move now defends
    defended = [
        s for s, p in after.piece_map().items()
        if p.color == me and s != move.to_square and after.is_attacked_by(them, s)
        and move.to_square in after.attackers(me, s) and not board.attackers(me, s)
    ]
    if defended:
        m.append("defense")
        parts.append(L.t("part.defends", piece=_on(L, after, defended[0])))

    # in-between move: a recapture was waiting, and this move comes first
    if last_capture_square is not None and move.to_square != last_capture_square and (checkers or targets):
        recapture_ready = any(mv.to_square == last_capture_square for mv in board.legal_moves)
        own_later = [pv[i] for i in range(2, min(len(pv or []), 7), 2)] if pv else []
        comes_back = any(f"x{chess.square_name(last_capture_square)}" in s for s in own_later)
        if recapture_ready and comes_back:
            m.insert(0, "intermezzo")
            parts.insert(0, L.t("part.intermezzo", sq=chess.square_name(last_capture_square)))

    # threat: what the mover would play with a second move in a row
    passed = _passed(after)
    if passed is not None:
        now = -probe.value(after)
        t_move, t_value, _ = probe.best(passed)
        if t_move is not None and t_value - now >= THREAT_CP:
            idea.threat = passed.san(t_move)
            if "fork" not in m and "check" not in m:
                m.append("threat")

    # prevents: the opponent's threat before the move, and whether it still works
    before_pass = _passed(board)
    if before_pass is not None:
        base = -probe.value(board)  # opponent's view with the mover to play
        o_move, o_value, _ = probe.best(before_pass)
        if o_move is not None and o_value - base >= THREAT_CP:
            still = o_move in after.legal_moves
            if still:
                b2 = after.copy(stack=False)
                b2.push(o_move)
                still = -probe.value(b2) >= o_value - THREAT_CP
            # The engine line answers with that very move: it is not prevented, whatever the probe says.
            if pv and len(pv) > 1 and pv[1] == before_pass.san(o_move):
                still = True
            if not still:
                # Moving a piece out of an attack is not prevention; only name real prophylaxis.
                if o_move.to_square != move.from_square:
                    idea.prevents = before_pass.san(o_move)
                    m.append("prophylaxis")

    # zugzwang: after the move, the opponent would rather pass
    opp_pass = _passed(after)
    if opp_pass is not None and not after.is_check():
        v_move = probe.value(after)  # opponent to move
        v_pass = -probe.value(opp_pass)
        if v_move < -100 and v_pass - v_move >= THREAT_CP:
            m.append("zugzwang")

    # queen trade and rooks on the second rank, at the end of the engine's line
    if pv:
        b = board.copy(stack=False)
        for s in pv[:6]:
            try:
                b.push_san(s)
            except ValueError:
                break
        if board.pieces(chess.QUEEN, me) and board.pieces(chess.QUEEN, them) and not b.pieces(chess.QUEEN, me) and not b.pieces(chess.QUEEN, them):
            m.append("queen_trade")
        second = 6 if me == chess.WHITE else 1
        if len([s for s in b.pieces(chess.ROOK, me) if chess.square_rank(s) == second]) >= 2:
            m.append("rooks_on_second")

    if not (checkers or board.is_capture(move) or targets or "threat" in m or "fork" in m):
        m.append("quiet")

    idea.names = [L.t(f"motif.{key}") for key in m]
    idea.text = _sentence(L, idea)
    return idea


def _sentence(L: i18n.Lang, idea: MoveIdea) -> str:
    bits = list(idea.parts)
    if idea.threat:
        bits.append(L.t("bit.threatens", san=idea.threat))
    if idea.prevents:
        bits.append(L.t("bit.prevents", san=idea.prevents))
    for motif in ("zugzwang", "queen_trade", "rooks_on_second"):
        if motif in idea.motifs:
            bits.append(L.t(f"bit.{motif}"))
    if not bits and "quiet" in idea.motifs:
        bits.append(L.t("bit.quiet"))
    return f"{idea.san}: {L.bits(bits)}." if bits else f"{idea.san}."


# ---------- the kind of decisive moment ----------

def moment_kind(fen_before: str, played: str, probe: _Probe) -> str:
    """"allowed": the opponent's reply is what hurts. "missed": lost whatever the opponent does next."""
    board = chess.Board(fen_before)
    board.push_san(played)
    passed = _passed(board)  # the opponent skips; the player moves again
    if passed is None:
        return "allowed"
    player_value = probe.value(passed)
    return "missed" if player_value <= -THREAT_CP * 2 else "allowed"
