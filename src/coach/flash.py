"""Flash drills: train the eye on the player's own patterns.

A position from one of the player's games appears for two seconds; the player taps the piece in
danger. Not "find the best move" but "see it": recognition, fast. Every drill comes from a real
mistake, reduced to its kernel (patterns.py), so after each answer the player sees the shape.

The store keeps, per player, the analysis of each mistake (patterns.json, built once in the
background) and every answer (flash.json), from which the intuition score is drawn: how often the
danger is seen, and how fast.
"""

from __future__ import annotations

import json
import random
import statistics
import time
from pathlib import Path

import chess

from . import db as dbs
from . import i18n
from . import mastery
from .moves import legal_map
from .patterns import ANALYSIS_VERSION, DECOY_VERSION
from .recurrence import SCAN_VERSION
from . import transfer as transfer_mod
from .profile import _NAME_RE, game_ref

DAY = 86400
TYPES = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK, "queen": chess.QUEEN}


def pattern_name(motif: str, won: str, L: i18n.Lang) -> str:
    """A pattern as a coach would call it: what kind of move, and what it wins."""
    if won == "mate":
        return L.t(f"pat.mate.{motif}" if f"pat.mate.{motif}" in L.strings else "pat.mate.other")
    if won == "promotion":
        return L.t("pat.promotion")
    if won not in TYPES:
        return L.t("pat.position")
    t = TYPES[won]
    key = f"pat.{motif}" if f"pat.{motif}" in L.strings else "pat.other"
    return L.t(key, piece=L.piece(t), the=L.the(t))


