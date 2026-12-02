"""Who a chess.com player is, and whether an account has shown that it is that player.

Anyone may look at the analysis of anyone's public games (a coach and a student, a player and the
opponent of tomorrow). What an account cannot do without proof is call a chess.com player its own. The
proof, until chess.com's own sign-in (OAuth) is granted to the app: a one-time code the player puts in the
Location field of their chess.com profile, read back through the public API. Only the person who can
edit that profile can put it there. The account is then bound to the player's `player_id`, the number
chess.com never changes, so a new username keeps everything. One account owns a player at a time: a later
proof wins (whoever edits the profile now is the player).

A verified player may also ask not to be analysed at all: their analysis is deleted and the app refuses
to analyse that player again for anyone until they undo it.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from pathlib import Path

from . import db as dbs
from . import sources

PLATFORM = "chess.com"
CHALLENGE_MINUTES = 30
MAX_CHECKS = 20               # per challenge: the profile is read at most this many times
RECHECK_SECONDS = 24 * 3600   # how often a username is looked up again (renames, closed accounts)
CODE_RE = re.compile(r"blint-[a-z2-7]{8}")
_ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"


def _now(now: float | None) -> float:
    return time.time() if now is None else now


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


class NoSuchPlayer(ValueError):
    pass


def _record(db: dbs.Database, profile: dict, now: float | None = None) -> str:
    """Note who the player is now; when their username changed, everything moves to the new name."""
    pid, name = str(profile["player_id"]), str(profile["username"]).lower()
    before = db.one("SELECT username FROM players WHERE platform=? AND player_id=?", (PLATFORM, pid))
    with db.tx() as c:
        c.execute("INSERT INTO players VALUES (?,?,?,?,?) ON CONFLICT(platform, player_id) DO UPDATE SET"
                  " username=excluded.username, status=excluded.status, checked_at=excluded.checked_at",
                  (PLATFORM, pid, name, profile.get("status"), _now(now)))
    old = before["username"] if before else None
    if old and old != name:
        db.move_owner(dbs.user_owner(old), dbs.user_owner(name))
        with db.tx() as c:
            c.execute("UPDATE OR IGNORE connections SET username=? WHERE platform=? AND username=?", (name, PLATFORM, old))
            c.execute("DELETE FROM connections WHERE platform=? AND username=?", (PLATFORM, old))
            c.execute("UPDATE excluded SET username=? WHERE platform=? AND player_id=?", (name, PLATFORM, pid))
    return pid


def player_id(db: dbs.Database, username: str, platform: str = PLATFORM) -> str | None:
    row = db.one("SELECT player_id FROM players WHERE platform=? AND username=?", (platform, username.lower()))
    return row["player_id"] if row else None


def resolve(db: dbs.Database, client, username: str, now: float | None = None, force: bool = False) -> str:
    """The player's id, looked up on chess.com when not known or not checked for a day. Raises NoSuchPlayer."""
    row = db.one("SELECT player_id, checked_at FROM players WHERE platform=? AND username=?", (PLATFORM, username.lower()))
    if row and not force and _now(now) - row["checked_at"] < RECHECK_SECONDS:
        return row["player_id"]
    profile = client.profile(username)
    if not profile or "player_id" not in profile:
        raise NoSuchPlayer(username)
    return _record(db, profile, now)


# ---------- proof: a code in the profile's Location field ----------

def start(db: dbs.Database, client, account: str, username: str, now: float | None = None) -> dict:
    """A new code for this account to put in the player's profile (any earlier one stops working)."""
    pid = resolve(db, client, username, now, force=True)
    code = "blint-" + "".join(secrets.choice(_ALPHABET) for _ in range(8))
    t = _now(now)
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO challenges VALUES (?,?,?,?,?,?,0)",
                  (account, PLATFORM, pid, _hash(code), t, t + CHALLENGE_MINUTES * 60))
    return {"code": code, "expires_at": t + CHALLENGE_MINUTES * 60, "player_id": pid}


