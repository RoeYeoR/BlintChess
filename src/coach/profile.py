"""The player's blind spots: the same kind of mistake, counted across games.

Every analysed game leaves a small record (who played what, the result, and
its lessons from lessons.py). The profile counts lesson categories over the
last games and says, in the player's language:

- the blind spots, most frequent first, with whether they are fading;
- one focus for the next game (the habit that would have saved most games);
- when the mistakes happen (which moves, and whether time was short);
- for one game, what Blint "remembers": whether this mistake is a pattern.

Plain counting over stored records: no engine and no language model here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import chess

from . import clock as clocks
from . import db as dbs
from . import i18n
from .lessons import CATEGORIES
from .review import parse_time_control

WINDOW = 20  # the profile looks at this many recent games
TAKEAWAY = {
    "allowed:mate": "take.mate", "allowed:fork": "take.fork", "allowed:hanging": "take.hanging",
    "allowed:check": "take.check", "allowed:quiet": "take.quiet", "allowed:trapped": "take.trapped",
    "allowed:threat": "take.threat", "allowed:pawn": "take.pawn", "allowed:other": "take.other",
    "missed:forcing": "take.mine_forcing", "missed:quiet": "take.mine_quiet",
}
BUCKETS = ((1, 10), (11, 20), (21, 30), (31, 999))
_NAME_RE = re.compile(r"^(?:lichess\.)?[a-z0-9_-]{2,50}$")  # a Lichess player: lichess.<name>
_ID_RE = re.compile(r"^(?:\d{5,20}|[A-Za-z0-9]{8})$")  # chess.com or Lichess


def outcome(result: str, color: str) -> str:
    if result == "1/2-1/2":
        return "draw"
    return "win" if (result == "1-0") == (color == "white") else "loss"


class ProfileStore:
    """One record per analysed game, per player, in the database (games analysed before it are read from
    their old files until they are saved again). Shared: it is derived from the player's public games."""

    def __init__(self, root: Path, username: str):
        name = username.lower()
        if not _NAME_RE.match(name):
            raise ValueError("invalid username")
        self.username = name
        self.dir = root / "profiles" / name / "games"  # where the files were
        self.db = dbs.for_root(root)
        self.owner = dbs.user_owner(name)

    def has(self, game_id: str) -> bool:
        return self.db.has(self.owner, f"game:{game_id}", self.dir / f"{game_id}.json")

    def save(self, game_id: str, record: dict) -> None:
        if not _ID_RE.match(game_id):
            raise ValueError("invalid game id")
        self.db.put(self.owner, f"game:{game_id}", {**record, "game_id": game_id})

    def records(self) -> list[dict]:
        """Every stored game, newest first."""
        out = {n.split(":", 1)[1]: rec for n, rec in self.db.docs(self.owner, "game:").items()}
        if self.dir.exists():
            for p in self.dir.glob("*.json"):
                if p.stem not in out:
                    out[p.stem] = json.loads(p.read_text(encoding="utf-8"))
        return sorted(out.values(), key=lambda r: r.get("end_time") or 0, reverse=True)


def record(*, color: str, result: str, end_time: float, lessons: list[dict],
           time_control: str | None = None, time_class: str | None = None, clock: dict | None = None,
           opponent: str | None = None, tactics: list[dict] | None = None, facts: dict | None = None) -> dict:
    return {
        "color": color, "result": result, "outcome": outcome(result, color), "end_time": end_time,
        "time_control": time_control, "time_class": time_class, "lessons": lessons, "clock": clock,
        "opponent": opponent, "tactics": tactics, "facts": facts,
    }


def move_label(ply: int) -> str:
    """The move a ply belongs to, as a player reads it: ply 23 -> "12.", ply 24 -> "12..."."""
    return f"{(ply + 1) // 2}{'.' if ply % 2 else '...'}"


def game_ref(rec: dict, ply: int) -> dict:
    """Which game a position comes from, for the line above every board: so a drill is never an
    anonymous position but a moment of the player's own game, against someone, on some day."""
    return {"game_id": rec.get("game_id"), "ply": ply, "opponent": rec.get("opponent"), "move": move_label(ply),
            "outcome": rec.get("outcome"), "color": rec.get("color"), "end_time": rec.get("end_time"), "time_class": rec.get("time_class")}


