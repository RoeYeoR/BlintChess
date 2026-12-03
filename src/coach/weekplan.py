"""The week's plan: one pattern to work on this week, its goal, and how the week is going.

Which pattern: the weakest theme the games show (skills.py: the one missed and handed over most, with
puzzles left to practise it), or, before the games are read for themes, the atlas pattern that cost the most games and is not yet strong (then the lower level, then the
more recent). It stays the same all week, so the player knows what the week is about. A pattern whose
goal was not reached carries over to a second week, never a third. A coach's focus, when there is one,
is the week's pattern.

The goal is the next level (mastery.py): from New or Practicing, Reliable; from Reliable, Strong. A
strong pattern is only chosen when nothing else is left, to keep it sharp.

A week starts on Sunday in Hebrew and on Monday otherwise, at midnight in the player's own time zone
(`tz`: minutes behind UTC, as the browser's getTimezoneOffset says).
"""

from __future__ import annotations

import datetime as dt

from . import mastery

DAY = 86400
HISTORY = 12  # weeks remembered (only for "not a third week in a row")


def week_start(now: float, tz: int = 0, sunday: bool = False) -> float:
    """The moment this week started, as a UTC timestamp."""
    local = dt.datetime.fromtimestamp(now - tz * 60, dt.timezone.utc)
    back = (local.weekday() + 1) % 7 if sunday else local.weekday()  # Monday = 0
    start = (local - dt.timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp() + tz * 60


def choose(rows: list[dict], levels: dict[str, dict], history: list[dict]) -> str | None:
    """The pattern for a new week. `rows` are the atlas's patterns (count, games, last_seen), or the
    themes, each with a `weight` (how much it is needed) in place of the games."""
    if not rows:
        return None
    rank = lambda p: (levels.get(p) or {}).get("rank", 0)  # noqa: E731
    last = history[-1] if history else None
    if last and any(r["pattern"] == last["pattern"] for r in rows):
        twice = len(history) >= 2 and history[-2]["pattern"] == last["pattern"]
        if rank(last["pattern"]) <= last.get("start_rank", 0) and not twice:
            return last["pattern"]  # the goal was not reached: one more week
    recent = {h["pattern"] for h in history[-1:]}
    pool = [r for r in rows if rank(r["pattern"]) < 3 and r["pattern"] not in recent] or \
           [r for r in rows if rank(r["pattern"]) < 3] or rows
    return min(pool, key=lambda r: (-r.get("weight", r["games"]), rank(r["pattern"]), r["last_seen"]))["pattern"]


def current(stored: dict, rows: list[dict], levels: dict[str, dict], start: float,
            forced: str | None = None, known: set[str] | None = None) -> tuple[dict, bool]:
    """This week's entry ({week, pattern, start_rank}) and whether it is new (to be saved). `forced`:
    the coach's pattern, which is the week's pattern from the day it is set. `known`: the patterns a week
    already under way may keep (by default, `rows`), so a week does not change in its middle."""
    weeks = stored.get("weeks", [])
    keep = known if known is not None else {r["pattern"] for r in rows}
    if weeks and weeks[-1]["week"] == start and (weeks[-1]["pattern"] == forced if forced
                                                 else weeks[-1]["pattern"] in keep):
        return weeks[-1], False
    history = [w for w in weeks if w["week"] < start]
    pattern = forced or choose(rows, levels, history)
    if pattern is None:
        return {}, False
    entry = {"week": start, "pattern": pattern, "start_rank": (levels.get(pattern) or {}).get("rank", 0)}
    return entry, True


def save(stored: dict, entry: dict) -> dict:
    weeks = [w for w in stored.get("weeks", []) if w["week"] != entry["week"]]
    return {**stored, "weeks": [*weeks, entry][-HISTORY:]}


def progress(entry: dict, level: dict, evs: list[tuple], all_times: list[float], start: float, now: float) -> dict:
    """How the week goes: the level now and the goal, this week's answers on the pattern, and which of
    the week's days had any training."""
    start_rank = entry.get("start_rank", 0)
    goal_rank = min(max(start_rank + 1, 2), 3)  # New and Practicing both aim at Reliable; Reliable at Strong
    mine = [e for e in evs if e[0] >= start]
    days = [False] * 7
    for at in all_times:
        if start <= at < start + 7 * DAY:
            days[int((at - start) // DAY)] = True
    return {
        "level": level,
        "goal": mastery.LEVELS[goal_rank] if start_rank < 3 else None,  # None: strong already, kept sharp
        "reached": level.get("rank", 0) >= goal_rank,
        "right": sum(1 for e in mine if e[2]),
        "n": len(mine),
        "days": days,
        "today": min(6, max(0, int((now - start) // DAY))),
    }
