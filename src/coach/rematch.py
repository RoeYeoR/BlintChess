"""Play the decisive moment again, against Stockfish at the player's level.

Stateless: the extension sends the starting position and every move so far;
the server checks they are legal, lets a strength-limited Stockfish reply,
and judges the player's last move with a full-strength one. The extension
never needs a chess library: it gets the legal moves for the next turn.
"""

from __future__ import annotations

import threading

import chess
import chess.engine

from .winprob import win_prob
from .models import Eval

PLAYER_MOVES = 10  # the rematch covers this many of the player's moves
JUDGE_DEPTH = 12
REPLY_TIME = 0.15  # seconds per engine reply
MIN_ELO = 1320  # Stockfish's lowest UCI_Elo; weaker players get Skill Level instead
# Win-chance drop of the player's move against the engine's best (same scale as the review).
JUDGE = (("mistake", 0.15), ("inaccuracy", 0.07))


def strength(rating: int | None) -> dict:
    """Stockfish options that play roughly like a player of this rating."""
    rating = rating or 1500
    if rating >= MIN_ELO:
        return {"UCI_LimitStrength": True, "UCI_Elo": min(rating, 3190), "Skill Level": 20}
    return {"UCI_LimitStrength": False, "Skill Level": max(0, min(20, (rating - 500) // 60))}


class Engines:
    """Two long-lived engines: a full-strength judge and a strength-limited opponent."""

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        self.judge: chess.engine.SimpleEngine | None = None
        self.opponent: chess.engine.SimpleEngine | None = None

    def _ensure(self) -> None:
        if self.judge is None:
            self.judge = chess.engine.SimpleEngine.popen_uci(self.path)
        if self.opponent is None:
            self.opponent = chess.engine.SimpleEngine.popen_uci(self.path)


def _value(engine, board: chess.Board, me: chess.Color) -> float:
    """The player's win chance in this position, by the full-strength engine."""
    if board.is_game_over():
        outcome = board.outcome()
        return 0.5 if outcome.winner is None else (1.0 if outcome.winner == me else 0.0)
    score = engine.analyse(board, chess.engine.Limit(depth=JUDGE_DEPTH))["score"].white()
    return win_prob(Eval(cp=score.score(), mate=score.mate()), me)


def _legal(board: chess.Board) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for m in board.legal_moves:
        out.setdefault(chess.square_name(m.from_square), []).append(chess.square_name(m.to_square))
    return out


def _ref(board: chess.Board, move: chess.Move) -> dict:
    return {"uci": move.uci(), "san": board.san(move), "from": chess.square_name(move.from_square), "to": chess.square_name(move.to_square)}


def play(engines: Engines, fen: str, moves: list[str], rating: int | None = None) -> dict:
    """Apply the player's moves (with the engine's replies in between), then reply to the last one."""
    start = chess.Board(fen)
    me = start.turn
    board = start.copy()
    for uci in moves:
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise ValueError(f"illegal move {uci}")
        board.push(move)
    mine = sum(1 for i in range(len(moves)) if i % 2 == 0)  # the player moves first, then they alternate

    with engines.lock:
        engines._ensure()
        judged = None
        if moves and board.turn != me:
            # Judge the player's last move against the best move in the position before it.
            before = board.copy()
            last = before.pop()
            best = engines.judge.play(before, chess.engine.Limit(depth=JUDGE_DEPTH)).move
            after_best = before.copy()
            after_best.push(best)
            drop = _value(engines.judge, after_best, me) - _value(engines.judge, board, me)
            kind = next((name for name, gap in JUDGE if drop >= gap), "good")
            judged = {"move": _ref(before, last), "kind": kind, "best": _ref(before, best) if kind != "good" else None}

        reply = None
        if board.turn != me and not board.is_game_over() and mine <= PLAYER_MOVES:
            engines.opponent.configure(strength(rating))
            move = engines.opponent.play(board, chess.engine.Limit(time=REPLY_TIME)).move
            reply = _ref(board, move)
            board.push(move)
        win = _value(engines.judge, board, me)

    over = board.is_game_over() or mine >= PLAYER_MOVES
    return {
        "fen": board.fen(),
        "moves": [m.uci() for m in board.move_stack],
        "judged": judged,
        "reply": reply,
        "win": round(win, 3),
        "legal": {} if over else _legal(board),
        "player_moves": mine,
        "over": over,
        "result": board.result(claim_draw=True) if board.is_game_over() else None,
    }
