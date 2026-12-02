"""Coach mode: a coach follows their students' training and sets each one a pattern to work on.

A coach shares one invite link. A student who opens it sees who is asking and exactly what they would
share, and joins with one tap: from then on the coach sees the student's training on one player (the
analysis of that player's games, which is public anyway, and the student's own answers, which are not).
The coach never sees the student's email or other players. Either side can end it at any time, and
deleting either account ends it too.

The coach must be signed in (email or Lichess) to invite, so a class is not lost with a cookie. A student
needs no sign-in: their training already belongs to their account from the first answer.

Each link between a coach and a student has its own random id, the only id the coach's pages see.
The invite code is kept as it is (not hashed) so the coach can copy the link again: it only lets someone
offer their own training to this coach, and it expires.
"""

from __future__ import annotations

import re
import secrets
import time

from . import db as dbs

INVITE_DAYS = 14
NAME_MAX = 40
NOTE_MAX = 280
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{16,40}$")
LINK_RE = re.compile(r"^[a-f0-9]{16}$")
_DAY = 86400.0


def _now(now: float | None) -> float:
    return time.time() if now is None else now


def _clean(text: str | None, most: int) -> str:
    return " ".join(str(text or "").split())[:most]


# ---------- the coach ----------

def name(db: dbs.Database, coach: str) -> str | None:
    return (db.get(dbs.account_owner(coach), "coach") or {}).get("name")


def set_name(db: dbs.Database, coach: str, value: str) -> str:
    value = _clean(value, NAME_MAX)
    if len(value) < 2:
        raise ValueError("a name of at least 2 letters")
    db.put(dbs.account_owner(coach), "coach", {**(db.get(dbs.account_owner(coach), "coach") or {}), "name": value})
    return value


def invite(db: dbs.Database, coach: str, now: float | None = None) -> dict:
    """A new invite link's code for this coach; the previous one stops working."""
    code, t = secrets.token_urlsafe(18), _now(now)
    with db.tx() as c:
        c.execute("DELETE FROM coach_invites WHERE coach_id=?", (coach,))
        c.execute("INSERT INTO coach_invites VALUES (?,?,?,?)", (code, coach, t, t + INVITE_DAYS * _DAY))
    return {"code": code, "expires_at": t + INVITE_DAYS * _DAY}


def current_invite(db: dbs.Database, coach: str, now: float | None = None) -> dict | None:
    row = db.one("SELECT code, expires_at FROM coach_invites WHERE coach_id=? AND expires_at>?", (coach, _now(now)))
    return {"code": row["code"], "expires_at": row["expires_at"]} if row else None


def revoke_invite(db: dbs.Database, coach: str) -> None:
    with db.tx() as c:
        c.execute("DELETE FROM coach_invites WHERE coach_id=?", (coach,))


def _invite_coach(db: dbs.Database, code: str, now: float | None) -> str | None:
    if not CODE_RE.match(code or ""):
        return None
    row = db.one("SELECT coach_id FROM coach_invites WHERE code=? AND expires_at>?", (code, _now(now)))
    return row["coach_id"] if row else None


def peek(db: dbs.Database, code: str, now: float | None = None) -> dict | None:
    """Who is inviting (their name only), or None for an unknown or expired code."""
    coach = _invite_coach(db, code, now)
    return {"coach": name(db, coach) or "?"} if coach else None


# ---------- students ----------

def join(db: dbs.Database, code: str, student: str, username: str, now: float | None = None) -> str:
    """The student shares their training on `username` (the app's name for a player) with the coach who
    made this invite. Joining again only changes the player shared. Returns the link's id."""
    coach = _invite_coach(db, code, now)
    if coach is None:
        raise ValueError("this invite is no longer valid")
    if coach == student:
        raise ValueError("this is your own invite")
    t = _now(now)
    with db.tx() as c:
        row = c.execute("SELECT id FROM coaching WHERE coach_id=? AND student_id=?", (coach, student)).fetchone()
        if row:
            c.execute("UPDATE coaching SET username=? WHERE id=?", (username.lower(), row["id"]))
            return row["id"]
        link = secrets.token_hex(8)
        c.execute("INSERT INTO coaching (id, coach_id, student_id, username, created_at) VALUES (?,?,?,?,?)",
                  (link, coach, student, username.lower(), t))
    return link