def recurring(records: list[dict], game_id: str) -> dict[int, dict]:
    """For each mistake of one game: the other games where the same kind of mistake cost the player,
    newest first, each with the moment it happened. Generic kinds ("...:other") are left out: they
    would link games that only share having a mistake."""
    mine = next((r for r in records if r.get("game_id") == game_id), None)
    if mine is None:
        return {}
    out: dict[int, dict] = {}
    for lesson in mine.get("lessons", []):
        c = lesson.get("category") or ""
        if not c or c.endswith(":other"):
            continue
        games = []
        for r in records:  # newest first
            if r.get("game_id") == game_id:
                continue
            hit = next((x for x in r.get("lessons", []) if x.get("category") == c), None)
            if hit is not None:
                games.append(game_ref(r, hit["ply"]))
        if games:
            out[lesson["ply"]] = {"category": c, "games": games}
    return out


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _trend(games_with: set[int], g: int) -> str | None:
    """Fading or coming back: the recent half of the games against the older half."""
    if g < 8:
        return None
    half = g // 2
    recent = sum(1 for i in games_with if i < half)
    older = len(games_with) - recent
    r_rate, o_rate = recent / half, older / (g - half)
    if older >= 2 and r_rate <= o_rate / 2:
        return "better"
    if recent >= 2 and r_rate >= 2 * o_rate:
        return "worse"
    return None


def blind_spots(recs: list[dict], L: i18n.Lang) -> list[dict]:
    g = len(recs)
    found: dict[str, dict] = {}
    for i, rec in enumerate(recs):
        for lesson in rec.get("lessons", []):
            c = lesson["category"]
            if c not in CATEGORIES:
                continue
            spot = found.setdefault(c, {"games": set(), "count": 0, "example": None})
            spot["games"].add(i)
            spot["count"] += 1
            if spot["example"] is None:  # records are newest first
                spot["example"] = {"game_id": rec.get("game_id"), **{k: lesson.get(k) for k in ("fen_before", "played", "best", "killer", "move_label")}}
    ranked = sorted(found.items(), key=lambda kv: (len(kv[1]["games"]), kv[1]["count"]), reverse=True)
    return [
        {
            "category": c,
            "name": L.t(f"cat.{c}"),
            "games": len(s["games"]),
            "mistakes": s["count"],
            "share": round(len(s["games"]) / g, 2),
            "last_seen": min(s["games"]),  # 0: the latest game
            "trend": _trend(s["games"], g),
            "focus": L.t(TAKEAWAY[c]),
            "example": s["example"],
        }
        for c, s in ranked
    ]


def insights(recs: list[dict], L: i18n.Lang) -> list[str]:
    """When the mistakes happen: on which moves (time is clock.insights' job, with think times)."""
    lessons = [(rec, x) for rec in recs for x in rec.get("lessons", [])]
    out = []
    if len(lessons) >= 5:
        counts = {b: sum(1 for _, x in lessons if b[0] <= x["move_number"] <= b[1]) for b in BUCKETS}
        (lo, hi), n = max(counts.items(), key=lambda kv: kv[1])
        if n / len(lessons) >= 0.4:
            span = f"{lo}+" if hi == 999 else f"{lo}–{hi}"
            out.append(L.t("when.moves", pct=_pct(n / len(lessons)), range=span))
    # Records from before think times existed: the share of mistakes made with time to spare.
    if not any(rec.get("clock") for rec, _ in lessons):
        timed = [(x["clock_left_s"], parse_time_control(rec.get("time_control"))) for rec, x in lessons]
        timed = [(c, base) for c, base in timed if c is not None and base]
        if len(timed) >= 5:
            relaxed = sum(1 for c, base in timed if c / base > 0.5) / len(timed)
            if relaxed >= 0.6:
                out.append(L.t("when.clock", pct=_pct(relaxed)))
    return out


def memory(records: list[dict], game_id: str, L: i18n.Lang, window: int = WINDOW) -> dict | None:
    """What the coach remembers about this game's main mistake from the games before it."""
    j = next((i for i, r in enumerate(records) if r.get("game_id") == game_id), None)
    if j is None or not records[j].get("lessons"):
        return None
    recs = records[j: j + window]
    category = records[j]["lessons"][0]["category"]
    hits = [i for i, r in enumerate(recs) if any(x["category"] == category for x in r.get("lessons", []))]
    lines = []
    if len(hits) >= 2:
        lines.append(L.t("mem.repeat", k=len(hits), g=len(recs)))
        top = blind_spots(recs, L)
        if top and top[0]["category"] == category:
            lines.append(L.t("mem.top"))
        gap = hits[1] - 1  # games between this one and the previous time
        if gap >= 4:
            lines.append(L.t("mem.gap", n=gap))
    elif len(recs) >= 5:
        lines.append(L.t("mem.new", g=len(recs) - 1))
    if not lines:
        return None
    return {"category": category, "name": L.t(f"cat.{category}"), "count": len(hits), "games": len(recs), "text": " ".join(lines)}


