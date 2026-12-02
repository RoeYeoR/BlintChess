"""Pattern recognition: the kernel of a mistake, and the shape it belongs to.

A mistake is a position plus the move that punished it. Most of the board doesn't matter to that
move. `kernel` removes everything that doesn't, by delta debugging: take pieces away (far ones
first, in chunks, then one by one) and keep a removal only while the punishing move still makes
the advantage by itself (compared with passing the turn). What can't be removed is the shape the
player's eyes have to learn.

`signature` then describes that shape without its squares or colours (which piece moves, what kind
of move, what it hits, whether it is supported, pins, discovers or mates), so the same pattern is
recognised across games even when it looks different on the board.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import chess
import chess.engine

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}


# ---------- the kernel ----------

def reduce(board: chess.Board, holds: Callable[[chess.Board], bool], protected: set[int], order: list[int]) -> chess.Board:
    """Delta debugging over pieces: the smallest board (by greedy chunked removal) on which `holds`
    is still true. `order` lists the removable squares, the ones to try first first."""
    current = board.copy(stack=False)
    candidates = [sq for sq in order if sq not in protected and current.piece_at(sq)]
    chunk = max(1, len(candidates) // 2)
    while candidates and chunk >= 1:
        removed_any = False
        i = 0
        while i < len(candidates):
            group = candidates[i:i + chunk]
            trial = current.copy(stack=False)
            for sq in group:
                trial.remove_piece_at(sq)
            trial.castling_rights = trial.clean_castling_rights()
            if holds(trial):
                current = trial
                candidates = candidates[:i] + candidates[i + chunk:]
                removed_any = True
            else:
                i += chunk
        if chunk == 1 and not removed_any:
            break
        chunk = max(1, chunk // 2) if not removed_any or chunk > 1 else 1
    return current


def engine_holds(engine: chess.engine.SimpleEngine, killer: chess.Move, depth: int = 10, margin: int = 100):
    """True when `killer` still creates an advantage of `margin` centipawns over passing the turn."""

    def value(b: chess.Board, pov: chess.Color) -> int:
        return engine.analyse(b, chess.engine.Limit(depth=depth))["score"].pov(pov).score(mate_score=10000)

    def holds(b: chess.Board) -> bool:
        if not b.is_valid() or b.is_check() or killer not in b.legal_moves:
            return False
        after, passed = b.copy(stack=False), b.copy(stack=False)
        after.push(killer)
        passed.push(chess.Move.null())
        if not after.is_valid() or not passed.is_valid():
            return False
        return value(after, b.turn) - value(passed, b.turn) >= margin

    return holds


def kernel(board: chess.Board, killer: chess.Move, holds: Callable[[chess.Board], bool]) -> chess.Board:
    """The kernel of `board` (side to move about to play `killer`)."""
    after = board.copy(stack=False)
    after.push(killer)
    action = {killer.from_square, killer.to_square} | set(after.attacks(killer.to_square))
    protected = {sq for sq, p in board.piece_map().items() if p.piece_type == chess.KING} | {killer.from_square}
    far_first = sorted(board.piece_map(), key=lambda sq: -min(chess.square_distance(sq, a) for a in action))
    return reduce(board, holds, protected, far_first)


# ---------- the shape ----------

@dataclass(frozen=True)
class Signature:
    mover: int  # piece type that makes the move
    kind: str  # "mate" | "capture_check" | "check" | "capture" | "quiet"
    targets: tuple[int, ...]  # the opponent's pieces it attacks afterwards (not the king), most valuable first
    supported: bool  # another piece of the mover's side guards the square it lands on
    pin: bool  # afterwards an opponent piece is pinned to its king
    discovered: bool  # moving it uncovers an attack by another piece

    def key(self) -> str:
        """Same key, same pattern. Two or more valuable targets is a fork, whatever they are."""
        hits = "fork" if len([t for t in self.targets if VALUE[t] >= 3]) >= 2 else (NAMES[self.targets[0]] if self.targets else "-")
        flags = "".join(f for f, on in (("+support", self.supported), ("+pin", self.pin), ("+discovered", self.discovered)) if on)
        return f"{NAMES[self.mover]}:{self.kind}:{hits}{flags}"


def signature(board: chess.Board, killer: chess.Move) -> Signature:
    me, them = board.turn, not board.turn
    mover = board.piece_type_at(killer.from_square)
    after = board.copy(stack=False)
    after.push(killer)
    check, capture = after.is_check(), board.is_capture(killer)
    kind = ("mate" if after.is_checkmate() else "capture_check" if check and capture
            else "check" if check else "capture" if capture else "quiet")
    hit = [sq for sq in after.attacks(killer.to_square)
           if after.color_at(sq) == them and after.piece_type_at(sq) != chess.KING]
    targets = tuple(sorted((after.piece_type_at(sq) for sq in hit), key=lambda t: -VALUE[t]))
    supported = any(sq != killer.to_square for sq in after.attackers(me, killer.to_square))
    pinned_before = {sq for sq in chess.SQUARES if board.color_at(sq) == them and board.is_pinned(them, sq)}
    pin = any(after.color_at(sq) == them and after.piece_type_at(sq) != chess.KING and after.is_pinned(them, sq)
              and sq not in pinned_before for sq in chess.SQUARES)

    def attacked_by_others(b: chess.Board, moved_from: int, moved_to: int) -> set[int]:
        return {sq for sq in chess.SQUARES if b.color_at(sq) == them
                and any(a not in (moved_from, moved_to) for a in b.attackers(me, sq))}

    discovered = bool(attacked_by_others(after, killer.from_square, killer.to_square)
                      - attacked_by_others(board, killer.from_square, killer.to_square))
    return Signature(mover, kind, targets, supported, pin, discovered)


# ---------- what it wins ----------

def outcome(board: chess.Board, killer: chess.Move, engine: chess.engine.SimpleEngine, depth: int = 12, plies: int = 6) -> str:
    """What the punishing move wins, following the engine's line a few moves: "mate", the most
    valuable piece type won (net of what the mover gives back), or "position" when no material
    changes hands."""
    me = board.turn
    b = board.copy(stack=False)
    b.push(killer)
    info = engine.analyse(b, chess.engine.Limit(depth=depth))
    if info["score"].pov(me).is_mate() and info["score"].pov(me).mate() > 0:
        return "mate"
    line = [killer, *info.get("pv", [])[: plies - 1]]
    won, lost = [], []
    b = board.copy(stack=False)
    for mv in line:
        if not b.is_legal(mv):
            break
        if b.is_capture(mv):
            victim = chess.PAWN if b.is_en_passant(mv) else b.piece_type_at(mv.to_square)
            (won if b.turn == me else lost).append(victim)
        b.push(mv)
    balance = sum(VALUE[t] for t in won) - sum(VALUE[t] for t in lost)
    if balance <= 0 or not won:
        return "position"
    return NAMES[max(won, key=lambda t: VALUE[t])]


def family(sig: Signature) -> str:
    """The kind of pattern, as a chess player would name it."""
    if sig.kind == "mate":
        return "mate"
    if len([t for t in sig.targets if VALUE[t] >= 3]) >= 2:
        return "fork"
    if sig.discovered:
        return "discovered"
    if sig.pin:
        return "pin"
    if sig.kind in ("check", "capture_check"):
        return "check"
    if sig.kind == "capture":
        return "capture"
    return "threat"


# ---------- the pattern, as the coach names it ----------

def classify(board: chess.Board, killer: chess.Move, engine: chess.engine.SimpleEngine, depth: int = 12) -> dict:
    """The motif of the punishing move (the most telling one the motif detector finds) and what it
    wins: the piece it takes, the piece its threat takes, mate, promotion; else the engine's line."""
    from .motifs import MOTIFS, _Probe, describe_move

    probe = _Probe(engine, depth)
    san = board.san(killer)
    idea = describe_move(board, san, probe)
    order = [m for m in MOTIFS if m in idea.motifs and m not in ("quiet", "defense", "unpin", "prophylaxis", "queen_trade", "rooks_on_second")]
    motif = order[0] if order else "quiet"

    def taken(b: chess.Board, mv: chess.Move) -> str | None:
        if b.is_capture(mv):
            return NAMES[chess.PAWN if b.is_en_passant(mv) else b.piece_type_at(mv.to_square)]
        return None

    won = None
    if "mate" in idea.motifs:
        won = "mate"
    elif "promotion" in idea.motifs:
        won = "promotion"
    elif motif == "capture":
        won = taken(board, killer)
    elif idea.threat:
        after = board.copy(stack=False)
        after.push(killer)
        after.push(chess.Move.null())
        threat = after.parse_san(idea.threat)
        nxt = after.copy(stack=False)
        nxt.push(threat)
        won = "mate" if nxt.is_checkmate() else taken(after, threat) or ("promotion" if threat.promotion else None)
    if won is None:
        won = outcome(board, killer, engine, depth=depth, plies=10)
    return {"motif": motif, "won": won, "threat": idea.threat, "motifs": idea.motifs}


