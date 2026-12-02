"""The player's game list for the side panel's home: their recent chess.com games, how far each is
analysed, and one mistake from the latest game to try again first.

Listing is cheap (the public archive answers in a second); analysis is not (seconds of Stockfish per
game). So the list shows at once, and the profile build analyses the games behind it, newest first.
Only finished games exist in the archive, so a game in progress never appears here.
"""

from __future__ import annotations

from . import i18n
from .puzzles import puzzle_from

DRAWS = {"agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"}
MOST = 50  # never list (or analyse) more than this many


def game_id(game: dict) -> str:
    return game.get("url", "").rstrip("/").rsplit("/", 1)[-1]


def summary(game: dict, username: str) -> dict | None:
    """One row of the list, from a chess.com archive game; None when the player is not in it."""
    me = username.lower()
    white, black = game.get("white") or {}, game.get("black") or {}
    if (white.get("username") or "").lower() == me:
        color, mine, theirs = "white", white, black
    elif (black.get("username") or "").lower() == me:
        color, mine, theirs = "black", black, white
    else:
        return None
    res = mine.get("result") or ""
    outcome = "win" if res == "win" else "draw" if res in DRAWS else "loss"
    return {
        "id": game_id(game),
        "url": game.get("url"),
        "end_time": game.get("end_time"),
        "time_class": game.get("time_class"),
        "time_control": game.get("time_control"),
        "color": color,
        "rating": mine.get("rating"),
        "opponent": theirs.get("username") or "?",
        "opponent_rating": theirs.get("rating"),
        "outcome": outcome,
        "how": res if outcome != "win" else (theirs.get("result") or ""),
    }


def listing(games: list[dict], username: str, analysed: dict[str, dict], reviewed: set[str]) -> list[dict]:
    """The rows, newest first, each with its state: reviewed (a full review exists), analysed (its
    mistakes are known, with their count) or pending (still to be analysed)."""
    rows = []
    for g in games:
        row = summary(g, username)
        if row is None or not row["id"]:
            continue
        rec = analysed.get(row["id"])
        if row["id"] in reviewed:
            row["state"] = "reviewed"
        elif rec is not None:
            row["state"] = "analysed"
        else:
            row["state"] = "pending"
        if rec is not None:
            lessons = rec.get("lessons", [])
            row["mistakes"] = len(lessons)
            row["blunders"] = sum(1 for x in lessons if x.get("severity") == "blunder")
        rows.append(row)
    rows.sort(key=lambda r: r.get("end_time") or 0, reverse=True)
    return rows


def spotlight(records: list[dict], L: i18n.Lang, now: float) -> dict | None:
    """The costliest mistake of the newest analysed game that has one, as a puzzle (with its move
    and the game it came from); None until a game with a clear mistake is analysed."""
    for rec in records:  # newest first
        best = None
        for lesson in rec.get("lessons", []):
            p = puzzle_from(rec, lesson, L, now)
            if p is not None and (best is None or lesson.get("drop", 0) > best[0]):
                best = (lesson.get("drop", 0), p, lesson)
        if best is not None:
            _, p, lesson = best
            return {**p, "game_id": rec.get("game_id"), "move_label": lesson.get("move_label"),
                    "played": lesson.get("played"), "outcome": rec.get("outcome")}
    return None