class FlashBook:
    """A player's analysed mistakes, decoys and scans (shared: derived from public games), and one
    person's answers (their own: `account`; without one, the player's, as before accounts)."""

    def __init__(self, root: Path, username: str, account: str | None = None):
        name = username.lower()
        if not _NAME_RE.match(name):
            raise ValueError("invalid username")
        self.db = dbs.for_root(root)
        self.shared = dbs.user_owner(name)
        self.own = dbs.account_owner(account) if account else self.shared
        self.dir = root / "profiles" / name
        self.analyses_path = self.dir / "patterns.json"
        self.answers_path = self.dir / "flash.json"
        self.decoys_path = self.dir / "decoys.json"
        self.scans_path = self.dir / "scans.json"

    # ---------- the analysis of each mistake ----------

    def analyses(self) -> dict:
        return self.db.get(self.shared, "patterns", self.analyses_path, {})

    def pending(self, records: list[dict]) -> list[tuple[str, dict]]:
        """Mistakes with a punishing move that haven't been analysed yet (or were analysed by an older
        version that knew less), newest games first."""
        done = self.analyses()
        out = []
        for rec in records:
            for lesson in rec.get("lessons", []):
                lid = f"{rec['game_id']}-{lesson['ply']}"
                old = lid in done and done[lid].get("status") == "ok" and done[lid].get("v") != ANALYSIS_VERSION
                if (lid not in done or old) and lesson.get("killer") and lesson.get("fen_before"):
                    out.append((lid, lesson))
        return out

    def save_analysis(self, lesson_id: str, analysis: dict) -> None:
        data = self.analyses()
        data[lesson_id] = analysis
        self.db.put(self.shared, "patterns", data)

    # ---------- decoys: safe positions from the same games ----------

    def decoys(self) -> dict:
        return self.db.get(self.shared, "decoys", self.decoys_path, {})

    def pending_decoys(self, records: list[dict], reviews: Path) -> list[str]:
        """Games whose safe positions haven't been looked for yet (only games with a stored review,
        which has every move)."""
        done = self.decoys()
        return [r["game_id"] for r in records
                if done.get(r["game_id"], {}).get("v") != DECOY_VERSION and (reviews / f"{r['game_id']}.json").exists()]

    def save_decoys(self, game_id: str, items: list[dict]) -> None:
        data = self.decoys()
        data[game_id] = {"v": DECOY_VERSION, "items": items}
        self.db.put(self.shared, "decoys", data)

    # ---------- scans: the traps in every move of the player's (recurrence.py) ----------

    def scans(self) -> dict:
        return self.db.get(self.shared, "scans", self.scans_path, {})

    def pending_scans(self, records: list[dict], reviews: Path) -> list[str]:
        done = self.scans()
        return [r["game_id"] for r in records
                if done.get(r["game_id"], {}).get("v") != SCAN_VERSION and (reviews / f"{r['game_id']}.json").exists()]

    def save_scan(self, game_id: str, plies: list[dict]) -> None:
        data = self.scans()
        data[game_id] = {"v": SCAN_VERSION, "plies": plies}
        self.db.put(self.shared, "scans", data)

    def known_patterns(self, game_id: str) -> dict[int, str]:
        """The patterns of this game's analysed mistakes, by ply."""
        out = {}
        for lid, a in self.analyses().items():
            gid, _, ply = lid.partition("-")
            if gid == game_id and ply.isdigit() and a.get("status") == "ok" and a.get("won") in (*TYPES, "mate", "promotion"):
                out[int(ply)] = a["pattern"]
        return out

    # ---------- answers and the score ----------

    def answers(self) -> list[dict]:
        # a person's own answers; the old file belonged to the player and is read only without an account
        return self.db.get(self.own, "flash", self.answers_path if self.own == self.shared else None, [])

    def record(self, drill_id: str, correct: bool, ms: int, now: float | None = None, stages: dict | None = None) -> dict:
        """One answer: whether the danger was seen and how fast, and, when the drill went on, whether the
        punishing move (`threat`) and a move that held (`defend`) were found."""
        data = self.answers()
        row = {"id": drill_id, "correct": bool(correct), "ms": int(ms), "at": now if now is not None else time.time()}
        row.update({k: bool(v) for k, v in (stages or {}).items() if k in ("threat", "defend", "transfer") and v is not None})
        data.append(row)
        self.db.put(self.own, "flash", data)
        return self.score()

    def score(self) -> dict:
        """The intuition score: the share of dangers seen and the median time to see them, over the
        last 30 answers, and the same per day for the history."""
        data = self.answers()

        def summary(rows: list[dict]) -> dict:
            right = [r for r in rows if r["correct"]]
            return {"n": len(rows), "accuracy": round(len(right) / len(rows), 2) if rows else None,
                    "median_ms": int(statistics.median(r["ms"] for r in right)) if right else None}

        days: dict[int, list[dict]] = {}
        for r in data:
            days.setdefault(int(r["at"] // DAY), []).append(r)
        return {"recent": summary(data[-30:]), "history": [{"day": d, **summary(rows)} for d, rows in sorted(days.items())][-14:]}

    # ---------- today's drills ----------

    def drills(self, records: list[dict], L: i18n.Lang, n: int = 10, now: float | None = None,
               pattern: str | None = None, transfers: dict | None = None, due_only: bool = False) -> list[dict]:
        """Up to `n` drills, one per mistake: the ones due back come first (the longest overdue first),
        then ones not seen yet, newest games first; then, unless `due_only` (the day's session), the rest.
        Each says why it is there: "due" or "new" (mastery.py has the dates)."""
        now = now if now is not None else time.time()
        analyses = self.analyses()
        answers = self.answers()
        states = mastery.drill_states(answers)
        last: dict[str, dict] = {}
        times: dict[str, int] = {}
        for a in answers:
            last[a["id"]] = a
            times[a["id"]] = times.get(a["id"], 0) + 1
        out = []
        for rec in records:
            for lesson in rec.get("lessons", []):
                lid = f"{rec['game_id']}-{lesson['ply']}"
                a = analyses.get(lid)
                if not a or a.get("status") != "ok" or not a.get("danger") or a.get("won") not in (*TYPES, "mate", "promotion"):
                    continue
                if pattern and a.get("pattern") != pattern:
                    continue
                prev = last.get(lid)
                st = states.get(lid) or {"seen": False}
                # 0: due back (the longest overdue first); 1: never seen (newest games first); 2: not due yet
                rank = 1 if not st["seen"] else 0 if st["due"] <= now else 2
                if due_only and rank == 2:
                    continue
                days = int((now - (rec.get("end_time") or now)) // DAY)
                order = st["due"] if rank == 0 else -(rec.get("end_time") or 0)
                out.append((rank, order, {
                    "why": "due" if rank == 0 else "new" if rank == 1 else "early",
                    "box": st.get("box", 0),
                    "id": lid,
                    "fen": a["fen"],
                    "kernel": a["kernel"],
                    "orientation": rec.get("color", "white"),
                    "killer": a["killer"],
                    "danger": a["danger"],
                    "pattern": a["pattern"],
                    "name": pattern_name(a["motif"], a["won"], L),
                    "source": L.t("pz.source.today") if days <= 0 else L.n("pz.source", days),
                    "game": game_ref(rec, lesson["ply"]),
                    "last": {k: prev[k] for k in ("at", "correct", "ms")} if prev else None,
                    # the next two stages, when the analysis is recent enough to have them
                    "punish": a.get("punish_ok"),
                    "before": a.get("fen_before"),
                    # where a piece may be dragged: the punishing move (this position), the defence (one before)
                    "legal": legal_map(a["fen"]),
                    "legal_before": legal_map(a.get("fen_before")),
                    "played": a.get("played"),
                    "defend": a.get("defend"),
                    # the last stage: the same pattern in a position the player has never seen
                    "transfer": transfer_mod.pick(a["pattern"], times.get(lid, 0), transfers),
                }))
        out.sort(key=lambda x: (x[0], x[1]))
        real = [d for _, _, d in out[:n]]
        if pattern or len(real) < 3:
            return real
        safe = self._safe_drills(records, last, L, now)[:max(1, n // 5)]
        if not safe:
            return real
        # one in five says "nothing here", at places that change every day so they can't be learned
        real = real[:n - len(safe)]
        rng = random.Random(int(now // DAY))
        for d in safe:
            real.insert(rng.randint(1, len(real)), d)
        return real

    def _safe_drills(self, records: list[dict], last: dict, L: i18n.Lang, now: float) -> list[dict]:
        decoys = self.decoys()
        out = []
        for rec in records:
            for item in decoys.get(rec["game_id"], {}).get("items", []):
                did = f"{rec['game_id']}-s{item['ply']}"
                prev = last.get(did)
                rank = 1 if prev is None else (0 if not prev["correct"] else 2)
                days = int((now - (rec.get("end_time") or now)) // DAY)
                out.append((rank, -(rec.get("end_time") or 0), {
                    "id": did, "safe": True, "fen": item["fen"], "kernel": None,
                    "orientation": rec.get("color", "white"), "danger": [], "lure": item["lure"],
                    "name": L.t("pat.safe"),
                    "source": L.t("pz.source.today") if days <= 0 else L.n("pz.source", days),
                    "game": game_ref(rec, item["ply"]),
                    "last": {k: prev[k] for k in ("at", "correct", "ms")} if prev else None,
                }))
        out.sort(key=lambda x: (x[0], x[1]))
        return [d for _, _, d in out]


def atlas(book: FlashBook, records: list[dict], L: i18n.Lang, now: float | None = None) -> list[dict]:
    """The player's patterns: each one with how often it cost them (mistakes, games), when it last
    happened, how well they recognise it in flash drills, and a kernel from the latest game as its face."""
    now = now if now is not None else time.time()
    analyses = book.analyses()
    answers = book.answers()
    groups: dict[str, dict] = {}
    for rec in records:  # newest first
        for lesson in rec.get("lessons", []):
            lid = f"{rec['game_id']}-{lesson['ply']}"
            a = analyses.get(lid)
            if not a or a.get("status") != "ok" or a.get("won") not in (*TYPES, "mate", "promotion"):
                continue
            g = groups.setdefault(a["pattern"], {
                "pattern": a["pattern"], "name": pattern_name(a["motif"], a["won"], L), "ids": [], "games": set(),
                "last_seen": int((now - (rec.get("end_time") or now)) // DAY),
                "example": {"kernel": a["kernel"], "killer": a["killer"], "orientation": rec.get("color", "white"),
                            "danger": a.get("danger", [])},
            })
            g["ids"].append(lid)
            g["games"].add(rec["game_id"])
    out = []
    for g in groups.values():
        mine = [x for x in answers if x["id"] in set(g["ids"])]
        right = [x for x in mine if x["correct"]]
        out.append({
            "pattern": g["pattern"], "name": g["name"], "count": len(g["ids"]), "games": len(g["games"]),
            "last_seen": g["last_seen"], "example": g["example"],
            "recognition": {"n": len(mine), "right": len(right),
                            "median_ms": int(statistics.median(x["ms"] for x in right)) if right else None},
        })
    return sorted(out, key=lambda g: (-g["count"], g["last_seen"]))
