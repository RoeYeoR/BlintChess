"""The big picture at the decisive moment: what the position is about, and the plan.

Everything here is computed: material, king safety (pawn shield, open files
next to the king, pieces bearing on it), pawn structure (passed, isolated,
doubled), piece activity and development. The plan is not guessed either: it
is what the engine's best line actually achieves within a few moves (wins
material, opens lines to a king, trades queens, pushes a passed pawn,
finishes development...), described in words.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from . import i18n
from .tags import VALUES

PLAN_PLIES = 6
HOME = {
    chess.WHITE: {chess.B1: chess.KNIGHT, chess.G1: chess.KNIGHT, chess.C1: chess.BISHOP, chess.F1: chess.BISHOP},
    chess.BLACK: {chess.B8: chess.KNIGHT, chess.G8: chess.KNIGHT, chess.C8: chess.BISHOP, chess.F8: chess.BISHOP},
}
FILES = "abcdefgh"


def _material(board: chess.Board, color: chess.Color) -> int:
    return sum(VALUES[p.piece_type] for p in board.piece_map().values() if p.color == color)


def _pawns(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    return list(board.pieces(chess.PAWN, color))


def passed_pawns(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    enemy = _pawns(board, not color)
    out = []
    for p in _pawns(board, color):
        f, r = chess.square_file(p), chess.square_rank(p)
        ahead = (lambda er: er > r) if color == chess.WHITE else (lambda er: er < r)
        if not any(abs(chess.square_file(e) - f) <= 1 and ahead(chess.square_rank(e)) for e in enemy):
            out.append(p)
    return out


def isolated_pawns(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    files = {chess.square_file(p) for p in _pawns(board, color)}
    return [p for p in _pawns(board, color) if not ({chess.square_file(p) - 1, chess.square_file(p) + 1} & files)]


def doubled_files(board: chess.Board, color: chess.Color) -> list[int]:
    files = [chess.square_file(p) for p in _pawns(board, color)]
    return sorted({f for f in files if files.count(f) >= 2})


@dataclass
class KingSafety:
    square: chess.Square
    shield: int  # own pawns in front of the king, one or two ranks ahead
    open_files: list[int]  # files next to the king with no own pawn
    attackers: int  # enemy pieces bearing on the king's zone
    castled: bool

    @property
    def exposure(self) -> int:
        return max(0, 3 - self.shield) * 2 + len(self.open_files) * 2 + self.attackers


def king_safety(board: chess.Board, color: chess.Color) -> KingSafety:
    k = board.king(color)
    kf, kr = chess.square_file(k), chess.square_rank(k)
    step = 1 if color == chess.WHITE else -1
    files = [f for f in (kf - 1, kf, kf + 1) if 0 <= f < 8]
    own = _pawns(board, color)
    shield = sum(
        1 for p in own
        if chess.square_file(p) in files and 0 < (chess.square_rank(p) - kr) * step <= 2
    )
    open_files = [f for f in files if not any(chess.square_file(p) == f for p in own)]
    zone = set(board.attacks(k)) | {k}
    attackers = {a for s in zone for a in board.attackers(not color, s)}
    castled = kf in (1, 2, 6) and kr == (0 if color == chess.WHITE else 7)
    return KingSafety(k, shield, open_files, len(attackers), castled)


def mobility(board: chess.Board, color: chess.Color) -> int:
    b = board.copy(stack=False)
    b.turn = color
    return sum(1 for m in b.pseudo_legal_moves if b.piece_at(m.from_square).piece_type != chess.PAWN)


def undeveloped(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    return [s for s, t in HOME[color].items() if (p := board.piece_at(s)) and p.color == color and p.piece_type == t]


def underdefended(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    """Pieces (pawns too, not the king) attacked more than defended, or by something cheaper."""
    out = []
    for sq, p in board.piece_map().items():
        if p.color != color or p.piece_type == chess.KING:
            continue
        attackers = [a for a in board.attackers(not color, sq) if not board.is_pinned(not color, a)]
        if not attackers:
            continue
        defenders = list(board.attackers(color, sq))
        cheapest = min(VALUES[board.piece_at(a).piece_type] or 100 for a in attackers)
        if len(attackers) > len(defenders) or cheapest < VALUES[p.piece_type]:
            out.append(sq)
    return sorted(out, key=lambda s: -VALUES[board.piece_at(s).piece_type])


def outposts(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    """Knights and bishops in the opponent's half that no enemy pawn can chase away, backed by a pawn."""
    out = []
    enemy_pawns = board.pieces(chess.PAWN, not color)
    for sq in board.pieces(chess.KNIGHT, color) | board.pieces(chess.BISHOP, color):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        if (r < 4) if color == chess.WHITE else (r > 3):
            continue
        chasers = [
            e for e in enemy_pawns
            if abs(chess.square_file(e) - f) == 1 and ((chess.square_rank(e) > r) if color == chess.WHITE else (chess.square_rank(e) < r))
        ]
        backed = any(board.piece_at(a).piece_type == chess.PAWN for a in board.attackers(color, sq))
        if not chasers and backed:
            out.append(sq)
    return out


