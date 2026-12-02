"""Where a player's games come from: chess.com or Lichess.

Inside the app a player is one name (the key of their analysis, their address in the API, their place in
the database). A chess.com player keeps their plain username, as before. A Lichess player is
`lichess.<username>`: the two sites are separate worlds and the same name on both can be two people,
and a dot never appears in a username on either, so the two can never meet.

Lichess's games are read from its public API (finished games only, like chess.com's archive) and turned
into the shape of a chess.com archive game, so everything after this (the analysis, the list, the
review) does not need to know where a game came from.
"""

from __future__ import annotations

import json
import os

import httpx

from .chesscom import ChessComClient

CHESSCOM, LICHESS = "chess.com", "lichess"
_PREFIX = "lichess."
LICHESS_HOST = os.environ.get("BLINT_LICHESS_HOST", "https://lichess.org")


def split(key: str) -> tuple[str, str]:
    """An app name -> (platform, the username on that platform)."""
    if key.lower().startswith(_PREFIX):
        return LICHESS, key[len(_PREFIX):]
    return CHESSCOM, key


def key(platform: str, username: str) -> str:
    """(platform, username) -> the app name."""
    return f"{_PREFIX}{username}".lower() if platform == LICHESS else username.lower()


def platform(key_: str) -> str:
    return split(key_)[0]


def name(key_: str) -> str:
    """The username as the site and its PGNs know it."""
    return split(key_)[1]


def client(key_: str):
    """The games client for this player's site; its methods take the site's own username (name())."""
    return LichessGames() if platform(key_) == LICHESS else ChessComClient()


# ---------- Lichess ----------

_SPEED = {"ultraBullet": "bullet", "bullet": "bullet", "blitz": "blitz", "rapid": "rapid",
          "classical": "classical", "correspondence": "daily"}
_LOSS = {"mate": "checkmated", "resign": "resigned", "outoftime": "timeout", "timeout": "abandoned"}
_UNPLAYED = {"created", "started", "aborted", "noStart"}


def _player(side: dict) -> dict:
    user = side.get("user") or {}
    who = user.get("name") or (f"Stockfish {side['aiLevel']}" if side.get("aiLevel") else "?")
    return {"username": who, "rating": side.get("rating")}


def to_archive_game(g: dict) -> dict | None:
    """A game from Lichess's API -> the shape of a chess.com archive game; None for a game that was not
    played to the end (aborted, still going) or not standard chess."""
    if g.get("variant", "standard") != "standard" or g.get("status") in _UNPLAYED or not g.get("pgn"):
        return None
    players = g.get("players") or {}
    white, black = _player(players.get("white") or {}), _player(players.get("black") or {})
    winner, status = g.get("winner"), g.get("status")
    for color, p in (("white", white), ("black", black)):
        if winner is None:
            p["result"] = "stalemate" if status == "stalemate" else "agreed"
        else:
            p["result"] = "win" if winner == color else _LOSS.get(status, "lose")
    clock = g.get("clock") or {}
    return {
        "url": f"https://lichess.org/{g['id']}",
        "pgn": g["pgn"],
        "end_time": int((g.get("lastMoveAt") or g.get("createdAt") or 0) / 1000),
        "time_class": _SPEED.get(g.get("speed") or "", g.get("speed")),
        "time_control": f"{clock['initial']}+{clock['increment']}" if "initial" in clock else None,
        "rules": "chess",
        "white": white,
        "black": black,
    }


class LichessGames:
    """Finished games of a Lichess player, from the public API (no sign-in)."""

    def __init__(self, client: httpx.Client | None = None):
        self._http = client or httpx.Client(base_url=LICHESS_HOST, headers={"User-Agent": "BlintChess/0.1"}, timeout=30)

    def games(self, username: str, n: int) -> list[dict]:
        """The player's n newest finished standard games, newest first. A missing player raises 404."""
        r = self._http.get(f"/api/games/user/{username}", headers={"Accept": "application/x-ndjson"},
                           params={"max": min(n * 2, 100), "pgnInJson": "true", "clocks": "true", "finished": "true"})
        r.raise_for_status()
        out = []
        for line in r.text.splitlines():
            if line.strip() and (g := to_archive_game(json.loads(line))):
                out.append(g)
        out.sort(key=lambda g: g["end_time"], reverse=True)
        return out[:n]

    def recent_games(self, username: str, months: int = 3):
        yield from self.games(username, 50)

    def find_game(self, username: str, game_id: str) -> dict | None:
        """One finished game of this player, or None (no such game, not theirs, or not over yet)."""
        r = self._http.get(f"/game/export/{game_id}", headers={"Accept": "application/json"},
                           params={"pgnInJson": "true", "clocks": "true"})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        g = to_archive_game(r.json())
        if g is None or username.lower() not in (g["white"]["username"].lower(), g["black"]["username"].lower()):
            return None
        return g

    def latest_game(self, username: str, time_class: str | None = None) -> dict | None:
        return next((g for g in self.games(username, 20) if time_class is None or g["time_class"] == time_class), None)
