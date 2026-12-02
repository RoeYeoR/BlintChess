"""Blint's accessories, earned only by real improvement.

Each accessory stands for a habit the coach can measure, never for time
spent or games played:

    glasses    5 of the player's own puzzles learned (spaced repetition done)
    headband   a blind spot that is fading (fewer in the recent half of games)
    star       3 pre-game missions kept
    crown      5 games in a row without the player's top blind spot

Once earned, an accessory stays: a bad week doesn't take it away.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import db as dbs
from . import i18n
from .profile import ProfileStore, WINDOW, blind_spots
from .puzzles import LEARNED, PuzzleBook

GEAR = ("glasses", "headband", "star", "crown")
GOALS = {"glasses": 5, "star": 3, "crown": 5}


class Wardrobe:
    """Earned accessories and kept missions, per player."""

    def __init__(self, root: Path, username: str, account: str | None = None):
        self.store = ProfileStore(root, username)
        self.root, self.username, self.account = root, username, account
        self.dir = self.store.dir.parent  # where the files were before the database
        self.db = self.store.db
        self.own = dbs.account_owner(account) if account else self.store.owner

    def _load(self, name: str) -> dict:
        legacy = self.dir / name if self.own == self.store.owner else None
        return self.db.get(self.own, name.removesuffix(".json"), legacy, {})

    def _save(self, name: str, data: dict) -> None:
        self.db.put(self.own, name.removesuffix(".json"), data)

    def missions(self) -> dict:
        """game id -> {"done", "at"} (older files stored just the bool)."""
        return {k: v if isinstance(v, dict) else {"done": v, "at": 0} for k, v in self._load("missions.json").items()}

    def record_mission(self, game_id: str, done: bool, now: float | None = None) -> None:
        missions = self.missions()
        missions[game_id] = {"done": done, "at": time.time() if now is None else now}
        self._save("missions.json", missions)

    def progress(self) -> dict[str, tuple[int, int | None]]:
        """How far the player is toward each accessory: (current, goal); goal None means yes/no."""
        records = self.store.records()
        schedule = PuzzleBook(self.root, self.username, self.account).schedule()
        learned = sum(1 for e in schedule.values() if e.get("box", 0) >= LEARNED)
        fading = any(s["trend"] == "better" for s in blind_spots(records[:WINDOW], i18n.DEFAULT)) if records else False
        kept = sum(1 for m in self.missions().values() if m["done"])
        clean = 0
        if len(records) >= 10:
            older = blind_spots(records[5: 5 + WINDOW], i18n.DEFAULT)
            top = older[0]["category"] if older else None
            for rec in records:
                if top is None or any(x["category"] == top for x in rec.get("lessons", [])):
                    break
                clean += 1
        return {
            "glasses": (learned, GOALS["glasses"]),
            "headband": (1 if fading else 0, None),
            "star": (kept, GOALS["star"]),
            "crown": (clean, GOALS["crown"]),
        }

    def gear(self, L: i18n.Lang, now: float | None = None) -> list[dict]:
        """Every accessory with its progress; newly met goals are earned for good."""
        now = time.time() if now is None else now
        earned = self._load("gear.json")
        progress = self.progress()
        changed = False
        out = []
        for name in GEAR:
            current, goal = progress[name]
            if name not in earned and current >= (goal or 1):
                earned[name] = now
                changed = True
            out.append({
                "id": name,
                "name": L.t(f"gear.{name}.name"),
                "why": L.t(f"gear.{name}.why"),
                "earned": name in earned,
                "earned_at": earned.get(name),
                "progress": None if goal is None else f"{min(current, goal)}/{goal}",
            })
        if changed:
            self._save("gear.json", earned)
        return out