def _side(color: chess.Color, me: chess.Color) -> str:
    return "mine" if color == me else "theirs"


def _files(L: i18n.Lang, files: list[int], key: str = "files") -> str:
    names = [FILES[f] for f in files]
    if len(names) == 1:
        return L.t(f"{key}.one", f=names[0])
    return L.t(f"{key}.many", fs=", ".join(names[:-1]) + L.t("file_and") + names[-1])


def _at(L: i18n.Lang, board: chess.Board, sq: chess.Square) -> str:
    return L.t("at", the=L.the(board.piece_at(sq).piece_type), sq=chess.square_name(sq))


# ---------- the picture ----------

@dataclass
class Fact:
    text: str
    weight: float  # how much it matters here, to pick the top few
    squares: list[str]
    tone: str  # "good" for the player, "bad" for the player


def facts(board: chess.Board, me: chess.Color, opening: bool, L: i18n.Lang = i18n.DEFAULT) -> list[Fact]:
    them = not me
    out: list[Fact] = []
    tone = lambda color: "good" if color == me else "bad"  # noqa: E731

    diff = _material(board, me) - _material(board, them)
    if abs(diff) >= 1:
        out.append(Fact(L.n(f"material.{'up' if diff > 0 else 'down'}", abs(diff)), 3 * abs(diff), [], "good" if diff > 0 else "bad"))

    for color in (me, them):
        ks = king_safety(board, color)
        if ks.exposure >= 6:
            bits = []
            if ks.shield <= 1:
                bits.append(L.t("king.shield", n=ks.shield) if ks.shield else L.t("king.no_shield"))
            if ks.open_files:
                bits.append(L.n("king.open", len(ks.open_files), files=_files(L, ks.open_files)))
            if ks.attackers >= 2:
                bits.append(L.t("king.attackers", n=ks.attackers))
            if not ks.castled and not opening and board.pieces(chess.QUEEN, not color):
                bits.append(L.t("king.uncastled"))
            side = _side(color, me)
            text = L.t(f"king.{side}", bits=", ".join(bits)) if bits else L.t(f"king.{side}.bare")
            squares = [chess.square_name(ks.square)] + [
                chess.square_name(chess.square(f, chess.square_rank(ks.square))) for f in ks.open_files if f != chess.square_file(ks.square)
            ]
            out.append(Fact(text, ks.exposure * 0.8, squares, "bad" if color == me else "good"))

    for color in (me, them):
        for p in passed_pawns(board, color):
            rank = chess.square_rank(p) if color == chess.WHITE else 7 - chess.square_rank(p)
            if rank >= 3:
                out.append(Fact(L.t(f"passed.{_side(color, me)}", sq=chess.square_name(p)), rank * 0.8, [chess.square_name(p)], tone(color)))

    for color in (me, them):
        iso = isolated_pawns(board, color)
        dbl = doubled_files(board, color)
        if len(iso) + len(dbl) >= 2:
            parts = []
            if iso:
                parts.append(L.n("iso", len(iso), sqs=", ".join(chess.square_name(s) for s in iso)))
            if dbl:
                parts.append(L.t("doubled", files=_files(L, dbl, "files_in")))
            out.append(Fact(
                L.t(f"structure.{_side(color, me)}", parts=L.join(parts)),
                1.5 * (len(iso) + len(dbl)), [chess.square_name(s) for s in iso], "bad" if color == me else "good"))

    for color in (me, them):
        weak = underdefended(board, color)
        if weak:
            sq = weak[0]
            piece = board.piece_at(sq)
            out.append(Fact(
                L.t(f"weak.{_side(color, me)}", fem=L.is_fem(piece.piece_type),
                    the=L.the(piece.piece_type), piece=L.piece(piece.piece_type), sq=chess.square_name(sq)),
                2 + VALUES[piece.piece_type] * 1.5, [chess.square_name(sq)], "bad" if color == me else "good"))

    for color in (me, them):
        for sq in outposts(board, color)[:1]:
            piece = board.piece_at(sq)
            out.append(Fact(
                L.t(f"outpost.{_side(color, me)}", piece=L.piece(piece.piece_type), sq=chess.square_name(sq)),
                3.5, [chess.square_name(sq)], tone(color)))

    mine, theirs = mobility(board, me), mobility(board, them)
    if min(mine, theirs) > 0 and max(mine, theirs) / min(mine, theirs) >= 1.4:
        better = mine > theirs
        out.append(Fact(
            L.t(f"mobility.{'mine' if better else 'theirs'}", a=max(mine, theirs), b=min(mine, theirs)),
            3, [], "good" if better else "bad"))

    if opening:
        for color in (me, them):
            left = undeveloped(board, color)
            if len(left) >= 2:
                out.append(Fact(
                    L.t(f"undeveloped.{_side(color, me)}", names=L.join([_at(L, board, s) for s in left])),
                    len(left) * 1.2, [chess.square_name(s) for s in left], "bad" if color == me else "good"))

    for color in (me, them):
        if len(board.pieces(chess.BISHOP, color)) == 2 and len(board.pieces(chess.BISHOP, not color)) < 2:
            out.append(Fact(L.t(f"bishops.{_side(color, me)}"), 1.5, [], tone(color)))

    return sorted(out, key=lambda f: f.weight, reverse=True)


