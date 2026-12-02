"""What each account costs: LLM tokens and engine time, recorded as they are spent, with budgets.

The engine decides and templates speak, so most of the app costs no tokens at all. Where the LLM is on
(COACH_LLM=1), every call goes through Metered, which records its tokens; before writing, the server asks
`llm_allowed`: an account over its daily budget, or the app over its monthly one, gets the templated texts
instead (nothing breaks, the words are just plainer).

Budgets in .env (tokens, input + output): BLINT_LLM_DAILY_TOKENS per account (default 200,000) and
BLINT_LLM_MONTHLY_TOKENS for the whole app (default 5,000,000).
"""

from __future__ import annotations

import os
import time

from . import db as dbs

DAY = 86400.0


def record(db: dbs.Database, account: str | None, feature: str, *, model: str | None = None,
           tokens_in: int = 0, tokens_out: int = 0, engine_ms: int = 0, now: float | None = None) -> None:
    with db.tx() as c:
        c.execute("INSERT INTO usage (account_id, feature, model, tokens_in, tokens_out, engine_ms, at) VALUES (?,?,?,?,?,?,?)",
                  (account, feature, model, int(tokens_in), int(tokens_out), int(engine_ms), time.time() if now is None else now))


def tokens_since(db: dbs.Database, since: float, account: str | None = None) -> int:
    if account is None:
        row = db.one("SELECT COALESCE(SUM(tokens_in + tokens_out), 0) n FROM usage WHERE at >= ?", (since,))
    else:
        row = db.one("SELECT COALESCE(SUM(tokens_in + tokens_out), 0) n FROM usage WHERE at >= ? AND account_id = ?", (since, account))
    return int(row["n"])


def _limit(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def llm_allowed(db: dbs.Database, account: str | None, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    if tokens_since(db, now - 30 * DAY) >= _limit("BLINT_LLM_MONTHLY_TOKENS", 5_000_000):
        return False
    return account is None or tokens_since(db, now - DAY, account) < _limit("BLINT_LLM_DAILY_TOKENS", 200_000)


def summary(db: dbs.Database, days: int = 30, now: float | None = None) -> dict:
    """Spending over the last `days`, by feature and by model, and the busiest accounts."""
    since = (time.time() if now is None else now) - days * DAY
    by = lambda col: [dict(r) for r in db.all(  # noqa: E731
        f"SELECT {col} AS key, COUNT(*) calls, SUM(tokens_in) tokens_in, SUM(tokens_out) tokens_out, SUM(engine_ms) engine_ms"
        f" FROM usage WHERE at >= ? GROUP BY {col} ORDER BY SUM(tokens_in + tokens_out) DESC, SUM(engine_ms) DESC", (since,))]
    top = [dict(r) for r in db.all(
        "SELECT account_id, SUM(tokens_in + tokens_out) tokens, SUM(engine_ms) engine_ms FROM usage WHERE at >= ?"
        " GROUP BY account_id ORDER BY tokens DESC, engine_ms DESC LIMIT 10", (since,))]
    return {"days": days, "by_feature": by("feature"), "by_model": by("model"), "top_accounts": top,
            "cache": dict(db.one("SELECT COUNT(*) positions FROM engine_cache"))}


class Metered:
    """An Anthropic client that records the tokens of every messages call it makes."""

    def __init__(self, client, db: dbs.Database, account: str | None, feature: str):
        self._t, self._db, self._account, self._feature = client, db, account, feature

    def __getattr__(self, name):
        attr = getattr(self._t, name)
        if name in ("create", "parse") and callable(attr):
            def call(*args, **kwargs):
                response = attr(*args, **kwargs)
                u = getattr(response, "usage", None)
                if u is not None:
                    record(self._db, self._account, self._feature, model=getattr(response, "model", None) or kwargs.get("model"),
                           tokens_in=getattr(u, "input_tokens", 0) or 0, tokens_out=getattr(u, "output_tokens", 0) or 0)
                return response
            return call
        if name in ("beta", "messages"):
            return Metered(attr, self._db, self._account, self._feature)
        return attr
