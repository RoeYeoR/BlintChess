"""Accounts: who is training, so each person's progress is their own and survives a restart.

No sign-up wall. The first visit gets an anonymous account and a session cookie, so training starts at
once and is saved. Signing in with an email (a one-time link, no password) attaches that progress to the
email, so it follows the person to another device. A chess.com username is a data source the account
connects, not a login: anyone can type any public username, so typing one never gives access to anyone's
training.

Progress kept before accounts (per chess.com username, on this computer) is adopted by a one-time claim
link the server prints when it starts.

Tokens are random (secrets) and only their SHA-256 is stored, so the database alone cannot sign anyone in.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from pathlib import Path

from . import db as dbs
from . import sources
from . import identity
from . import coaching

SESSION_DAYS = 180
LINK_MINUTES = 30
LINKS_PER_EMAIL = 3  # sign-in emails to one address per LINK_WINDOW minutes, so nobody can flood an inbox
LINK_WINDOW = 15
CLAIM_DAYS = 7
PERSONAL = ("flash", "puzzles", "gear", "missions")  # a person's own training documents
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,24}$")
_DAY = 86400.0


class TooMany(Exception):
    """Too many sign-in emails to one address lately."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now(now: float | None) -> float:
    return time.time() if now is None else now


# ---------- accounts and sessions ----------

def new_account(db: dbs.Database, now: float | None = None) -> str:
    account = secrets.token_hex(12)
    with db.tx() as c:
        c.execute("INSERT INTO accounts (id, created_at) VALUES (?, ?)", (account, _now(now)))
    return account


def new_session(db: dbs.Database, account: str, now: float | None = None) -> str:
    token, t = secrets.token_urlsafe(32), _now(now)
    with db.tx() as c:
        c.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (_hash(token), account, t, t, t + SESSION_DAYS * _DAY))
    return token


def session_account(db: dbs.Database, token: str | None, now: float | None = None) -> str | None:
    """The account a session cookie belongs to, or None (missing, unknown or expired)."""
    if not token or len(token) > 200:
        return None
    t = _now(now)
    row = db.one("SELECT account_id, last_seen, expires_at FROM sessions WHERE token_hash=?", (_hash(token),))
    if row is None or row["expires_at"] < t:
        return None
    if t - row["last_seen"] > 3600:  # an active session stays alive; at most one write an hour
        with db.tx() as c:
            c.execute("UPDATE sessions SET last_seen=?, expires_at=? WHERE token_hash=?",
                      (t, t + SESSION_DAYS * _DAY, _hash(token)))
    return row["account_id"]


def end_session(db: dbs.Database, token: str | None) -> None:
    if token:
        with db.tx() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (_hash(token),))


def info(db: dbs.Database, account: str) -> dict:
    row = db.one("SELECT email, plan, created_at FROM accounts WHERE id=?", (account,))
    conns = db.all("SELECT platform, username FROM connections WHERE account_id=? ORDER BY created_at", (account,))
    lichess = identity.owned(db, account, "lichess")
    return {
        "signed_in": bool(row and row["email"]) or bool(lichess),
        "lichess": lichess[0] if lichess else None,
        "email": row["email"] if row else None,
        "plan": row["plan"] if row else "free",
        "since": row["created_at"] if row else None,
        "connections": [{"platform": r["platform"], "username": r["username"]} for r in conns],
        "players": [{"username": n, "excluded": identity.excluded(db, n)} for n in identity.owned(db, account)],
        "coaches": coaching.coaches(db, account),  # the coaches who follow this account's training
    }


def connect(db: dbs.Database, account: str, username: str, platform: str = "chess.com", now: float | None = None) -> None:
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO connections VALUES (?,?,?,?)", (account, platform, username.lower(), _now(now)))


# ---------- signing in with a one-time email link ----------

def start_login(db: dbs.Database, email: str, account: str, now: float | None = None) -> str:
    """A one-time sign-in link's token for this email (valid LINK_MINUTES). Raises ValueError on a bad email."""
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        raise ValueError("invalid email")
    token, t = secrets.token_urlsafe(32), _now(now)
    recent = db.one("SELECT COUNT(*) AS n FROM login_links WHERE email=? AND purpose='login' AND created_at>?",
                    (email, t - LINK_WINDOW * 60))["n"]
    if recent >= LINKS_PER_EMAIL:
        raise TooMany(f"at most {LINKS_PER_EMAIL} sign-in emails per {LINK_WINDOW} minutes to one address")
    with db.tx() as c:
        c.execute("INSERT INTO login_links VALUES (?,?,?,?,?,?,NULL)",
                  (_hash(token), email, account, "login", t, t + LINK_MINUTES * 60))
    return token


def login_link_ok(db: dbs.Database, token: str, now: float | None = None) -> bool:
    """Whether a sign-in link still works, without using it (the page that asks to confirm)."""
    row = db.one("SELECT used_at, expires_at, purpose FROM login_links WHERE token_hash=?", (_hash(token),))
    return bool(row and row["used_at"] is None and row["expires_at"] >= _now(now) and row["purpose"] == "login")