def _focus(spots: list[dict]) -> dict | None:
    """The habit to work on next: the most frequent blind spot that is not already fading."""
    pick = next((s for s in spots if s["trend"] != "better"), spots[0] if spots else None)
    return {"category": pick["category"], "name": pick["name"], "text": pick["focus"]} if pick else None


def build(records: list[dict], L: i18n.Lang = i18n.DEFAULT, game_id: str | None = None, window: int = WINDOW,
          mission: str | None = None) -> dict:
    recs = records[:window]
    spots = blind_spots(recs, L) if recs else []
    return {
        "games": len(recs),
        "mistakes": sum(len(r.get("lessons", [])) for r in recs),
        "record": {o: sum(1 for r in recs if r.get("outcome") == o) for o in ("win", "draw", "loss")},
        "blind_spots": spots[:3],
        "focus": _focus(spots),
        "insights": insights(recs, L),
        "clock": clocks.insights(recs, L),
        "memory": memory(records, game_id, L, window) if game_id else None,
        "mission": mission_result(records, game_id, mission, L) if game_id and mission else None,
    }


# ---------- before the next game, and after it ----------

GREETINGS = 3  # variants of the briefing's opening line, rotated by day so it doesn't get stale


def _side_of(fen: str) -> str:
    return "white" if fen.split()[1] == "w" else "black"


def warmup(spot: dict, L: i18n.Lang) -> dict | None:
    """A position from the player's own game where this blind spot struck, as a 10-second puzzle."""
    ex = spot.get("example") or {}
    fen = ex.get("fen_before")
    if not fen or not ex.get("played"):
        return None
    board = chess.Board(fen)
    me = _side_of(fen)
    try:
        if spot["category"].startswith("allowed:") and ex.get("killer"):
            board.push_san(ex["played"])  # the opponent to move: find what punished it
            answer, question = board.parse_san(ex["killer"]), L.t("warmup.theirs")
        elif ex.get("best"):
            answer, question = board.parse_san(ex["best"]), L.t("warmup.mine")
        else:
            return None
    except ValueError:
        return None
    return {
        "fen": board.fen(),
        "orientation": me,
        "question": question,
        "answer": {"san": board.san(answer), "from": chess.square_name(answer.from_square), "to": chess.square_name(answer.to_square)},
        "source": L.t("warmup.source.now") if spot["last_seen"] == 0
        else L.t("warmup.source.prev") if spot["last_seen"] == 1 else L.t("warmup.source", n=spot["last_seen"]),
    }


def briefing(records: list[dict], L: i18n.Lang = i18n.DEFAULT, day: int = 0, window: int = WINDOW) -> dict | None:
    """One mission for the next game, why, and a warm-up from the player's own games."""
    recs = records[:window]
    if not recs:
        return None
    greeting = L.t(f"brief.greeting.{day % GREETINGS}")
    spots = blind_spots(recs, L)
    focus = _focus(spots)
    # The three things that cost the most games lately, for the card to show at a glance.
    top = [{k: s[k] for k in ("category", "name", "games", "trend")} for s in spots[:3]]
    if focus is None:
        return {"greeting": greeting, "mission": None, "warmup": None, "clean": L.t("brief.clean", g=len(recs)),
                "spots": top, "games": len(recs)}
    spot = next(s for s in spots if s["category"] == focus["category"])
    return {
        "greeting": greeting,
        "mission": {
            "category": focus["category"],
            "title": L.t(f"mission.{focus['category']}"),
            "how": focus["text"],
            "why": L.t("brief.why", n=spot["games"], g=len(recs)),
        },
        "warmup": warmup(spot, L),
        "spots": top,
        "games": len(recs),
    }


def mission_result(records: list[dict], game_id: str, category: str, L: i18n.Lang) -> dict | None:
    """Did the game keep the mission the briefing gave before it?"""
    if category not in CATEGORIES:
        return None
    rec = next((r for r in records if r.get("game_id") == game_id), None)
    if rec is None:
        return None
    hit = next((x for x in rec.get("lessons", []) if x["category"] == category), None)
    return {
        "category": category,
        "title": L.t(f"mission.{category}"),
        "done": hit is None,
        "text": L.t("mission.done") if hit is None else L.t("mission.missed", move=hit["move_number"]),
    }
