"""BlintChess's database: one SQLite file (WAL, foreign keys) beside the data it replaces.

Two kinds of data live here.
- Documents: the JSON each store used to keep in its own file (a player's analysed games, patterns,
  answers, schedule, rewards). A document belongs to an owner ("user:<chess.com name>" for analysis of
  public games, shared by everyone who looks at that player; "acct:<id>" for a person's own training)
  and has a name ("puzzles", "game:<id>"). The first read of a document that is not here yet falls back
  to its old file, so nothing stored before the database is lost; the next write moves it in.
- Tables: accounts, sessions and sign-in links, connected chess accounts, background jobs, the engine's
  evaluation cache and usage (tokens, engine time).

SQLite now, so the app needs no database server; the SQL is plain enough to move to Postgres when the
app runs on more than one machine.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS docs (
  owner TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (owner, name));

CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY, email TEXT UNIQUE, created_at REAL NOT NULL, plan TEXT NOT NULL DEFAULT 'free');

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  created_at REAL NOT NULL, last_seen REAL NOT NULL, expires_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS login_links (
  token_hash TEXT PRIMARY KEY, email TEXT, account_id TEXT, purpose TEXT NOT NULL,
  created_at REAL NOT NULL, expires_at REAL NOT NULL, used_at REAL);

CREATE TABLE IF NOT EXISTS connections (
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, platform TEXT NOT NULL,
  username TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY (account_id, platform, username));
CREATE INDEX IF NOT EXISTS connections_by_name ON connections (platform, username);

CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL, status TEXT NOT NULL,
  stage TEXT, done INTEGER, total INTEGER, error TEXT, attempts INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs (status);

CREATE TABLE IF NOT EXISTS engine_cache (
  fen TEXT NOT NULL, setting TEXT NOT NULL, engine TEXT NOT NULL, result TEXT NOT NULL,
  created_at REAL NOT NULL, PRIMARY KEY (fen, setting, engine));

CREATE TABLE IF NOT EXISTS players (
  platform TEXT NOT NULL, player_id TEXT NOT NULL, username TEXT NOT NULL, status TEXT, checked_at REAL NOT NULL,
  PRIMARY KEY (platform, player_id));
CREATE INDEX IF NOT EXISTS players_by_name ON players (platform, username);

CREATE TABLE IF NOT EXISTS ownership (
  platform TEXT NOT NULL, player_id TEXT NOT NULL, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  verified_at REAL NOT NULL, PRIMARY KEY (platform, player_id));
CREATE INDEX IF NOT EXISTS ownership_by_account ON ownership (account_id);

CREATE TABLE IF NOT EXISTS challenges (
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, platform TEXT NOT NULL,
  player_id TEXT NOT NULL, code_hash TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL,
  checks INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (account_id, platform));

CREATE TABLE IF NOT EXISTS excluded (
  platform TEXT NOT NULL, player_id TEXT NOT NULL, username TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY (platform, player_id));
CREATE INDEX IF NOT EXISTS excluded_by_name ON excluded (platform, username);

CREATE TABLE IF NOT EXISTS oauth_states (
  state_hash TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  provider TEXT NOT NULL, verifier TEXT NOT NULL, redirect_uri TEXT NOT NULL,
  created_at REAL NOT NULL, expires_at REAL NOT NULL);

CREATE TABLE IF NOT EXISTS coach_invites (
  code TEXT PRIMARY KEY, coach_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  created_at REAL NOT NULL, expires_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS coach_invites_by_coach ON coach_invites (coach_id);

CREATE TABLE IF NOT EXISTS coaching (
  id TEXT PRIMARY KEY, coach_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  student_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, username TEXT NOT NULL,
  focus TEXT, note TEXT, focus_at REAL, created_at REAL NOT NULL, UNIQUE (coach_id, student_id));
CREATE INDEX IF NOT EXISTS coaching_by_student ON coaching (student_id);

CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT, feature TEXT NOT NULL, model TEXT,
  tokens_in INTEGER NOT NULL DEFAULT 0, tokens_out INTEGER NOT NULL DEFAULT 0,
  engine_ms INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS usage_by_account ON usage (account_id, at);
"""


class Database:
    """One SQLite file, shared by every thread (a connection per thread, writes serialised)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write = threading.Lock()
        with self.tx() as c:
            c.executescript(_SCHEMA)
            c.execute("INSERT OR IGNORE INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.c = c
        return c

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """A write transaction: all of it or none of it."""
        c = self.conn()
        with self._write:
            try:
                c.execute("BEGIN IMMEDIATE")
                yield c
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise

    def one(self, sql: str, args: tuple = ()) -> sqlite3.Row | None:
        return self.conn().execute(sql, args).fetchone()

    def all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.conn().execute(sql, args).fetchall()

    # ---------- documents ----------

    def get(self, owner: str, name: str, legacy: Path | None = None, default: Any = None) -> Any:
        row = self.one("SELECT data FROM docs WHERE owner=? AND name=?", (owner, name))
        if row is not None:
            return json.loads(row["data"])
        if legacy is not None and legacy.exists():  # stored before the database: read it from its file
            return json.loads(legacy.read_text(encoding="utf-8"))
        return default

    def put(self, owner: str, name: str, data: Any) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO docs VALUES (?,?,?,?) ON CONFLICT(owner,name) DO UPDATE SET data=excluded.data,"
                      " updated_at=excluded.updated_at", (owner, name, json.dumps(data, ensure_ascii=False), time.time()))

    def has(self, owner: str, name: str, legacy: Path | None = None) -> bool:
        if self.one("SELECT 1 FROM docs WHERE owner=? AND name=?", (owner, name)):
            return True
        return legacy is not None and legacy.exists()

    def names(self, owner: str, prefix: str) -> list[str]:
        rows = self.all("SELECT name FROM docs WHERE owner=? AND name LIKE ? ESCAPE '\\'",
                        (owner, prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"))
        return [r["name"] for r in rows]

    def docs(self, owner: str, prefix: str = "") -> dict[str, Any]:
        return {n: self.get(owner, n) for n in self.names(owner, prefix)}

    def drop_owner(self, owner: str) -> int:
        with self.tx() as c:
            return c.execute("DELETE FROM docs WHERE owner=?", (owner,)).rowcount

    def move_owner(self, src: str, dst: str) -> None:
        """Give every document of one owner to another (the other's own documents win)."""
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO docs SELECT ?, name, data, updated_at FROM docs WHERE owner=?", (dst, src))
            c.execute("DELETE FROM docs WHERE owner=?", (src,))


_open: dict[Path, Database] = {}
_open_guard = threading.Lock()


def for_root(root: Path) -> Database:
    """The database that sits in a data folder (reviews/blint.db for the app; a test's own temp folder)."""
    path = (Path(root) / "blint.db").resolve()
    with _open_guard:
        if path not in _open:
            _open[path] = Database(path)
        return _open[path]


def user_owner(username: str) -> str:
    """The owner of what is derived from a chess.com player's public games (shared)."""
    return f"user:{username.lower()}"


def account_owner(account_id: str) -> str:
    """The owner of one person's own training (answers, schedule, rewards)."""
    return f"acct:{account_id}"