def finish_login(db: dbs.Database, token: str, current: str | None, now: float | None = None) -> str:
    """Use a sign-in link. Returns the account to continue as:
    - the email is new: the current account (anonymous until now) gets it, with all its progress;
    - the email already has an account: that one, and what the current anonymous account trained on this
      device moves into it (the email account's own documents win where both have one).
    Raises ValueError for an unknown, used or expired link."""
    t = _now(now)
    with db.tx() as c:
        row = c.execute("SELECT email, used_at, expires_at, purpose FROM login_links WHERE token_hash=?", (_hash(token),)).fetchone()
        if row is None or row["used_at"] is not None or row["expires_at"] < t or row["purpose"] != "login":
            raise ValueError("this sign-in link is no longer valid")
        c.execute("UPDATE login_links SET used_at=? WHERE token_hash=?", (t, _hash(token)))
        owner = c.execute("SELECT id FROM accounts WHERE email=?", (row["email"],)).fetchone()
    if owner is None:
        account = current or new_account(db, t)
        with db.tx() as c:
            c.execute("UPDATE accounts SET email=? WHERE id=?", (row["email"], account))
        return account
    target = owner["id"]
    if current and current != target and not info(db, current)["signed_in"]:
        merge(db, current, target)
    return target


def merge(db: dbs.Database, src: str, dst: str) -> None:
    """An anonymous account signs in to an existing one: what it trained, the chess accounts it connected and
    the players it proved its own move to the existing account (whose own documents win), and it is deleted."""
    db.move_owner(dbs.account_owner(src), dbs.account_owner(dst))
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO connections SELECT ?, platform, username, created_at FROM connections"
                  " WHERE account_id=?", (dst, src))
        c.execute("UPDATE ownership SET account_id=? WHERE account_id=?", (dst, src))
        # the coaches it shares with follow it (unless the existing account already has that coach, or is the coach)
        c.execute("UPDATE OR IGNORE coaching SET student_id=? WHERE student_id=? AND coach_id<>?", (dst, src, dst))
        c.execute("DELETE FROM accounts WHERE id=?", (src,))


# ---------- progress kept before accounts ----------

def legacy_players(root: Path, db: dbs.Database) -> list[str]:
    """chess.com usernames with training kept before accounts that no account has claimed yet."""
    out = []
    folder = Path(root) / "profiles"
    names = {p.name for p in folder.iterdir() if p.is_dir()} if folder.is_dir() else set()
    names |= {r["owner"][5:] for r in db.all("SELECT DISTINCT owner FROM docs WHERE owner LIKE 'user:%' AND name IN"
                                              f" ({','.join('?' * len(PERSONAL))})", PERSONAL)}
    for name in sorted(names):
        if db.one("SELECT 1 FROM meta WHERE key=?", (f"claimed:{name}",)):
            continue
        owner = dbs.user_owner(name)
        if any(db.has(owner, n, folder / name / f"{n}.json") for n in PERSONAL):
            out.append(name)
    return out


def claim_link(db: dbs.Database, username: str, now: float | None = None) -> str:
    token, t = secrets.token_urlsafe(32), _now(now)
    with db.tx() as c:
        c.execute("INSERT INTO login_links VALUES (?,?,?,?,?,?,NULL)",
                  (_hash(token), username.lower(), None, "claim", t, t + CLAIM_DAYS * _DAY))
    return token


def claim(root: Path, db: dbs.Database, token: str, account: str, now: float | None = None) -> str:
    """Adopt a player's training kept before accounts into this account. Returns the username."""
    t = _now(now)
    with db.tx() as c:
        row = c.execute("SELECT email, used_at, expires_at, purpose FROM login_links WHERE token_hash=?", (_hash(token),)).fetchone()
        if row is None or row["used_at"] is not None or row["expires_at"] < t or row["purpose"] != "claim":
            raise ValueError("this link is no longer valid")
        if c.execute("SELECT 1 FROM meta WHERE key=?", (f"claimed:{row['email']}",)).fetchone():
            raise ValueError("this progress was already claimed")
        c.execute("UPDATE login_links SET used_at=? WHERE token_hash=?", (t, _hash(token)))
        c.execute("INSERT INTO meta VALUES (?, ?)", (f"claimed:{row['email']}", account))
    name = row["email"]
    src, dst = dbs.user_owner(name), dbs.account_owner(account)
    for n in PERSONAL:
        data = db.get(src, n, Path(root) / "profiles" / name / f"{n}.json")
        if data and not db.has(dst, n):
            db.put(dst, n, data)
    connect(db, account, name, now=t)
    return name


# ---------- privacy: everything about a person, and forgetting them ----------

def export(db: dbs.Database, account: str) -> dict:
    """Everything stored about this account: the account, its chess accounts and its own training."""
    usage = db.all("SELECT feature, model, tokens_in, tokens_out, engine_ms, at FROM usage WHERE account_id=?", (account,))
    return {
        "account": info(db, account),
        "training": db.docs(dbs.account_owner(account)),
        "usage": [dict(r) for r in usage],
        "exported_at": time.time(),
    }


def delete(root: Path, db: dbs.Database, account: str) -> None:
    """Forget an account: its sessions, links, connections, own training and usage, and the analysis of
    any chess.com player that no other account connects (it can be rebuilt from public games)."""
    conns = db.all("SELECT platform, username FROM connections WHERE account_id=?", (account,))
    orphans = [sources.key(r["platform"], r["username"]) for r in conns
               if not db.one("SELECT 1 FROM connections WHERE platform=? AND username=? AND account_id<>?",
                             (r["platform"], r["username"], account))]
    db.drop_owner(dbs.account_owner(account))
    with db.tx() as c:
        c.execute("DELETE FROM usage WHERE account_id=?", (account,))
        c.execute("DELETE FROM login_links WHERE account_id=?", (account,))
        c.execute("DELETE FROM accounts WHERE id=?", (account,))  # sessions and connections follow (cascade)
    for n in orphans:
        db.drop_owner(dbs.user_owner(n))
