"""Signing in with Lichess (OAuth 2.0 with PKCE; Lichess needs no app registration and no client secret).

The app asks for no permission at all (no scope): the token only lets it read who the player is, from
/api/account, and it is revoked right after. What stays is the player's Lichess id, bound to the account
(identity.py's ownership table, platform "lichess"), so Lichess works as a way to sign in:

- the Lichess player has no account yet: the account on this device gets them (and is now signed in);
- they already have one: that account, and what this device trained anonymously moves into it.

The `state` is bound to the account that started the sign-in and used once, within STATE_MINUTES, so a
link from someone else cannot sign a browser into their account.
"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from urllib.parse import urlencode

import httpx

from . import accounts
from . import db as dbs

PLATFORM = "lichess"
HOST = os.environ.get("BLINT_LICHESS_HOST", "https://lichess.org")
CLIENT_ID = os.environ.get("BLINT_LICHESS_CLIENT_ID", "blintchess")
STATE_MINUTES = 10


class SignInError(ValueError):
    pass


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def start(db: dbs.Database, account: str, redirect_uri: str, now: float | None = None) -> str:
    """Where to send the browser: Lichess's page asking the player to let BlintChess know who they are."""
    state, verifier, t = secrets.token_urlsafe(24), secrets.token_urlsafe(64), time.time() if now is None else now
    with db.tx() as c:
        c.execute("DELETE FROM oauth_states WHERE expires_at < ?", (t,))
        c.execute("INSERT INTO oauth_states VALUES (?,?,?,?,?,?,?)",
                  (_hash(state), account, PLATFORM, verifier, redirect_uri, t, t + STATE_MINUTES * 60))
    return f"{HOST}/oauth?" + urlencode({
        "response_type": "code", "client_id": CLIENT_ID, "redirect_uri": redirect_uri,
        "code_challenge_method": "S256", "code_challenge": _challenge(verifier), "state": state,
    })


def _who(http: httpx.Client, code: str, verifier: str, redirect_uri: str) -> dict:
    """Trade the code for a token, read who the player is, and give the token back."""
    r = http.post(f"{HOST}/api/token", data={"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                                              "redirect_uri": redirect_uri, "client_id": CLIENT_ID})
    if r.status_code != 200 or "access_token" not in r.json():
        raise SignInError("Lichess did not accept the sign-in")
    token = r.json()["access_token"]
    try:
        me = http.get(f"{HOST}/api/account", headers={"Authorization": f"Bearer {token}"})
        if me.status_code != 200 or not me.json().get("id"):
            raise SignInError("Lichess did not say who you are")
        return me.json()
    finally:
        try:
            http.delete(f"{HOST}/api/token", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError:
            pass  # it expires by itself


def finish(db: dbs.Database, http: httpx.Client, state: str, code: str, current: str | None,
           now: float | None = None) -> tuple[str, str]:
    """Complete the sign-in. Returns (the account to continue as, the Lichess username). Raises SignInError."""
    t = time.time() if now is None else now
    with db.tx() as c:
        row = c.execute("SELECT * FROM oauth_states WHERE state_hash=? AND provider=?", (_hash(state), PLATFORM)).fetchone()
        c.execute("DELETE FROM oauth_states WHERE state_hash=?", (_hash(state),))
    if row is None or row["expires_at"] < t:
        raise SignInError("this sign-in has expired, start again")
    if row["account_id"] != current:
        raise SignInError("this sign-in was started in another browser")
    who = _who(http, code, row["verifier"], row["redirect_uri"])
    pid, name = str(who["id"]).lower(), str(who.get("username") or who["id"])
    with db.tx() as c:
        c.execute("INSERT INTO players VALUES (?,?,?,?,?) ON CONFLICT(platform, player_id) DO UPDATE SET"
                  " username=excluded.username, checked_at=excluded.checked_at", (PLATFORM, pid, name.lower(), None, t))
        owner = c.execute("SELECT account_id FROM ownership WHERE platform=? AND player_id=?", (PLATFORM, pid)).fetchone()
    if owner is None:
        with db.tx() as c:
            c.execute("INSERT INTO ownership VALUES (?,?,?,?)", (PLATFORM, pid, current, t))
            c.execute("INSERT OR IGNORE INTO connections VALUES (?,?,?,?)", (current, PLATFORM, name.lower(), t))
        return current, name
    target = owner["account_id"]
    if target != current and not accounts.info(db, current)["signed_in"]:
        accounts.merge(db, current, target)
    return target, name
