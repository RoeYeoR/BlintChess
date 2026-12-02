"""The engine's evaluations, kept in the database so no position is analysed twice.

analysis.evaluate() already takes a cache (a dict keyed by the position's EPD, which ignores move
counters, so transpositions share an entry). This is that dict, backed by the engine_cache table: the
same opening positions, a review in another language, or a game analysed again after a restart cost no
engine time. An entry is valid only for the same search setting and the same engine, both part of its key.
"""

from __future__ import annotations

import dataclasses
import json
import time
from collections.abc import MutableMapping
from pathlib import Path

from . import db as dbs
from .models import Eval


def engine_id(path: str) -> str:
    """Which engine: its file name and size (a new Stockfish build is a new engine)."""
    p = Path(path)
    try:
        return f"{p.name}:{p.stat().st_size}"
    except OSError:
        return p.name


class EngineCache(MutableMapping):
    def __init__(self, db: dbs.Database, setting: str, engine: str):
        self.db, self.setting, self.engine = db, setting, engine
        self.hits = self.misses = 0
        self._mem: dict[str, Eval] = {}

    def __getitem__(self, fen: str) -> Eval:
        if fen in self._mem:
            return self._mem[fen]
        row = self.db.one("SELECT result FROM engine_cache WHERE fen=? AND setting=? AND engine=?", (fen, self.setting, self.engine))
        if row is None:
            raise KeyError(fen)
        d = json.loads(row["result"])
        ev = Eval(**{**d, "best_line": tuple(d.get("best_line") or ())})
        self._mem[fen] = ev
        return ev

    def __contains__(self, fen: object) -> bool:
        try:
            self[fen]  # type: ignore[index]
        except KeyError:
            self.misses += 1
            return False
        self.hits += 1
        return True

    def __setitem__(self, fen: str, ev: Eval) -> None:
        self._mem[fen] = ev
        with self.db.tx() as c:
            c.execute("INSERT OR REPLACE INTO engine_cache VALUES (?,?,?,?,?)",
                      (fen, self.setting, self.engine, json.dumps(dataclasses.asdict(ev)), time.time()))

    def __delitem__(self, fen: str) -> None:
        self._mem.pop(fen, None)
        with self.db.tx() as c:
            c.execute("DELETE FROM engine_cache WHERE fen=? AND setting=? AND engine=?", (fen, self.setting, self.engine))

    def __iter__(self):
        return iter(r["fen"] for r in self.db.all("SELECT fen FROM engine_cache WHERE setting=? AND engine=?", (self.setting, self.engine)))

    def __len__(self) -> int:
        return self.db.one("SELECT COUNT(*) n FROM engine_cache WHERE setting=? AND engine=?", (self.setting, self.engine))["n"]
