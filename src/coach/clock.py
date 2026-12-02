"""How the player used the clock: per move, per game, and across games.

chess.com PGNs carry the clock after every move ([%clk]). From it:

- think time per move: the player's clock before the move, minus after,
  plus the increment;
- per game: the usual think time (median), how much of the clock went into
  the first ten moves, and whether the game was lost on time;
- per mistake: fast (under half the usual time), slow (over twice), or
  played with under a tenth of the clock left.

Counted across games (profile.py), that says whether mistakes come from
rushing, from thinking long about the wrong thing, or from time trouble.
"""

from __future__ import annotations

import statistics

import chess

from . import i18n
from .models import Ply

FAST, SLOW, LOW = 0.5, 2.0, 0.1  # x the usual think time; share of the base time left
OPENING_MOVES = 10


def parse_time_control(tc: str | None) -> tuple[int | None, int]:
    """(base seconds, increment seconds) for "180+2" / "600". (None, 0) for daily or unknown."""
    if not tc or "/" in tc or tc == "-":
        return None, 0
    base, _, inc = tc.partition("+")
    try:
        return int(base), int(inc or 0)
    except ValueError:
        return None, 0


def think_times(plies: list[Ply], color: chess.Color, time_control: str | None) -> dict[int, float]:
    """Seconds the player spent on each of their moves, by ply index (only where the PGN has clocks)."""
    base, inc = parse_time_control(time_control)
    out, before = {}, float(base) if base else None
    for p in plies:
        if p.color != color or p.clock_s is None:
            continue
        if before is not None:
            out[p.index] = max(0.0, round(before - p.clock_s + inc, 1))
        before = p.clock_s
    return out


def game_clock(plies: list[Ply], color: chess.Color, time_control: str | None, termination: str, lost: bool) -> dict | None:
    """The game's clock in a few numbers; None when the PGN has no clocks."""
    base, _ = parse_time_control(time_control)
    think = think_times(plies, color, time_control)
    if not base or len(think) < 5:
        return None
    total = sum(think.values()) or 1
    opening = sum(s for ply, s in think.items() if (ply + 1) // 2 <= OPENING_MOVES)
    return {
        "base": base,
        "median": round(statistics.median(think.values()), 1),
        "opening_share": round(opening / total, 2),
        "timeout": lost and "time" in termination.lower(),
        "think": think,
    }


def speed(think_s: float | None, clock: dict | None, clock_left_s: float | None) -> str | None:
    """fast / slow / low (time trouble) / normal, for one move of a game."""
    if clock is None or think_s is None:
        return None
    if clock_left_s is not None and clock_left_s < LOW * clock["base"]:
        return "low"
    median = clock["median"] or 0.1
    if think_s < FAST * median:
        return "fast"
    if think_s > SLOW * median:
        return "slow"
    return "normal"


def move_line(think_s: float | None, clock: dict | None, L: i18n.Lang) -> str:
    """One sentence about the time spent on the decisive move, against the player's usual time."""
    if clock is None or think_s is None:
        return ""
    median = clock["median"] or 0.1
    if think_s > SLOW * median:
        return L.t("clock.move.slow", s=_secs(think_s), x=round(think_s / median), m=_secs(median))
    if think_s < FAST * median:
        return L.t("clock.move.fast", s=_secs(think_s), m=_secs(median))
    return L.t("clock.move.normal", s=_secs(think_s), m=_secs(median))


def _secs(s: float) -> str:
    return f"{s:.0f}" if s >= 10 else f"{s:.1f}".rstrip("0").rstrip(".")


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def insights(records: list[dict], L: i18n.Lang) -> dict | None:
    """Across games: think time on mistakes against usual moves, and where mistakes come from."""
    clocked = [r for r in records if r.get("clock")]
    mistakes = [x for r in clocked for x in r.get("lessons", []) if x.get("think_s") is not None]
    if len(clocked) < 3 or len(mistakes) < 5:
        return None
    usual = statistics.median(r["clock"]["median"] for r in clocked)
    on_mistakes = statistics.median(x["think_s"] for x in mistakes)
    share = lambda kind: sum(1 for x in mistakes if x.get("speed") == kind) / len(mistakes)  # noqa: E731
    fast, slow, low = share("fast"), share("slow"), share("low")
    opening = statistics.mean(r["clock"]["opening_share"] for r in clocked)
    timeouts = sum(1 for r in clocked if r["clock"].get("timeout"))

    lines = [L.t("clock.compare", m=_secs(on_mistakes), n=_secs(usual))]
    if slow >= 0.4:
        lines.append(L.t("clock.slow", pct=_pct(slow)))
    if fast >= 0.4:
        lines.append(L.t("clock.fast", pct=_pct(fast)))
    if low >= 0.3:
        lines.append(L.t("clock.low", pct=_pct(low)))
    if len(lines) == 1:  # no single pattern: say how the mistakes split
        lines.append(L.t("clock.mix", fast=_pct(fast), slow=_pct(slow), low=_pct(low)))
    if opening >= 0.35:
        lines.append(L.t("clock.opening", pct=_pct(opening)))
    if timeouts >= 2:
        lines.append(L.t("clock.timeouts", n=timeouts, g=len(clocked)))
    return {
        "usual_s": round(usual, 1),
        "mistake_s": round(on_mistakes, 1),
        "fast": round(fast, 2), "slow": round(slow, 2), "low": round(low, 2),
        "opening_share": round(opening, 2),
        "timeouts": timeouts,
        "lines": lines,
    }
