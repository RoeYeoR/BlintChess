"""Client for the chess.com public API (read-only, no auth).

Docs: https://www.chess.com/news/view/published-data-api
"""

from __future__ import annotations

import os

import httpx

BASE_URL = "https://api.chess.com/pub"


def _user_agent() -> str:
    # chess.com asks API clients to identify themselves; set COACH_CONTACT to add a contact.
    contact = os.environ.get("COACH_CONTACT")
    return f"BlintChess/0.1 ({contact})" if contact else "BlintChess/0.1"


class ChessComClient:
    def __init__(self, client: httpx.Client | None = None):
        self._http = client or httpx.Client(
            base_url=BASE_URL,
            headers={"User-Agent": _user_agent()},
            timeout=20,
        )

    def profile(self, username: str) -> dict | None:
        """The player's public profile (player_id, username, name, location, status...), None if there is no such player."""
        r = self._http.get(f"/player/{username.lower()}")
        if r.status_code in (404, 410):
            return None
        r.raise_for_status()
        return r.json()

    def archives(self, username: str) -> list[str]:
        """Monthly archive URLs, oldest first."""
        r = self._http.get(f"/player/{username.lower()}/games/archives")
        r.raise_for_status()
        return r.json()["archives"]

    def archive_games(self, archive_url: str) -> list[dict]:
        """One month's standard-chess games. A month chess.com lists but answers 404 for (the current
        month, before it has games) is an empty month, not a missing player."""
        r = self._http.get(archive_url)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        return [g for g in r.json().get("games", []) if g.get("rules") == "chess"]

    def recent_games(self, username: str, months: int = 3):
        """Standard-chess games, newest first, from the last `months` archives."""
        for url in reversed(self.archives(username)[-months:]):
            yield from sorted(self.archive_games(url), key=lambda g: g["end_time"], reverse=True)

    def games(self, username: str, n: int) -> list[dict]:
        """The player's `n` newest standard-chess games, walking back through the archives as far as needed."""
        out: list[dict] = []
        for url in reversed(self.archives(username)):
            try:
                month = self.archive_games(url)
            except httpx.HTTPError:
                if out:  # an older month not answering: show the newer games that did arrive
                    break
                raise
            out.extend(sorted(month, key=lambda g: g["end_time"], reverse=True))
            if len(out) >= n:
                break
        return out[:n]

    def latest_game(self, username: str, time_class: str | None = None) -> dict | None:
        for game in self.recent_games(username):
            if time_class is None or game.get("time_class") == time_class:
                return game
        return None

    def find_game(self, username: str, game_id: str) -> dict | None:
        for game in self.recent_games(username):
            if game.get("url", "").rstrip("/").endswith(f"/{game_id}"):
                return game
        return None
