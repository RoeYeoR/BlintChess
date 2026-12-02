"""Limits that keep one client from taking the server for itself: requests per minute and request size.

Token buckets in memory, per client address and kind of request (enough for one server; a shared store
such as Redis takes over when there are several). Reading is cheap and generous; starting an analysis
costs engine time and is held tighter; asking for a sign-in email is held tightest, since each one sends
mail. Over the limit: 429 with Retry-After.
"""

from __future__ import annotations

import threading
import time

MAX_BODY = 256 * 1024  # bytes: every request body the app sends is a few hundred bytes

# kind -> (requests, per seconds)
RULES = {
    "signin": (6, 600.0),       # sign-in emails, per address
    "analyse": (30, 60.0),      # starting a review or a profile build
    "write": (120, 60.0),       # answers and other changes
    "read": (600, 60.0),        # everything else under /api
}


def kind_of(method: str, path: str) -> str | None:
    if not path.startswith("/api/") and not path.startswith("/auth/"):
        return None  # the web app's files and the review pages
    if path == "/api/auth/email":
        return "signin"
    if method == "POST" and (path == "/api/reviews" or path.endswith("/build") or path == "/api/rematch"):
        return "analyse"
    if method in ("POST", "PUT", "DELETE", "PATCH"):
        return "write"
    return "read"


class Buckets:
    def __init__(self, rules: dict[str, tuple[int, float]] | None = None):
        self.rules = rules or RULES
        self._state: dict[tuple[str, str], tuple[float, float]] = {}  # (client, kind) -> (tokens, last)
        self._lock = threading.Lock()

    def take(self, client: str, kind: str, now: float | None = None) -> float:
        """0 if the request may go ahead, else the seconds to wait."""
        size, per = self.rules[kind]
        rate = size / per
        now = time.monotonic() if now is None else now
        with self._lock:
            tokens, last = self._state.get((client, kind), (float(size), now))
            tokens = min(float(size), tokens + (now - last) * rate)
            if tokens >= 1:
                self._state[(client, kind)] = (tokens - 1, now)
                return 0.0
            self._state[(client, kind)] = (tokens, now)
            return (1 - tokens) / rate

    def clear(self) -> None:
        with self._lock:
            self._state.clear()