def students(db: dbs.Database, coach: str) -> list[dict]:
    rows = db.all("SELECT id, student_id, username, focus, note, focus_at, created_at FROM coaching"
                  " WHERE coach_id=? ORDER BY created_at", (coach,))
    return [dict(r) for r in rows]


def student(db: dbs.Database, coach: str, link: str) -> dict | None:
    """One of this coach's students by the link's id (None if it is not theirs)."""
    if not LINK_RE.match(link or ""):
        return None
    row = db.one("SELECT id, student_id, username, focus, note, focus_at, created_at FROM coaching"
                 " WHERE id=? AND coach_id=?", (link, coach))
    return dict(row) if row else None


def coaches(db: dbs.Database, student_: str) -> list[dict]:
    """The coaches who follow this student, for the student's own settings."""
    rows = db.all("SELECT id, coach_id, username, focus, note FROM coaching WHERE student_id=? ORDER BY created_at", (student_,))
    return [{"id": r["id"], "name": name(db, r["coach_id"]) or "?", "username": r["username"],
             "focus": r["focus"], "note": r["note"]} for r in rows]


def set_focus(db: dbs.Database, coach: str, link: str, pattern: str | None, note: str | None = None,
              now: float | None = None) -> None:
    """What the coach wants this student to work on (a pattern of theirs), or nothing."""
    pattern = _clean(pattern, 80) or None
    with db.tx() as c:
        n = c.execute("UPDATE coaching SET focus=?, note=?, focus_at=? WHERE id=? AND coach_id=?",
                      (pattern, _clean(note, NOTE_MAX) or None, _now(now) if pattern else None, link, coach)).rowcount
    if not n:
        raise KeyError(link)


def focus_for(db: dbs.Database, student_: str, username: str) -> dict | None:
    """The latest focus a coach set this student for this player, with who set it."""
    row = db.one("SELECT coach_id, focus, note, focus_at FROM coaching WHERE student_id=? AND username=? AND focus IS NOT NULL"
                 " ORDER BY focus_at DESC LIMIT 1", (student_, username.lower()))
    if row is None:
        return None
    return {"coach": name(db, row["coach_id"]) or "?", "pattern": row["focus"], "note": row["note"], "since": row["focus_at"]}


def remove(db: dbs.Database, coach: str, link: str) -> bool:
    with db.tx() as c:
        return c.execute("DELETE FROM coaching WHERE id=? AND coach_id=?", (link, coach)).rowcount > 0


def leave(db: dbs.Database, student_: str, link: str) -> bool:
    with db.tx() as c:
        return c.execute("DELETE FROM coaching WHERE id=? AND student_id=?", (link, student_)).rowcount > 0


# ---------- what the coach sees of a student's training ----------

def activity(answers: list[dict], puzzle_times: list[float], game_ids: set[str], now: float | None = None) -> dict:
    """The student's training over the last week: which days they trained, how many positions, how
    many right, and when they last trained. Only answers about this player's games count."""
    t = _now(now)
    mine = [a for a in answers if a.get("id", "").split("-")[0] in game_ids]
    times = [a["at"] for a in mine] + list(puzzle_times)
    week = [a for a in mine if a["at"] > t - 7 * _DAY]
    today = int(t // _DAY)
    days = {int(x // _DAY) for x in times}
    return {
        "last": max(times) if times else None,
        "days": [today - i in days for i in range(6, -1, -1)],  # oldest first, today last
        "week": len(week) + sum(1 for x in puzzle_times if x > t - 7 * _DAY),
        "week_right": sum(1 for a in week if a["correct"]),
        "week_drills": len(week),
        "total": len(mine) + len(puzzle_times),
    }


def focus_progress(answers: list[dict], ids: set[str], since: float | None) -> dict:
    """How the student has done on the coach's pattern since it was set."""
    rows = [a for a in answers if a.get("id") in ids and since is not None and a["at"] >= since]
    return {"n": len(rows), "right": sum(1 for a in rows if a["correct"])}