# ---------- what is in danger (the answer a flash drill expects) ----------

def danger(board: chess.Board, killer: chess.Move, c: dict) -> list[str]:
    """The squares of the player's pieces the punishing move puts in danger, in `board` (before it):
    the king when it mates or threatens mate, the piece it takes, the piece its threat takes, or the
    pieces it forks."""
    player = not board.turn
    king = board.king(player)
    if c.get("won") == "mate" and king is not None:
        return [chess.square_name(king)]
    if board.is_capture(killer):
        sq = killer.to_square
        if board.is_en_passant(killer):
            sq = chess.square(chess.square_file(killer.to_square), chess.square_rank(killer.from_square))
        return [chess.square_name(sq)]
    after = board.copy(stack=False)
    after.push(killer)
    if c.get("threat"):
        passed = after.copy(stack=False)
        passed.push(chess.Move.null())
        try:
            threat = passed.parse_san(c["threat"])
        except ValueError:
            threat = None
        if threat is not None and passed.is_capture(threat) and board.color_at(threat.to_square) == player:
            return [chess.square_name(threat.to_square)]
    hit = [sq for sq in after.attacks(killer.to_square)
           if after.color_at(sq) == player and after.piece_type_at(sq) != chess.KING and VALUE[after.piece_type_at(sq)] >= 3]
    return [chess.square_name(sq) for sq in sorted(hit, key=lambda s: -VALUE[after.piece_type_at(s)])]


