"""The week in a few lines: what improved, what keeps coming back, what's next.

Built from what the coach already stores: the analysed games (profile.py),
puzzle answers (puzzles.py) and kept missions (gear.py). This week is the
last seven days; it is compared with the seven before.
"""

from __future__ import annotations

from . import i18n
from .profile import _focus, blind_spots

WEEK = 7 * 86400


def _games_with(records: list[dict], category: str) -> int:
    return sum(1 for r in records if any(x["category"] == category for x in r.get("lessons", [])))


def weekly(records: list[dict], schedule: dict, missions: dict, L: i18n.Lang, now: float) -> dict:
    this = [r for r in records if (r.get("end_time") or 0) >= now - WEEK]
    last = [r for r in records if now - 2 * WEEK <= (r.get("end_time") or 0) < now - WEEK]
    lines: list[dict] = []

    if not this:
        lines.append({"kind": "quiet", "text": L.t("week.quiet")})
    else:
        tally = {o: sum(1 for r in this if r.get("outcome") == o) for o in ("win", "draw", "loss")}
        lines.append({"kind": "games", "text": L.t("week.games", n=len(this), w=tally["win"], d=tally["draw"], l=tally["loss"])})

        # Improved: the category with the biggest drop in share of games, from last week to this one.
        if last:
            cats = {x["category"] for r in last for x in r.get("lessons", [])}
            drops = []
            for c in cats:
                before, after = _games_with(last, c), _games_with(this, c)
                if before >= 2 and after / len(this) < before / len(last):
                    drops.append((before / len(last) - after / len(this), c, before, after))
            if drops:
                _, c, before, after = max(drops)
                lines.append({"kind": "better", "text": L.t("week.better", name=L.t(f"cat.{c}"), before=before, after=after,
                                                              g_before=len(last), g_after=len(this))})

        spots = blind_spots(this, L)
        if spots and spots[0]["games"] >= 2:
            lines.append({"kind": "still", "text": L.t("week.still", name=spots[0]["name"], n=spots[0]["games"])})

    solved = sum(1 for e in schedule.values() if (e.get("last") or 0) >= now - WEEK and e.get("last_correct"))
    if solved:
        lines.append({"kind": "puzzles", "text": L.t("week.puzzles", n=solved)})

    week_missions = [m for m in missions.values() if isinstance(m, dict) and m.get("at", 0) >= now - WEEK]
    if week_missions:
        kept = sum(1 for m in week_missions if m.get("done"))
        lines.append({"kind": "missions", "text": L.t("week.missions", n=kept, m=len(week_missions))})

    focus = _focus(blind_spots(records[:20], L)) if records else None
    if focus:
        lines.append({"kind": "next", "text": L.t("week.next", mission=L.t(f"mission.{focus['category']}"))})
    return {"games": len(this), "lines": lines}
