"""Review dates per position, and mastery per pattern, read from the answers themselves.

Nothing new is stored for either. A drill's next date replays its answers (a Leitner box, like the
puzzles'). A pattern's level is read from every answer on its positions (drills, puzzles, and the
never-seen positions of the transfer stage), so a later miss lowers it again by itself.

The levels, in words a player can check:

    new          not practised yet
    practicing   practised, not yet reliable
    reliable     the last answer right, right on 2+ positions on 2+ different days,
                 and 7 of the last 10 answers right
    strong       right on 3+ positions on 3+ different days at least a week apart,
                 and 8.5 of the last 10 right (and the last one right)

A pattern is recognised, not a position remembered: one position solved five times is still
"practicing". Every number above is what `need` reports as missing for the next level.
"""

from __future__ import annotations

from . import i18n

DAY = 86400
INTERVALS = {1: 1, 2: 3, 3: 7, 4: 21, 5: 60}  # box -> days until the position comes back
LEARNED = 5  # the top box: it comes back only every two months, as a check
SLOW_MS = 8000  # seen, but only after this long: it stays in its box instead of moving up
LEVELS = ("new", "practicing", "reliable", "strong")
WINDOW = 10  # the recent answers the accuracy is read over
_RULES = {"reliable": (2, 2, 0.7, 0), "strong": (3, 3, 0.85, 7)}  # positions, days, accuracy, days apart


# ---------- when a position comes back ----------

def drill_state(rows: list[dict]) -> dict:
    """The box and next date of one drill from its answers (oldest first): right moves it up a box (seen
    at once, it skips the first: back in 3 days, not tomorrow), right but slow keeps it, wrong sends it
    back to the first box (tomorrow)."""
    box, last = 0, None
    for r in rows:
        if r.get("correct"):
            box = min(max(box + 1, 2), LEARNED) if r.get("ms", 0) <= SLOW_MS else max(box, 1)
        else:
            box = 1
        last = r.get("at")
    if last is None:
        return {"box": 0, "due": None, "seen": False}
    return {"box": box, "due": last + INTERVALS[box] * DAY, "seen": True}


def drill_states(answers: list[dict]) -> dict[str, dict]:
    by_id: dict[str, list[dict]] = {}
    for a in answers:
        by_id.setdefault(a["id"], []).append(a)
    return {k: drill_state(sorted(v, key=lambda r: r.get("at", 0))) for k, v in by_id.items()}


# ---------- how well a pattern is known ----------

def events(answers: list[dict], puzzles: dict, analyses: dict) -> dict[str, list[tuple[float, str, bool]]]:
    """Every answer on a pattern's positions, oldest first: (when, which position, right)."""
    out: dict[str, list[tuple[float, str, bool]]] = {}

    def add(pid: str, at: float | None, pos: str, ok: bool) -> None:
        pattern = (analyses.get(pid) or {}).get("pattern")
        if pattern and at is not None:
            out.setdefault(pattern, []).append((at, pos, bool(ok)))

    for a in answers:
        if "-s" in a["id"]:  # a safe position belongs to no pattern
            continue
        add(a["id"], a.get("at"), a["id"], a.get("correct"))
        if a.get("transfer") is not None:  # the same idea in a position never seen: one more position
            add(a["id"], (a.get("at") or 0) + 1, f"t:{a['id']}", a["transfer"])
    for pid, e in (puzzles or {}).items():
        log = e.get("log") or ([[e["last"], e.get("last_correct", False)]] if e.get("last") else [])
        for at, ok in log:
            add(pid, at, pid, ok)
    for evs in out.values():
        evs.sort(key=lambda x: x[0])
    return out


def theme_events(puzzles_schedule: dict, puzzles: list[dict]) -> dict[str, list[tuple[float, str, bool]]]:
    """Every answer on the puzzles that show a theme (fork, pin...), oldest first: (when, which puzzle, right)."""
    out: dict[str, list[tuple[float, str, bool]]] = {}
    for p in puzzles:
        log = (puzzles_schedule.get(p["id"]) or {}).get("log") or []
        for t in p.get("themes") or []:
            out.setdefault(t, []).extend((at, p["id"], bool(ok)) for at, ok in log)
    for evs in out.values():
        evs.sort(key=lambda x: x[0])
    return out


def level(evs: list[tuple[float, str, bool]]) -> dict:
    """The level of one pattern, and the first thing the next level still needs."""
    if not evs:
        return {"level": "new", "need": {"what": "first"}, "answers": 0, "accuracy": None}
    recent = evs[-WINDOW:]
    acc = sum(1 for e in recent if e[2]) / len(recent)
    rights = [e for e in evs if e[2]]
    positions = {e[1] for e in rights}
    days = sorted({int(e[0] // DAY) for e in rights})
    span = days[-1] - days[0] if days else 0
    last_ok = evs[-1][2]

    def meets(rule: tuple) -> bool:
        p, d, a, s = rule
        return last_ok and len(positions) >= p and len(days) >= d and acc >= a and span >= s

    lvl = "strong" if meets(_RULES["strong"]) else "reliable" if meets(_RULES["reliable"]) else "practicing"
    need = None
    if lvl != "strong":
        nxt = "reliable" if lvl == "practicing" else "strong"
        p, d, a, s = _RULES[nxt]
        if not last_ok:
            need = {"what": "next_right"}
        elif len(positions) < p:
            need = {"what": "positions", "have": len(positions), "of": p}
        elif len(days) < d:
            need = {"what": "days", "have": len(days), "of": d}
        elif span < s:
            need = {"what": "week"}
        else:
            need = {"what": "accuracy"}
    return {"level": lvl, "need": need, "answers": len(evs), "accuracy": round(acc, 2)}


def describe(m: dict, L: i18n.Lang) -> dict:
    """The level with its name and what the next one needs, in the player's language."""
    lvl, need = m["level"], m.get("need")
    nxt = LEVELS[LEVELS.index(lvl) + 1] if lvl in ("practicing", "reliable") else None
    text = None
    if need:
        if need["what"] == "first":
            text = L.t("mastery.need.first")
        else:
            text = L.t(f"mastery.need.{need['what']}", next=L.t(f"mastery.{nxt}"), have=need.get("have"), of=need.get("of"))
    return {**m, "name": L.t(f"mastery.{lvl}"), "rank": LEVELS.index(lvl), "next": text}


def all_levels(answers: list[dict], puzzles: dict, analyses: dict, L: i18n.Lang) -> dict[str, dict]:
    return {p: describe(level(evs), L) for p, evs in events(answers, puzzles, analyses).items()}


def change(before: dict | None, after: dict) -> dict:
    """What one answer did to its pattern: the level now, and whether it went up."""
    b = before["rank"] if before else 0
    return {**after, "up": after["rank"] > b and after["rank"] >= 2}