ANALYSIS_VERSION = 3  # 2: the moves a drill accepts to punish and to defend; 3: a punishing move must beat passing


def good_moves(engine: chess.engine.SimpleEngine, board: chess.Board, within: int, depth: int = 12, n: int = 8) -> list[chess.Move]:
    """The moves within `within` centipawns of the best one: every answer a drill should accept, so a
    move as good as the engine's is never called wrong."""
    infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=n)
    scored = [(i["pv"][0], i["score"].pov(board.turn).score(mate_score=10000)) for i in infos if i.get("pv")]
    if not scored:
        return []
    best = max(s for _, s in scored)
    return [m for m, s in scored if best - s <= within]


def _move(board: chess.Board, m: chess.Move) -> dict:
    return {"san": board.san(m), "from": chess.square_name(m.from_square), "to": chess.square_name(m.to_square)}


def analyse_mistake(fen_before: str, played: str, killer_san: str, engine: chess.engine.SimpleEngine) -> dict:
    """Everything a flash drill needs about one mistake: the position the opponent faced, the kernel,
    the pattern and what was in danger; then the moves that punish it and the moves that would have
    held instead. {"status": "weak"} when no single move made the advantage."""
    before = chess.Board(fen_before)
    board = before.copy()
    mistake = board.push_san(played)
    killer = board.parse_san(killer_san)
    holds = engine_holds(engine, killer, depth=10, margin=100)
    if not holds(board):
        return {"status": "weak"}
    k = kernel(board, killer, holds)
    c = classify(k, killer, engine)
    # a punishing move is as good as the best one AND makes something of the mistake (beats passing)
    punish = [m for m in good_moves(engine, board, within=60) if m == killer or engine_holds(engine, m, depth=10, margin=100)(board)]
    defend = [m for m in good_moves(engine, before, within=50) if m != mistake]
    sq = lambda m: m.uci()[:4]  # noqa: E731 (promotions are judged by squares; the drill always queens)
    return {
        "status": "ok", "v": ANALYSIS_VERSION, "fen": board.fen(), "kernel": k.fen(),
        "killer": _move(board, killer),
        "motif": c["motif"], "won": c["won"], "danger": danger(k, killer, c), "pattern": f"{c['motif']}:{c['won']}",
        "punish_ok": sorted({sq(killer), *map(sq, punish)}),
        "fen_before": fen_before, "played": _move(before, mistake),
        "defend": {"best": _move(before, defend[0]), "ok": sorted(map(sq, defend))} if defend else None,
    }


