"""A record of the background work (a game's review, a profile build, a pattern build) in the database.

The work itself runs in the server's threads; this keeps what happened to it: when it started, how far it
got, how it ended, so a restart does not lose track of it (work that was running when the server stopped
is marked interrupted, and starts again the next time it is asked for) and so the queue can be watched.
"""

from __future__ import annotations

import secrets
import time

from . import db as dbs


def start(db: dbs.Database, kind: str, subject: str) -> str:
    job, t = secrets.token_hex(8), time.time()
    with db.tx() as c:
        c.execute("INSERT INTO jobs (id, kind, subject, status, attempts, created_at, updated_at) VALUES (?,?,?,?,1,?,?)",
                  (job, kind, subject, "running", t, t))
    return job


def update(db: dbs.Database, job: str, **fields) -> None:
    allowed = {k: v for k, v in fields.items() if k in ("status", "stage", "done", "total", "error")}
    if not allowed:
        return
    sets = ", ".join(f"{k}=?" for k in allowed)
    with db.tx() as c:
        c.execute(f"UPDATE jobs SET {sets}, updated_at=? WHERE id=?", (*allowed.values(), time.time(), job))


def finish(db: dbs.Database, job: str, error: str | None = None) -> None:
    update(db, job, status="error" if error else "ready", error=error)


def interrupt_running(db: dbs.Database) -> int:
    """At start: whatever was running when the server stopped did not finish."""
    with db.tx() as c:
        return c.execute("UPDATE jobs SET status='interrupted', updated_at=? WHERE status='running'", (time.time(),)).rowcount


def recent(db: dbs.Database, n: int = 50) -> list[dict]:
    return [dict(r) for r in db.all("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (n,))]
