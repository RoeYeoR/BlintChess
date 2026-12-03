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
FOCUS_THEMES = 3  # the weakest themes a day's new puzzles lean towards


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


def _theme_name(themes: list[str], L: i18n.Lang) -> str | None:
    main = [t for t in themes if t not in ("endgame_tactic", "defense")] or themes
    return L.t(f"theme.{main[0]}") if main else None


def chance_puzzle(record: dict, row: dict, L: i18n.Lang, now: float) -> dict | None:
    """A chance the player missed in a game (skills.scan), asked again: find the move that won (or held)."""
    if row.get("who") != "me" or row.get("found") or not row.get("fen") or not row.get("best"):
        return None
    board = chess.Board(row["fen"])
    try:
        move = board.parse_san(row["best"])
    except ValueError:
        return None
    themes = row.get("themes") or []
    main = [t for t in themes if t not in ("endgame_tactic", "defense")]
    ended = record.get("end_time")
    days = int((now - ended) // DAY) if ended is not None else 0
    return {
        "id": f"{record['game_id']}-c{row['ply']}",
        "fen": board.fen(),
        "orientation": "white" if board.turn == chess.WHITE else "black",
        "kind": "mine",
        "category": f"chance:{main[0] if main else row['kind']}",
        "name": _theme_name(themes, L) or L.t("pz.chance"),
        "themes": themes,
        "prompt": L.t("pz.prompt.chance" if row["kind"] == "attack" else "pz.prompt.hold"),
        "hint": fact_hint(board, move, L),
        "source": L.t("pz.source.today") if days <= 0 else L.n("pz.source", days),
        "answer": {
            "san": board.san(move),
            "from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square),
            "promotion": chess.piece_symbol(move.promotion) if move.promotion else None,
        },
        "solved": L.t("pz.solved.mine", san=board.san(move)),
        "game": game_ref(record, row["ply"]),
        "legal": legal_map(board),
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
        out, fens = [], set()
        for rec in self.store.records():  # newest games first
            chances = {c["ply"]: c for c in rec.get("tactics") or []}
            asked = set()
            for lesson in rec.get("lessons", []):
                p = puzzle_from(rec, lesson, L, now)
                if p is not None:
                    # its themes: the player's own chance at that move, or the opponent's right after it
                    at = lesson["ply"] + (1 if lesson["category"].startswith("allowed:") else 0)
                    p["themes"] = (chances.get(at) or {}).get("themes") or []
                    asked.add(lesson["ply"])
                    out.append(p)
            for row in rec.get("tactics") or []:
                if row.get("ply") in asked or row.get("fen") in fens:
                    continue  # already a puzzle from the same moment (or the very same position)
                p = chance_puzzle(rec, row, L, now)
                if p is not None:
                    fens.add(row["fen"])
                    out.append(p)
        return out

    def due(self, L: i18n.Lang, now: float | None = None, limit: int = PER_DAY, priority: list[str] | None = None) -> dict:
        """`priority`: the themes the player most needs (skills.priorities), most needed first. New puzzles
        that show one of them come before the rest, the most needed first; each says which theme it is for."""
        now = time.time() if now is None else now
        schedule = self.schedule()
        puzzles = self.all(L, now)
        state = lambda p: schedule.get(p["id"], {"box": 0, "due": 0})  # noqa: E731
        live = [p for p in puzzles if state(p)["box"] < LEARNED]
        due = [p for p in live if state(p)["due"] <= now]
        rank = {t: i for i, t in enumerate((priority or [])[:FOCUS_THEMES])}

        def need(p: dict) -> int:
            hits = [rank[t] for t in p.get("themes") or [] if t in rank]
            return min(hits) if hits else len(rank)

        for p in due:
            hits = sorted((rank[t], t) for t in p.get("themes") or [] if t in rank)
            if hits:
                p["focus_theme"] = {"theme": hits[0][1], "name": L.t(f"theme.{hits[0][1]}")}
        # Puzzles seen before come first (they are what repetition is for), then new ones: those for the
        # player's weakest themes first, then the newest games.
        due.sort(key=lambda p: (state(p)["box"] == 0, need(p) if state(p)["box"] == 0 else 0, state(p)["due"]))
        # among the new ones for weak themes, take turns between the themes (a fork, a pin, a fork...)
        seen_before = [p for p in due if state(p)["box"] != 0]
        focus = [p for p in due if state(p)["box"] == 0 and p.get("focus_theme")]
        rest = [p for p in due if state(p)["box"] == 0 and not p.get("focus_theme")]
        queues: dict[str, list[dict]] = {}
        for p in focus:
            queues.setdefault(p["focus_theme"]["theme"], []).append(p)
        turns = []
        while any(queues.values()):
            for q in queues.values():
                if q:
                    turns.append(q.pop(0))
        due = seen_before + turns + rest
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

    def for_theme(self, L: i18n.Lang, theme: str, n: int = 3, now: float | None = None,
                  puzzles: list[dict] | None = None) -> list[dict]:
        """Up to `n` puzzles that show `theme` and are not learned: those due again first, then new ones,
        then those coming back soonest (a week's theme is practised even on a day nothing of it is due)."""
        now = time.time() if now is None else now
        schedule = self.schedule()
        state = lambda p: schedule.get(p["id"], {"box": 0, "due": 0})  # noqa: E731
        mine = [p for p in (puzzles if puzzles is not None else self.all(L, now))
                if theme in (p.get("themes") or []) and state(p)["box"] < LEARNED]
        mine.sort(key=lambda p: (0 if state(p)["box"] and state(p)["due"] <= now else 1 if not state(p)["box"] else 2,
                                 state(p)["due"] or 0))
        return mine[:n]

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