def check(db: dbs.Database, client, account: str, username: str, now: float | None = None) -> str:
    """Read the profile and look for the code. Returns "verified", "not_yet" (no code there yet),
    "expired", "too_many", "other_player" (the code was made for another username) or "no_code"."""
    t = _now(now)
    ch = db.one("SELECT * FROM challenges WHERE account_id=? AND platform=?", (account, PLATFORM))
    if not ch:
        return "no_code"
    if ch["expires_at"] < t:
        return "expired"
    if ch["checks"] >= MAX_CHECKS:
        return "too_many"
    with db.tx() as c:
        c.execute("UPDATE challenges SET checks=checks+1 WHERE account_id=? AND platform=?", (account, PLATFORM))
    profile = client.profile(username)
    if not profile or str(profile.get("player_id")) != ch["player_id"]:
        return "other_player"
    _record(db, profile, now)
    found = {m.group(0) for field in ("location", "name") for m in CODE_RE.finditer(str(profile.get(field) or "").lower())}
    if ch["code_hash"] not in {_hash(f) for f in found}:
        return "not_yet"
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO ownership VALUES (?,?,?,?)", (PLATFORM, ch["player_id"], account, t))
        c.execute("DELETE FROM challenges WHERE account_id=? AND platform=?", (account, PLATFORM))
        c.execute("INSERT OR IGNORE INTO connections VALUES (?,?,?,?)", (account, PLATFORM, str(profile["username"]).lower(), t))
    return "verified"


def owns(db: dbs.Database, account: str, key: str) -> bool:
    """Whether the account has shown it is this player (key: the app's name, see sources.py)."""
    platform, name = sources.split(key)
    pid = player_id(db, name, platform)
    return bool(pid and db.one("SELECT 1 FROM ownership WHERE platform=? AND player_id=? AND account_id=?", (platform, pid, account)))


def owned(db: dbs.Database, account: str, platform: str = PLATFORM) -> list[str]:
    """The usernames this account has proven are its own (on chess.com, unless another platform is named)."""
    return [r["username"] for r in db.all(
        "SELECT p.username FROM ownership o JOIN players p ON p.platform=o.platform AND p.player_id=o.player_id"
        " WHERE o.account_id=? AND o.platform=? ORDER BY o.verified_at", (account, platform))]


def release(db: dbs.Database, account: str, username: str) -> None:
    pid = player_id(db, username)
    if pid:
        with db.tx() as c:
            c.execute("DELETE FROM ownership WHERE platform=? AND player_id=? AND account_id=?", (PLATFORM, pid, account))


# ---------- a player who does not want to be analysed ----------

def excluded(db: dbs.Database, key: str) -> bool:
    platform, name = sources.split(key)
    return bool(db.one("SELECT 1 FROM excluded WHERE platform=? AND username=?", (platform, name.lower())))


def exclude(db: dbs.Database, root: Path, account: str, username: str, now: float | None = None) -> None:
    """The player (proven) asks not to be analysed: their analysis goes, and stays gone. Raises PermissionError."""
    if not owns(db, account, username):
        raise PermissionError("only the player, once verified, can ask for this")
    platform, bare = sources.split(username)
    pid, key = player_id(db, bare, platform), sources.key(platform, bare)
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO excluded VALUES (?,?,?,?)", (platform, pid, bare.lower(), _now(now)))
    db.drop_owner(dbs.user_owner(key))
    folder = Path(root) / "profiles" / key  # analysis kept in files before the database
    if folder.is_dir():
        import shutil

        shutil.rmtree(folder, ignore_errors=True)


def include(db: dbs.Database, account: str, username: str) -> None:
    if not owns(db, account, username):
        raise PermissionError("only the player, once verified, can undo this")
    platform, bare = sources.split(username)
    with db.tx() as c:
        c.execute("DELETE FROM excluded WHERE platform=? AND username=?", (platform, bare.lower()))