# ---------- decoys: positions that look dangerous and aren't ----------

DECOY_VERSION = 1


def lures(board: chess.Board) -> list[str]:
    """The player's pieces (knight or more, not the king) that the side to move attacks: what makes a
    position look dangerous. The player is the side that just moved."""
    player = not board.turn
    hit = [sq for sq, p in board.piece_map().items()
           if p.color == player and p.piece_type != chess.KING and VALUE[p.piece_type] >= 3 and board.is_attacked_by(board.turn, sq)]
    return [chess.square_name(sq) for sq in sorted(hit, key=lambda s: -VALUE[board.piece_type_at(s)])]


def nothing_to_win(engine: chess.engine.SimpleEngine, board: chess.Board, depth: int = 10, margin: int = 70) -> bool:
    """True when the side to move has no move that does much better than passing: whatever looks
    attacked is safe. The margin stays well under the 100 a punishing move needs, so the two never blur."""
    if board.is_check() or board.is_game_over():
        return False
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    if not passed.is_valid():
        return False
    pov = board.turn
    best = engine.analyse(board, chess.engine.Limit(depth=depth))["score"].pov(pov).score(mate_score=10000)
    idle = engine.analyse(passed, chess.engine.Limit(depth=depth))["score"].pov(pov).score(mate_score=10000)
    return best - idle < margin


def find_decoys(sans: list[str], color: str, win_probs: list[float], engine: chess.engine.SimpleEngine,
                n: int = 2, skip: int = 12, tries: int = 12) -> list[dict]:
    """Up to `n` positions from one game, right after a sound move of the player's, where one of their
    pieces is attacked and yet nothing is in danger. They teach the eye not to cry wolf: a drill that
    always has an answer trains guessing, not seeing."""
    player = chess.WHITE if color == "white" else chess.BLACK
    board = chess.Board()
    candidates = []
    for ply, san in enumerate(sans, start=1):
        try:
            board.push_san(san)
        except ValueError:
            break
        if board.turn == player or ply < skip or ply >= len(win_probs) or board.is_check():
            continue
        if win_probs[ply - 1] - win_probs[ply] > 0.05 or not 0.05 <= win_probs[ply] <= 0.95:
            continue  # the move lost something, or the game was already decided
        lu = lures(board)
        if lu:
            candidates.append((ply, board.copy(stack=False), lu))
    step = max(1, len(candidates) // tries)  # spread the engine's time over the whole game
    out = []
    for ply, b, lu in candidates[::step][:tries]:
        if nothing_to_win(engine, b):
            out.append({"ply": ply, "fen": b.fen(), "lure": lu})
            if len(out) >= n:
                break
    return out