# ---------- the plan, read off the engine's line ----------

def plan(board: chess.Board, me: chess.Color, line: list[str], opening: bool, L: i18n.Lang = i18n.DEFAULT) -> tuple[str, list[str]]:
    """What the best line achieves for the player, in words, and the squares it concerns."""
    b = board.copy(stack=False)
    played = []
    checks = 0
    for san in line[:PLAN_PLIES]:
        try:
            move = b.parse_san(san)
        except ValueError:
            break
        checks += b.turn == me and b.gives_check(move)
        b.push(move)
        played.append(san)
    if not played:
        return "", []
    them = not me
    shown = " ".join(played[:4])

    gained = (_material(b, me) - _material(b, them)) - (_material(board, me) - _material(board, them))
    k_them_before, k_them_after = king_safety(board, them), king_safety(b, them)
    k_me_before, k_me_after = king_safety(board, me), king_safety(b, me)
    queens_off = bool(board.pieces(chess.QUEEN, me) and board.pieces(chess.QUEEN, them)) and not (
        b.pieces(chess.QUEEN, me) or b.pieces(chess.QUEEN, them))
    dev_before, dev_after = len(undeveloped(board, me)), len(undeveloped(b, me))

    ahead_after = _material(b, me) - _material(b, them)
    weak_before = set(underdefended(board, me))
    first = board.copy(stack=False)
    first.push_san(played[0])
    fixed = [s for s in weak_before if s not in underdefended(first, me) and first.piece_at(s) and first.piece_at(s).color == me]
    squares: list[str] = []
    if gained >= 2:
        goal = L.t("goal.material" if (_material(board, me) - _material(board, them)) >= 0 else "goal.material_back")
        evidence = L.t("ev.material", line=shown, n=gained)
    elif k_them_after.exposure - k_them_before.exposure >= 3 or checks >= 2:
        goal = L.t("goal.attack")
        opened = [f for f in k_them_after.open_files if f not in k_them_before.open_files]
        evidence = (L.n("ev.attack.opened", len(opened), line=shown, files=_files(L, opened)) if opened
                    else L.t("ev.attack.checks", line=shown, n=checks))
        squares = [chess.square_name(k_them_after.square)]
    elif fixed:
        sq = max(fixed, key=lambda s: VALUES[first.piece_at(s).piece_type])
        goal = L.t("goal.fix", target=_at(L, first, sq))
        evidence = L.t("ev.fix", m=played[0])
        squares = [chess.square_name(sq)]
    elif queens_off and ahead_after >= 1:
        goal = L.t("goal.trade")
        evidence = L.t("ev.trade", line=shown)
    elif k_me_before.exposure - k_me_after.exposure >= 3:
        goal = L.t("goal.king")
        evidence = L.t("ev.king", line=shown)
        squares = [chess.square_name(k_me_after.square)]
    elif opening and dev_after < dev_before:
        goal = L.t("goal.develop")
        evidence = L.t("ev.develop", line=shown)
    elif passed_pawns(b, me) and any(
        (chess.square_rank(p) if me == chess.WHITE else 7 - chess.square_rank(p)) >= 4 for p in passed_pawns(b, me)
    ):
        p = max(passed_pawns(b, me), key=lambda p: chess.square_rank(p) if me == chess.WHITE else 7 - chess.square_rank(p))
        goal = L.t("goal.passed")
        evidence = L.t("ev.passed", line=shown, sq=chess.square_name(p))
        squares = [chess.square_name(p)]
    elif mobility(b, me) - mobility(board, me) >= 5:
        goal = L.t("goal.mobility")
        evidence = L.t("ev.mobility", line=shown, n=mobility(b, me) - mobility(board, me))
    else:
        goal = L.t("goal.hold")
        evidence = L.t("ev.hold", line=shown)
    return L.t("plan", goal=goal, evidence=evidence), squares


def big_picture(fen: str, me: chess.Color, best_line: list[str], phase: str, limit: int = 3,
                lang: i18n.Lang = i18n.DEFAULT) -> dict:
    board = chess.Board(fen)
    opening = phase == "opening"
    top = facts(board, me, opening, lang)[:limit]
    plan_text, plan_squares = plan(board, me, best_line, opening, lang)
    return {
        "facts": [{"text": f.text, "squares": f.squares, "tone": f.tone} for f in top],
        "plan": plan_text,
        "plan_squares": plan_squares,
    }
