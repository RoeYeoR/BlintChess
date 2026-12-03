"""Personal puzzles: the player's own mistakes, asked again until they stick.

Every lesson with a clear answer becomes a puzzle from the player's own game:

    allowed:*   the position right after the player's mistake: find the
                opponent's punishing move (see the blind spot from the other side)
    missed:*    the position before it: find the move that held

Spaced repetition (a Leitner system): a puzzle starts in box 0 (due now).
Solved, it moves up a box and comes back later (1, 3, 7, then 21 days);
missed, it drops to box 1 and comes back tomorrow. Box 5 is learned and
leaves the rotation.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import chess

from . import db as dbs
from . import i18n
from .hints import fact_hint
from .moves import legal_map
from .profile import ProfileStore, game_ref

DAY = 86400
INTERVALS = {1: 1 * DAY, 2: 3 * DAY, 3: 7 * DAY, 4: 21 * DAY}  # box -> wait before the next try
LEARNED = 5
PER_DAY = 5  # a short daily set, not a grind


def puzzle_from(record: dict, lesson: dict, L: i18n.Lang, now: float) -> dict | None:
    """The puzzle a lesson makes, or None when it has no single clear answer."""
    if lesson.get("unique") is False or not lesson.get("fen_before"):
        return None
    board = chess.Board(lesson["fen_before"])
    me = "white" if board.turn == chess.WHITE else "black"
    category = lesson["category"]
    try:
        if category.startswith("allowed:"):
            if not lesson.get("killer"):
                return None
            board.push_san(lesson["played"])
            move, kind = board.parse_san(lesson["killer"]), "theirs"
            prompt = L.t("pz.prompt.theirs", played=lesson["played"])
        else:
            if not lesson.get("best"):
                return None
            move, kind = board.parse_san(lesson["best"]), "mine"
            prompt = L.t("pz.prompt.mine")
    except ValueError:
        return None
    ended = record.get("end_time")
    days = int((now - ended) // DAY) if ended is not None else 0
    return {
        "id": f"{record['game_id']}-{lesson['ply']}",
        "fen": board.fen(),
        "orientation": me,
        "kind": kind,
        "category": category,
        "name": L.t(f"cat.{category}"),
        "prompt": prompt,
        "hint": fact_hint(board, move, L),
        "source": L.t("pz.source.today") if days <= 0 else L.n("pz.source", days),
        "answer": {
            "san": board.san(move),
            "from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square),
            "promotion": chess.piece_symbol(move.promotion) if move.promotion else None,
        },
        "solved": L.t(f"pz.solved.{kind}", san=board.san(move)),
        "game": game_ref(record, lesson["ply"]),
        "legal": legal_map(board),  # where a piece may be dragged
    }


class PuzzleBook:
    """The schedule of every puzzle one person has seen (their own: `account`; without one, the player's)."""

    def __init__(self, root: Path, username: str, account: str | None = None):
        self.store = ProfileStore(root, username)
        self.path = self.store.dir.parent / "puzzles.json"  # where it was before the database
        self.db = self.store.db
        self.own = dbs.account_owner(account) if account else self.store.owner

    def schedule(self) -> dict:
        return self.db.get(self.own, "puzzles", self.path if self.own == self.store.owner else None, {})

    def _save(self, schedule: dict) -> None:
        self.db.put(self.own, "puzzles", schedule)

    def all(self, L: i18n.Lang, now: float) -> list[dict]:
        out = []
        for rec in self.store.records():  # newest games first
            for lesson in rec.get("lessons", []):
                p = puzzle_from(rec, lesson, L, now)
                if p is not None:
                    out.append(p)
        return out

    def due(self, L: i18n.Lang, now: float | None = None, limit: int = PER_DAY) -> dict:
        now = time.time() if now is None else now
        schedule = self.schedule()
        puzzles = self.all(L, now)
        state = lambda p: schedule.get(p["id"], {"box": 0, "due": 0})  # noqa: E731
        live = [p for p in puzzles if state(p)["box"] < LEARNED]
        due = [p for p in live if state(p)["due"] <= now]
        # Puzzles seen before come first (they are what repetition is for), then new ones, newest games first.
        due.sort(key=lambda p: (state(p)["box"] == 0, state(p)["due"]))
        upcoming = [state(p)["due"] for p in live if state(p)["due"] > now]
        for p in due[:limit]:  # what happened last time, for the line before the board
            s = schedule.get(p["id"]) or {}
            p["last"] = {"at": s["last"], "correct": s.get("last_correct")} if s.get("last") else None
        return {
            "puzzles": due[:limit],
            "due": len(due),
            "total": len(puzzles),
            "learned": sum(1 for p in puzzles if state(p)["box"] >= LEARNED),
            "next_due": min(upcoming) if upcoming else None,
        }

    def answer(self, puzzle_id: str, correct: bool, L: i18n.Lang, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        schedule = self.schedule()
        entry = schedule.get(puzzle_id, {"box": 0, "due": 0, "right": 0, "wrong": 0})
        if correct:
            entry["box"] = min(entry["box"] + 1, LEARNED)
            entry["right"] = entry.get("right", 0) + 1
        else:
            entry["box"] = 1
            entry["wrong"] = entry.get("wrong", 0) + 1
        entry["last"], entry["last_correct"] = now, correct  # for the weekly recap
        entry["log"] = [*entry.get("log", []), [now, bool(correct)]][-20:]  # every try, for the pattern's mastery
        wait = INTERVALS.get(entry["box"])
        entry["due"] = now + wait if wait else None
        schedule[puzzle_id] = entry
        self._save(schedule)
        if entry["box"] >= LEARNED:
            text = L.t("pz.learned")
        else:
            text = L.n("pz.back_in", round(wait / DAY))
        return {"box": entry["box"], "due": entry["due"], "learned": entry["box"] >= LEARNED, "text": text}
