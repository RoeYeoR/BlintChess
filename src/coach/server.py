"""The BlintChess server: the web app at / and the API it talks to under /api.

    python -m coach.server        # http://127.0.0.1:8000

Fair play by construction: games are fetched from the chess.com public
archive, which only contains finished games. A game still in progress is
simply "not found", so the coach cannot be used during play.
"""

from __future__ import annotations

import html
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs

import anthropic
import chess
import chess.engine
import chess.pgn
import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import accounts
from . import coaching
from . import db as dbs
from . import i18n
from . import identity
from . import jobs as joblog
from . import lichess
from . import limits
from . import mailer
from . import mastery
from . import weekplan
from . import skills
from . import usage
from .enginecache import EngineCache, engine_id
from . import profile as profiles
from .flash import FlashBook, atlas, pattern_name
from . import games as gamelist
from .patterns import analyse_mistake, find_decoys
from . import recurrence
from .labels import LabelBook
from .labels import page as label_page
from . import puzzles as puzzles_mod
from .puzzles import PuzzleBook
from .gear import Wardrobe
from .recap import weekly
from . import rematch
from .motifs import _Probe
from .why import explain
from .analysis import PROJECT_ROOT, find_stockfish
from .chesscom import ChessComClient
from . import sources
from .explain import explain_review
from .report import render
from .replay import REPLAY_VERSION
from .review import lessons_pgn, review_pgn
from .script import write_script

REVIEWS_DIR = PROJECT_ROOT / "reviews"
_GAME_ID_RE = re.compile(r"^(?:\d{5,20}|[A-Za-z0-9]{8})$")  # chess.com: a number; Lichess: 8 letters and digits
_USERNAME_RE = re.compile(r"^(?:lichess\.)?[A-Za-z0-9_-]{2,50}$")  # a Lichess player: lichess.<name> (sources.py)

load_dotenv(PROJECT_ROOT / ".env")
app = FastAPI(title="BlintChess")
WEB_DIR = PROJECT_ROOT / "web"  # the web app; mounted at / after every API route (end of this file)
# The report page uses the app's own typefaces.
if (WEB_DIR / "fonts").is_dir():
    app.mount("/fonts", StaticFiles(directory=WEB_DIR / "fonts"), name="fonts")

# ---------- limits: requests per minute and request size (limits.py) ----------

_buckets = limits.Buckets()
_LOOPBACK = ("127.0.0.1", "::1", "localhost", "testclient")
_PROXIED = ("cf-connecting-ip", "x-forwarded-for")  # set by Cloudflare's tunnel (or another proxy in front)


def _client_ip(request: Request) -> str:
    """Who is asking. Behind the Cloudflare tunnel every request reaches us from this computer, so the
    visitor's own address comes from the header Cloudflare sets (only trusted from this computer)."""
    peer = request.client.host if request.client else "?"
    if peer in _LOOPBACK:
        return (request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
                or peer)
    return peer


@app.middleware("http")
async def _https(request: Request, call_next):
    """A visitor who came by http:// (through the tunnel) goes to the same page on https://."""
    if "cf-connecting-ip" in request.headers and '"http"' in request.headers.get("cf-visitor", ""):
        return RedirectResponse(str(request.url.replace(scheme="https")), status_code=308)
    return await call_next(request)


_ASSET = re.compile(r"^/(?:[\w/-]+\.(?:js|css|html|png|webp|svg|jpg)|)$")


@app.middleware("http")
async def _fresh_app(request: Request, call_next):
    """The app's own pages, scripts, styles and pictures (pieces, icons, the board's frame) are checked with the
    server on every load (a quick 304 when unchanged), so an update reaches every browser at once instead of after
    its cache guesses it stale: a new picture under an old name must not stay hidden behind the old one."""
    response = await call_next(request)
    if request.method in ("GET", "HEAD") and _ASSET.match(request.url.path) and "cache-control" not in response.headers:
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def _limit(request: Request, call_next):
    kind = limits.kind_of(request.method, request.url.path)
    if kind is not None:
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > limits.MAX_BODY:
            return JSONResponse({"detail": "request too large"}, status_code=413)
        wait = _buckets.take(_client_ip(request), kind)
        if wait:
            return JSONResponse({"detail": "too many requests, slow down"}, status_code=429,
                                headers={"Retry-After": str(max(1, round(wait)))})
    return await call_next(request)


_PLAYER_PATH = re.compile(r"^/(?:api/(?:games|profile|gear|briefing|atlas|transfer|today|labels|flash|puzzles)|label)/((?:lichess\.)?[A-Za-z0-9_-]{2,50})(?:/|$)")


@app.middleware("http")
async def _respect_exclusions(request: Request, call_next):
    """A player who asked not to be analysed is not analysed, for anyone (identity.py)."""
    m = _PLAYER_PATH.match(request.url.path)
    if m and identity.excluded(_db(), m.group(1)):
        return JSONResponse({"detail": "excluded", "message": "this player asked not to be analysed"}, status_code=403)
    return await call_next(request)


# ---------- who is asking: an account per person (accounts.py) ----------


def _db() -> dbs.Database:
    """The database in the data folder (looked up each time, so tests can point the folder elsewhere)."""
    return dbs.for_root(REVIEWS_DIR)


SESSION_COOKIE = "blint_sid"


def _set_session(request: Request, response: Response, token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=accounts.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=request.url.scheme == "https", path="/")


def me(request: Request, response: Response) -> str:
    """The account of whoever is asking. A first visit gets an anonymous account and a session cookie, so
    training is saved from the first answer, with no sign-up."""
    account = accounts.session_account(_db(), request.cookies.get(SESSION_COOKIE))
    if account is None:
        account = accounts.new_account(_db())
        _set_session(request, response, accounts.new_session(_db(), account))
    return account


def _local(request: Request) -> bool:
    """A browser on this computer itself: not a visitor through the tunnel, and the server not set up as a
    public one."""
    host = request.client.host if request.client else ""
    return (host in _LOOPBACK and not any(h in request.headers for h in _PROXIED)
            and not os.environ.get("BLINT_PUBLIC"))


_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class ReviewRequest(BaseModel):
    username: str
    game_id: str
    lang: str = "he"  # "he", "en", ...; unknown codes fall back to Hebrew
    refresh: bool = False
    # Read off the page once it shows the game is over, for when the archive
    # has not caught up yet (it can lag a few minutes behind the game's end).
    moves: list[str] | None = None
    color: str | None = None  # "white" / "black": the player's side
    result: str | None = None  # the page's result line, e.g. "Black Won on time"


_RESULT_RE = re.compile(r"\b(white|black)\s+won\b", re.I)


def pgn_from_page(username: str, moves: list[str], color: str, result: str) -> str:
    """A PGN for a finished game seen on the page. Raises ValueError on illegal moves."""
    if color not in ("white", "black") or not 1 <= len(moves) <= 600:
        raise ValueError("need the player's color and the moves")
    game = chess.pgn.Game()
    node = game
    board = chess.Board()
    for san in moves:
        move = board.parse_san(san)  # ValueError if the move is illegal here
        node = node.add_variation(move)
        board.push(move)
    won = _RESULT_RE.search(result or "")
    you = re.search(r"\byou\s+(won|lost)\b", result or "", re.I)
    if board.is_checkmate():
        outcome = "0-1" if board.turn == chess.WHITE else "1-0"
    elif won:
        outcome = "1-0" if won.group(1).lower() == "white" else "0-1"
    elif you:
        white_won = (you.group(1).lower() == "won") == (color == "white")
        outcome = "1-0" if white_won else "0-1"
    elif re.search(r"draw|stalemate|repetition|agreement|insufficient", result or "", re.I):
        outcome = "1/2-1/2"
    else:
        raise ValueError("unknown result")
    me, opponent = username, "opponent"
    game.headers["White"], game.headers["Black"] = (me, opponent) if color == "white" else (opponent, me)
    game.headers["Result"] = outcome
    game.headers["Termination"] = result or ""
    return str(game)


def _key(game_id: str, lang: str | None) -> str:
    """Where a review lives: one per game and language (Hebrew keeps the plain game id)."""
    code = i18n.get(lang).code
    return game_id if code == i18n.DEFAULT.code else f"{game_id}.{code}"


def _lock_for(game_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(game_id, threading.Lock())


# Analyses run in the background and the app polls for them: a request
# that stays open for a minute is fragile (proxies and browsers cut long
# requests off), and the page can show progress while it waits.
_jobs: dict[str, dict] = {}  # review key -> {"status", "stage", "started", "error"}
_executor = ThreadPoolExecutor(max_workers=2)
MAX_QUEUED_REVIEWS = int(os.environ.get("BLINT_MAX_QUEUED_REVIEWS", "8"))  # beyond this, "busy, try again"


def _engine_cache(depth: int, path: str) -> EngineCache:
    """Evaluations kept in the database, for this search setting and this engine."""
    return EngineCache(_db(), f"depth{depth}/multipv2", engine_id(path))


def _load_review(game_id: str) -> dict | None:
    json_path, html_path = _paths(game_id)
    if not (json_path.exists() and html_path.exists()):
        return None
    data = json.loads(json_path.read_text(encoding="utf-8"))
    # Reviews saved by an older version of the replay are rebuilt.
    return data if data.get("replay", {}).get("version") == REPLAY_VERSION else None


def _job_view(game_id: str) -> dict:
    job = _jobs[game_id]
    view = {"status": job["status"], "stage": job["stage"], "elapsed": round(time.time() - job["started"])}
    if job.get("total"):
        # How far the engine is, and the win-chance curve so far, for the card to draw live.
        view.update(done=job["done"], total=job["total"], curve=list(job["curve"]))
    if job.get("error"):
        view["error"] = job["error"]
    return view


def _run_review(req: "ReviewRequest", game: dict, account: str | None = None) -> None:
    key, lang = _key(req.game_id, req.lang), i18n.get(req.lang)
    job = _jobs[key]
    logged = joblog.start(_db(), "review", key)
    try:
        job["stage"] = "engine"
        job["done"], job["total"], job["curve"] = 0, None, []

        def progress(done: int, total: int, win: float) -> None:
            job["done"], job["total"] = done, total
            job["curve"].append(win)

        path = find_stockfish()
        t0 = time.perf_counter()
        with chess.engine.SimpleEngine.popen_uci(path) as engine:
            review = review_pgn(
                game["pgn"],
                sources.name(req.username),
                engine,
                game_url=game.get("url"),
                time_class=game.get("time_class"),
                lang=lang,
                progress=progress,
                cache=_engine_cache(14, path),
            )
        usage.record(_db(), account, "review.engine", engine_ms=round((time.perf_counter() - t0) * 1000))

        # The replay is templated from engine facts and costs nothing. The LLM
        # texts (report explanations and coach script) only run when enabled.
        data = review.to_dict()
        if os.environ.get("COACH_LLM") == "1" and usage.llm_allowed(_db(), account):
            job["stage"] = "writing"
            client = usage.Metered(anthropic.Anthropic(), _db(), account, "review.llm")
            with ThreadPoolExecutor(max_workers=2) as pool:
                explanations = pool.submit(explain_review, client, review, language=lang.llm_name)
                script = pool.submit(write_script, client, review, language=lang.llm_name)
                review.explanations = explanations.result()
                data = review.to_dict()
                data["script"] = script.result().to_dict()

        json_path, html_path = _paths(key)
        REVIEWS_DIR.mkdir(exist_ok=True)
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        html_path.write_text(render(data, lang), encoding="utf-8")
        _remember(req.username, req.game_id, data, game.get("end_time") or time.time())
        job["status"], job["stage"] = "ready", "done"
        joblog.finish(_db(), logged)
    except Exception as e:  # reported to the app through the job status
        job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"
        joblog.finish(_db(), logged, job["error"])


def _remember(username: str, game_id: str, data: dict, end_time: float) -> None:
    """Add a reviewed game to the player's profile. Never fails the review itself."""
    try:
        profiles.ProfileStore(REVIEWS_DIR, username).save(game_id, profiles.record(
            color=data["player_color"], result=data["result"], end_time=end_time, lessons=data.get("lessons", []),
            time_control=data.get("time_control"), time_class=data.get("time_class"), clock=data.get("clock"),
            opponent=data.get("black") if data.get("player_color") == "white" else data.get("white")))
    except (OSError, ValueError, KeyError):
        pass


def _paths(game_id: str):
    return REVIEWS_DIR / f"{game_id}.json", REVIEWS_DIR / f"{game_id}.html"


def find_stockfish_safe() -> str | None:
    try:
        return find_stockfish()
    except FileNotFoundError:
        return None


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "stockfish": bool(find_stockfish_safe()),
        "llm": bool(os.environ.get("ANTHROPIC_API_KEY")),
    }


_finished: dict[str, int] = {}  # game id -> end time (unix seconds)


@app.get("/api/games/{game_id}/status")
def game_status(game_id: str, username: str, lang: str = "he") -> dict:
    """Whether the game is over, i.e. already in the player's public archive.

    Only a finished game is ever analysed, so nothing coach-related can
    help during a live game.
    """
    if not _GAME_ID_RE.match(game_id) or not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid game id or username")
    if game_id not in _finished:
        game = _games_client(username).find_game(sources.name(username), game_id)
        if game is not None:
            _finished[game_id] = game.get("end_time", 0)
    return {
        "finished": game_id in _finished,
        "ended_at": _finished.get(game_id),
        "reviewed": _paths(_key(game_id, lang))[0].exists(),
    }


@app.post("/api/reviews")
def create_review(req: ReviewRequest, account: str = Depends(me)) -> dict:
    """Start (or join) the analysis of a game. Returns at once; poll GET /api/reviews/{id}."""
    if not _GAME_ID_RE.match(req.game_id):
        raise HTTPException(400, "game_id must be the id from the game URL")
    if not _USERNAME_RE.match(req.username):
        raise HTTPException(400, "invalid username")
    if identity.excluded(_db(), req.username):
        raise HTTPException(403, "this player asked not to be analysed")

    key = _key(req.game_id, req.lang)
    url = f"/reviews/{req.game_id}?lang={i18n.get(req.lang).code}"
    with _lock_for(key):
        if not req.refresh and (data := _load_review(key)) is not None:
            return {"status": "ready", "url": url, "cached": True, "review": data}
        if _jobs.get(key, {}).get("status") == "running":
            return _job_view(key)

        game = _games_client(req.username).find_game(sources.name(req.username), req.game_id)
        if game is None and req.moves:
            try:
                game = {"pgn": pgn_from_page(req.username, req.moves, req.color or "", req.result or "")}
            except ValueError as e:
                raise HTTPException(400, f"could not read the game from the page: {e} (result line: {req.result!r})") from e
        if game is None:
            raise HTTPException(
                404,
                "game_not_found: the game is not in this player's archive. "
                "Games appear there only after they end.",
            )
        if sum(1 for j in _jobs.values() if j.get("status") == "running") >= MAX_QUEUED_REVIEWS:
            raise HTTPException(503, "busy: too many analyses running, try again in a minute",
                                headers={"Retry-After": "60"})
        _jobs[key] = {"status": "running", "stage": "engine", "started": time.time()}
        _executor.submit(_run_review, req, game, account)
        return _job_view(key)


@app.get("/api/reviews/{game_id}")
def review_status(game_id: str, lang: str = "he") -> dict:
    """Progress of an analysis: running (with its stage), error, or ready with the review."""
    if not _GAME_ID_RE.match(game_id):
        raise HTTPException(400, "invalid game id")
    key = _key(game_id, lang)
    job = _jobs.get(key)
    if job is None or job["status"] == "ready":
        data = _load_review(key)
        if data is not None:
            return {"status": "ready", "url": f"/reviews/{game_id}?lang={i18n.get(lang).code}", "review": data}
        if job is None:
            raise HTTPException(404, "no analysis for this game; POST /api/reviews starts one")
    return _job_view(key)


def _legal(board: chess.Board) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for mv in board.legal_moves:
        out.setdefault(chess.square_name(mv.from_square), [])
        to = chess.square_name(mv.to_square)
        if to not in out[chess.square_name(mv.from_square)]:
            out[chess.square_name(mv.from_square)].append(to)
    return out


@app.get("/api/position")
def get_position(fen: str, move: str | None = None) -> dict:
    """Trying moves on a review's board: the legal moves of a position and, given a move (from+to, a pawn
    reaching the last rank becomes a queen unless the move names another piece), the position after it.
    No engine here: only the rules."""
    try:
        board = chess.Board(fen)
    except ValueError:
        raise HTTPException(400, "invalid position")
    if not board.is_valid():
        raise HTTPException(400, "invalid position")
    san = None
    if move:
        try:
            mv = chess.Move.from_uci(move)
        except ValueError:
            raise HTTPException(400, "invalid move")
        piece = board.piece_at(mv.from_square)
        if piece and piece.piece_type == chess.PAWN and chess.square_rank(mv.to_square) in (0, 7) and not mv.promotion:
            mv.promotion = chess.QUEEN
        if mv not in board.legal_moves:
            raise HTTPException(400, "illegal move")
        san = board.san(mv)
        board.push(mv)
    return {"fen": board.fen(), "san": san, "legal": _legal(board), "over": board.is_game_over()}


@app.api_route("/reviews/{game_id}", methods=["GET", "HEAD"], response_class=HTMLResponse)
def get_review(game_id: str, lang: str = "he") -> str:
    if not _GAME_ID_RE.match(game_id):
        raise HTTPException(400, "invalid game id")
    key = _key(game_id, lang)
    # Drawn again from the saved review, so older reviews get the current design too, with the other
    # games where each mistake also cost the player.
    if (data := _load_review(key)) is not None:
        try:
            records = profiles.ProfileStore(REVIEWS_DIR, data.get("player") or "").records()
        except ValueError:
            records = []
        try:
            return render(data, i18n.get(lang), profiles.recurring(records, game_id))
        except (KeyError, ValueError):  # a partial or older review: the page saved with it still works
            pass
    _, html_path = _paths(key)
    if not html_path.exists():
        raise HTTPException(404, "no review for this game yet")
    return html_path.read_text(encoding="utf-8")


# ---------- the blind-spot profile ----------

_profile_jobs: dict[str, dict] = {}  # username -> {"status", "done", "total", "started", "error"}


class ProfileRequest(BaseModel):
    games: int = profiles.WINDOW


def _game_id(game: dict) -> str:
    return game.get("url", "").rstrip("/").rsplit("/", 1)[-1]


def _build_profile(username: str, count: int) -> None:
    """Analyse the player's recent games that are not in the profile yet (one engine, one game at a time)."""
    job = _profile_jobs[username]
    logged = joblog.start(_db(), "profile", username)
    try:
        store = profiles.ProfileStore(REVIEWS_DIR, username)
        recent = [g for g in _recent_games(username, count) if g.get("pgn") and _GAME_ID_RE.match(_game_id(g))]
        # a game analysed before the chances were read (no "tactics") is read again, once
        old = {r["game_id"] for r in store.records() if r.get("game_id") and r.get("tactics") is None}
        todo = [g for g in recent if not store.has(_game_id(g)) or _game_id(g) in old]
        job["total"] = len(todo)
        joblog.update(_db(), logged, total=len(todo), done=0)
        path = find_stockfish()
        cache = _engine_cache(12, path)
        t0 = time.perf_counter()
        with chess.engine.SimpleEngine.popen_uci(path) as engine:
            for game in todo:
                try:
                    found = lessons_pgn(game["pgn"], sources.name(username), engine, cache=cache)
                except ValueError:
                    found = None  # an odd PGN; the rest still count
                if found is not None:
                    store.save(_game_id(game), profiles.record(
                        color=found["color"], result=found["result"], end_time=game.get("end_time", 0),
                        lessons=found["lessons"], time_control=found["time_control"], time_class=game.get("time_class"),
                        clock=found.get("clock"), opponent=(gamelist.summary(game, sources.name(username)) or {}).get("opponent"),
                        tactics=found.get("tactics"), facts=found.get("facts")))
                job["done"] += 1
                job.setdefault("tried", []).append(_game_id(game))
                joblog.update(_db(), logged, done=job["done"])
        if todo:
            usage.record(_db(), None, "profile.engine", engine_ms=round((time.perf_counter() - t0) * 1000))
        job["status"] = "ready"
        joblog.finish(_db(), logged)
    except Exception as e:  # reported through the job status
        job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"
        joblog.finish(_db(), logged, job["error"])


DEEP_GAMES = int(os.environ.get("BLINT_DEEP_GAMES", "100"))  # how far back the profile reads, in the background
_game_lists: dict[str, tuple[float, int, list[dict]]] = {}  # username -> (fetched at, n, games)
_LIST_TTL = 120  # seconds: the home polls while games are analysed; chess.com is asked at most this often


def _recent_games(username: str, n: int) -> list[dict]:
    """The player's n newest games from chess.com or Lichess, kept for a couple of minutes."""
    key = username.lower()
    at, have, games = _game_lists.get(key, (0.0, 0, []))
    if time.time() - at > _LIST_TTL or have < n:
        games = _games_client(key).games(sources.name(key), n)
        _game_lists[key] = (time.time(), n, games)
    return games[:n]


def _start_build(username: str, count: int) -> dict:
    key = username.lower()
    if _profile_jobs.get(key, {}).get("status") != "running":
        _profile_jobs[key] = {"status": "running", "done": 0, "total": None, "started": time.time()}
        threading.Thread(target=_build_profile, args=(key, count), daemon=True).start()
    return _profile_jobs[key]


@app.get("/api/games/{username}")
def list_games(username: str, n: int = 25, lang: str = "he") -> dict:
    """The home screen: the player's recent games, newest first, each with how far it is analysed,
    and the costliest mistake of the latest game as a puzzle. Games not analysed yet start being
    analysed in the background (newest first); poll this to watch them fill in."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid username")
    n = max(1, min(n, gamelist.MOST))
    site = sources.platform(username)
    try:
        games = _recent_games(username, n)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            raise HTTPException(404, f"user_not_found: no {site} player by this name") from None
        raise HTTPException(502, f"{site} answered {e.response.status_code}") from None
    except httpx.HTTPError:
        raise HTTPException(502, f"could not reach {site}") from None
    store = profiles.ProfileStore(REVIEWS_DIR, username)
    records = store.records()
    analysed = {r["game_id"]: r for r in records if r.get("game_id")}
    for g in games:
        rec = analysed.get(gamelist.game_id(g))
        if rec is not None and not rec.get("opponent") and (row := gamelist.summary(g, sources.name(username))):
            rec["opponent"] = row["opponent"]
            store.save(rec["game_id"], {k: v for k, v in rec.items() if k != "game_id"})
    reviewed = {gamelist.game_id(g) for g in games if _GAME_ID_RE.match(gamelist.game_id(g)) and _paths(_key(gamelist.game_id(g), lang))[0].exists()}
    rows = gamelist.listing(games, sources.name(username), analysed, reviewed)
    # Analyse what is still pending, unless a build is running, just failed (a minute's rest), or
    # already tried those games (an odd PGN stays pending rather than being retried on every poll).
    job = _profile_jobs.get(username.lower()) or {}
    tried = set(job.get("tried", []))
    pending = [r["id"] for r in rows if r["state"] == "pending" and r["id"] not in tried]
    resting = job.get("error") and time.time() - job.get("started", 0) < 60
    if pending and job.get("status") != "running" and not resting:
        job = _start_build(username, n)
    elif DEEP_GAMES > n and not pending and job.get("status") != "running" and not resting and not job.get("deep"):
        # the listed games are done: go further back, so strengths and weaknesses rest on many games
        job = _start_build(username, DEEP_GAMES)
        job["deep"] = True
    view = {k: v for k, v in job.items() if k != "tried"} or None
    return {"games": rows, "build": view, "spotlight": gamelist.spotlight(records, i18n.get(lang), time.time())}


@app.post("/api/profile/{username}/build")
def build_profile(username: str, req: ProfileRequest | None = None) -> dict:
    """Start analysing the player's recent games for the profile. Poll GET /api/profile/{username}."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    key = username.lower()
    count = max(1, min((req or ProfileRequest()).games, max(DEEP_GAMES, gamelist.MOST)))
    return _start_build(key, count)


@app.get("/api/profile/{username}")
def get_profile(username: str, lang: str = "he", game_id: str | None = None, mission: str | None = None,
                account: str = Depends(me)) -> dict:
    """The player's blind spots in their language; for one game, what the coach remembers about
    it and whether it kept the mission the briefing gave before it."""
    if not _USERNAME_RE.match(username) or (game_id is not None and not _GAME_ID_RE.match(game_id)):
        raise HTTPException(400, "invalid username or game id")
    records = profiles.ProfileStore(REVIEWS_DIR, username).records()
    built = profiles.build(records, i18n.get(lang), game_id, mission=mission)
    if built["mission"] is not None:
        Wardrobe(REVIEWS_DIR, username, account).record_mission(game_id, built["mission"]["done"])
    _connect(account, username)
    wardrobe = Wardrobe(REVIEWS_DIR, username, account)
    week = weekly(records, PuzzleBook(REVIEWS_DIR, username, account).schedule(), wardrobe.missions(), i18n.get(lang), time.time())
    return {**built, "gear": wardrobe.gear(i18n.get(lang)), "week": week, "skills": skills_view(records, i18n.get(lang)), "build": {k: v for k, v in (_profile_jobs.get(username.lower()) or {}).items() if k != "tried"} or None}


def skills_view(records: list[dict], L: i18n.Lang) -> dict | None:
    """Strengths, weaknesses and every theme's count, with the themes' names in the player's language."""
    s = skills.infer(records)
    if s is None:
        return None
    name = lambda row: {**row, "name": L.t(f"theme.{row['theme']}")}  # noqa: E731
    return {**s, "themes": [name(r) for r in s["themes"]], "strengths": [name(r) for r in s["strengths"]],
            "weaknesses": [name(r) for r in s["weaknesses"]],
            "practice": [{"theme": t, "name": L.t(f"theme.{t}")} for t in skills.priorities(s)[:5]]}


@app.get("/api/gear/{username}")
def get_gear(username: str, lang: str = "he", account: str = Depends(me)) -> dict:
    """Blint's accessories: which are earned, and how close the others are."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    return {"gear": Wardrobe(REVIEWS_DIR, username, account).gear(i18n.get(lang))}


@app.get("/api/briefing/{username}")
def get_briefing(username: str, lang: str = "he") -> dict:
    """One mission for the next game, from the player's blind spots. Shown only before a game starts."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    records = profiles.ProfileStore(REVIEWS_DIR, username).records()
    return {"briefing": profiles.briefing(records, i18n.get(lang), day=int(time.time() // 86400))}


# ---------- flash drills: the player's own patterns, two seconds each ----------

_flash_jobs: dict[str, dict] = {}  # username -> {"status", "done", "total", "error"}
_FLASH_ID_RE = re.compile(r"^(?:\d{5,20}|[A-Za-z0-9]{8})-s?\d{1,4}$")  # s: a safe position (a decoy)


def _build_flash(username: str) -> None:
    """Reduce every new mistake to its kernel and pattern (one engine, one mistake at a time)."""
    job = _flash_jobs[username]
    try:
        book = FlashBook(REVIEWS_DIR, username)
        records = profiles.ProfileStore(REVIEWS_DIR, username).records()
        todo = book.pending(records)
        games = book.pending_decoys(records, REVIEWS_DIR)
        scans = book.pending_scans(records, REVIEWS_DIR)
        job["total"] = len(todo) + len(games) + len(scans)
        with chess.engine.SimpleEngine.popen_uci(find_stockfish()) as engine:
            for lesson_id, lesson in todo:
                try:
                    analysis = analyse_mistake(lesson["fen_before"], lesson["played"], lesson["killer"], engine)
                except ValueError:
                    analysis = {"status": "bad"}  # an odd position; the rest still count
                book.save_analysis(lesson_id, analysis)
                job["done"] += 1
            for game_id in games:  # then the safe positions, the "nothing here" drills
                review = json.loads((REVIEWS_DIR / f"{game_id}.json").read_text(encoding="utf-8"))
                try:
                    items = find_decoys(review["sans"], review["player_color"], review["win_probs"], engine)
                except (KeyError, ValueError):
                    items = []
                book.save_decoys(game_id, items)
                job["done"] += 1
            for game_id in scans:  # last, the slowest: every move's traps, for the transfer measure
                review = json.loads((REVIEWS_DIR / f"{game_id}.json").read_text(encoding="utf-8"))
                try:
                    plies = recurrence.scan_game(review["sans"], review["player_color"], engine, known=book.known_patterns(game_id))
                except (KeyError, ValueError):
                    plies = []
                book.save_scan(game_id, plies)
                job["done"] += 1
        job["status"] = "ready"
    except Exception as e:  # reported through the job status
        job["status"], job["error"] = "error", f"{type(e).__name__}: {e}"


class FlashAnswer(BaseModel):
    correct: bool
    ms: int
    threat: bool | None = None  # found the punishing move
    defend: bool | None = None  # found a move that held
    transfer: bool | None = None  # saw the same pattern in a puzzle
    lang: str = "he"  # for the pattern's level in the answer


def _flash_book(username: str, account: str | None = None) -> tuple[FlashBook, list[dict]]:
    """The player's flash book (with this person's answers) and games; new mistakes start being
    analysed in the background."""
    key = username.lower()
    book = FlashBook(REVIEWS_DIR, key, account)
    records = profiles.ProfileStore(REVIEWS_DIR, key).records()
    if (book.pending(records) or book.pending_decoys(records, REVIEWS_DIR) or book.pending_scans(records, REVIEWS_DIR)) and _flash_jobs.get(key, {}).get("status") != "running":
        _flash_jobs[key] = {"status": "running", "done": 0, "total": None}
        threading.Thread(target=_build_flash, args=(key,), daemon=True).start()
    return book, records


@app.get("/api/atlas/{username}")
def get_atlas(username: str, lang: str = "he", account: str = Depends(me)) -> dict:
    """The player's patterns: how often each cost them, and how well they see it now."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    book, records = _flash_book(username, account)
    L = i18n.get(lang)
    levels = _levels(username, account, book, L)
    patterns = atlas(book, records, L)
    for p in patterns:  # how well each is known: new, practicing, reliable, strong, and what the next level needs
        p["mastery"] = levels.get(p["pattern"]) or mastery.describe(mastery.level([]), L)
    return {"build": _flash_jobs.get(username.lower()), "patterns": patterns}


def _levels(username: str, account: str | None, book: FlashBook, L: i18n.Lang) -> dict[str, dict]:
    """Every pattern's level, from this person's drill and puzzle answers (mastery.py)."""
    return mastery.all_levels(book.answers(), PuzzleBook(REVIEWS_DIR, username, account).schedule(), book.analyses(), L)


def _with_mastery(username: str, account: str | None, item_id: str, L: i18n.Lang, save) -> dict:
    """Save one answer (`save()`), and say what it did to its pattern's level."""
    book = FlashBook(REVIEWS_DIR, username, account)
    a = book.analyses().get(item_id) or {}
    pattern = a.get("pattern")
    before = _levels(username, account, book, L).get(pattern) if pattern else None
    out = save()
    if pattern:
        after = _levels(username, account, book, L).get(pattern)
        if after:
            out["mastery"] = {**mastery.change(before, after), "pattern": pattern,
                              "pattern_name": pattern_name(a["motif"], a["won"], L) if a.get("motif") else None}
    return out


@app.get("/api/transfer/{username}")
def get_transfer(username: str, account: str = Depends(me)) -> dict:
    """Does drilling a pattern make it rarer in real games? Misses per opportunity, before and after
    the first drill, next to the patterns never drilled."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    book, records = _flash_book(username, account)
    return {"build": _flash_jobs.get(username.lower()),
            **recurrence.transfer(book.scans(), records, book.answers(), book.analyses())}


# ---------- today: one training session, built from what is due ----------

_TODAY_MOST = 10  # positions in a day's session: a short daily habit, not a grind


def _refresh_games(username: str) -> None:
    """Fetch the game list (and so start analysing new games) without making the caller wait."""
    try:
        list_games(username, 25, "en")
    except Exception:  # chess.com slow or down: today's session still works from what is analysed
        pass


def today_items(puzzles: list[dict], drills: list[dict], most: int = _TODAY_MOST) -> list[dict]:
    """One sequence from both. What is due back comes first (reviews are what repetition is for), then
    new positions fill the rest; with `most` reviews waiting there is nothing new that day. In each part
    a puzzle, then two flash positions, and again, so the session has rhythm; never the same mistake twice
    (a puzzle and a drill can come from the same moment), and not the same pattern twice in a row when
    another can come between. Each item says why it is there ("due" or "new")."""
    seen = {p["id"] for p in puzzles}
    drills = [d for d in drills if d["id"] not in seen]
    review = lambda x, kind: bool(x.get("last")) if kind == "puzzle" else x.get("why") == "due"  # noqa: E731

    def rhythm(ps: list[dict], ds: list[dict], room: int) -> list[dict]:
        out, pi, di = [], 0, 0
        while len(out) < room and (pi < len(ps) or di < len(ds)):
            if pi < len(ps):
                out.append({**ps[pi], "kind": "puzzle"})
                pi += 1
            for _ in range(2):
                if di < len(ds) and len(out) < room:
                    out.append({**ds[di], "kind": "drill"})
                    di += 1
        return out

    due = rhythm([p for p in puzzles if review(p, "puzzle")], [d for d in drills if review(d, "drill")], most)
    new = rhythm([p for p in puzzles if not review(p, "puzzle")], [d for d in drills if not review(d, "drill")], most - len(due))
    # a new position for one of the player's weakest themes says so ("weak")
    items = [{**x, "why": "due"} for x in due] + [{**x, "why": "weak" if x.get("focus_theme") else "new"} for x in new]
    for i in range(1, len(items) - 1):  # interleave: a pattern twice in a row swaps with the next other one
        pat = items[i].get("pattern")
        if pat and pat == items[i - 1].get("pattern"):
            j = next((k for k in range(i + 1, len(items)) if items[k].get("pattern") != pat), None)
            if j is not None:
                items[i], items[j] = items[j], items[i]
    return items


def _week(username: str, account: str | None, book: FlashBook, records: list[dict], L: i18n.Lang, tz: int,
          coach: dict | None, priority: list[str]) -> dict | None:
    """This week's pattern (weekplan.py), kept for the whole week, with its goal and how the week goes.

    The week's pattern is the player's weakest theme (`priority`, from skills.py) that still has puzzles
    to practise; before the games are read for themes, the atlas pattern that cost most. A coach's focus
    is an atlas pattern and wins over both."""
    now = time.time()
    rows = atlas(book, records, L)
    levels = _levels(username, account, book, L)
    pbook = PuzzleBook(REVIEWS_DIR, username, account)
    answers, schedule = book.answers(), pbook.schedule()
    puzzles = pbook.all(L, now)
    tevs = mastery.theme_events(schedule, puzzles)
    live = {t for p in puzzles if (schedule.get(p["id"]) or {}).get("box", 0) < puzzles_mod.LEARNED for t in p.get("themes") or []}
    themes = [t for t in priority if t in live]
    trows = [{"pattern": f"theme:{t}", "weight": len(themes) - i, "games": 0, "last_seen": 0} for i, t in enumerate(themes)]
    levels = {**levels, **{f"theme:{t}": mastery.describe(mastery.level(tevs.get(t, [])), L) for t in themes}}
    start = weekplan.week_start(now, tz, sunday=L.code == "he")
    stored = book.db.get(book.own, "plan", None, {}) or {}
    choice = rows if coach or not trows else trows
    entry, new = weekplan.current(stored, choice, levels, start, forced=coach["pattern"] if coach else None,
                                  known={r["pattern"] for r in rows + trows})
    if not entry:
        return None
    if new:
        book.db.put(book.own, "plan", weekplan.save(stored, entry))
    pattern = entry["pattern"]
    theme = pattern[6:] if pattern.startswith("theme:") else None
    if theme:
        evs = tevs.get(theme, [])
        level = levels.get(pattern) or mastery.describe(mastery.level(evs), L)
        first = pbook.for_theme(L, theme, 1, now, puzzles)
        name = L.t(f"theme.{theme}")
        example = {"kernel": first[0]["fen"], "orientation": first[0]["orientation"],
                   "killer": {"from": None, "to": None}, "danger": []} if first else None
    else:
        evs = mastery.events(answers, schedule, book.analyses()).get(pattern, [])
        level = levels.get(pattern) or mastery.describe(mastery.level([]), L)
        row = next((r for r in rows if r["pattern"] == pattern), None)
        name = row["name"] if row else (coach or {}).get("name", pattern)
        example = row["example"] if row else None
    times = [a["at"] for a in answers if a.get("at")] + [t for e in schedule.values() for t, _ in e.get("log", [])]
    week = weekplan.progress(entry, level, evs, times, start, now)
    return {"pattern": pattern, "theme": theme, "name": name, "example": example, "by": "coach" if coach else "plan",
            **week, "goal_name": L.t(f"mastery.{week['goal']}") if week["goal"] else None}


@app.get("/api/today/{username}")
def get_today(username: str, lang: str = "he", tz: int = 0, account: str = Depends(me)) -> dict:
    """The home: today's session (due puzzles and flash positions in one sequence), the one thing to
    focus on, and the latest moment from the player's games. New games keep being analysed meanwhile."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    L = i18n.get(lang)
    key = username.lower()
    at, _, _ = _game_lists.get(key, (0.0, 0, []))
    if time.time() - at > _LIST_TTL and _profile_jobs.get(key, {}).get("status") != "running":
        threading.Thread(target=_refresh_games, args=(username,), daemon=True).start()
    _connect(account, username)
    book, records = _flash_book(username, account)
    priority = skills.priorities(skills.infer(records))  # the themes the games say the player most needs
    due = PuzzleBook(REVIEWS_DIR, username, account).due(L, priority=priority)
    drills = book.drills(records, L, n=8, due_only=True)  # due and new ones, with a safe position or two among them
    coach = _coach_focus(account, key, book, records, L)
    items = today_items(due["puzzles"], drills)
    week = _week(username, account, book, records, L, max(-900, min(tz, 900)), coach, priority)
    if week:  # the week's pattern gets three places (a theme's puzzles, or flash positions); the usual mix fills the rest
        if week["theme"]:
            mine = [{**m, "kind": "puzzle"} for m in PuzzleBook(REVIEWS_DIR, username, account).for_theme(L, week["theme"], 3)]
        else:
            mine = [{**m, "kind": "drill"} for m in book.drills(records, L, n=3, pattern=week["pattern"])]
        ids = {m["id"] for m in mine}
        rest = today_items([p for p in due["puzzles"] if p["id"] not in ids], [d for d in drills if d["id"] not in ids])
        mine = [{**m, "why": "coach" if coach else "week"} for m in mine]
        if coach:  # the coach's pattern opens the session
            items = (mine + rest)[:_TODAY_MOST]
        else:  # spread through the session: first, fourth and seventh
            items = rest[:_TODAY_MOST - len(mine)]
            for i, m in enumerate(mine):
                items.insert(min(i * 3, len(items)), m)
    built = profiles.build(records, L)
    job = {k: v for k, v in (_profile_jobs.get(key) or {}).items() if k != "tried"} or None
    return {
        "items": items,
        # the plan in two numbers: positions coming back, and new ones from the games
        "plan": {"due": sum(1 for x in items if x.get("why") == "due"), "new": sum(1 for x in items if x.get("why") == "new"),
                 "focus": sum(1 for x in items if x.get("why") in ("week", "coach")),
                 "weak": sum(1 for x in items if x.get("why") == "weak")},
        "practice": [{"theme": t, "name": L.t(f"theme.{t}")} for t in priority[:3]],
        "week": week,
        "focus": built["focus"],
        "spot": (built["blind_spots"] or [None])[0],
        "moment": gamelist.spotlight(records, L, time.time()),
        "games": len(records),
        "window": built["games"],  # the blind spots are counted over this many recent games
        "build": job,
        "flash_build": _flash_jobs.get(key),
        "coach": coach,
    }


# ---------- labelling kernels and names: the evaluation set for the pattern engine ----------

class LabelIn(BaseModel):
    usable: bool = True
    kernel: list[str] = []
    motif: str | None = None
    won: str | None = None


@app.get("/label/{username}", response_class=HTMLResponse)
def label_page_view(username: str, lang: str = "he") -> str:
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    return label_page(username, i18n.get(lang))


@app.get("/api/labels/{username}")
def get_labels(username: str, lang: str = "he") -> dict:
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    book = LabelBook(REVIEWS_DIR, username)
    return {"items": book.items(i18n.get(lang)), "stats": book.stats()}


@app.post("/api/labels/{username}/{lesson_id}")
def post_label(username: str, lesson_id: str, req: LabelIn) -> dict:
    if not _USERNAME_RE.match(username) or not _FLASH_ID_RE.match(lesson_id):
        raise HTTPException(400, "invalid username or mistake id")
    try:
        return LabelBook(REVIEWS_DIR, username).save(lesson_id, req.model_dump())
    except KeyError:
        raise HTTPException(404, "no such analysed mistake") from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.get("/api/flash/{username}")
def get_flash(username: str, lang: str = "he", n: int = 10, pattern: str | None = None, account: str = Depends(me)) -> dict:
    """Today's flash drills and the intuition score. New mistakes are analysed in the background
    first; while that runs, `build` says how far it is."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    book, records = _flash_book(username, account)
    return {"build": _flash_jobs.get(username.lower()), "games": len(records),
            "drills": book.drills(records, i18n.get(lang), n=max(1, min(n, 20)), pattern=pattern), "score": book.score()}


@app.post("/api/flash/{username}/{drill_id}")
def answer_flash(username: str, drill_id: str, req: FlashAnswer, account: str = Depends(me)) -> dict:
    """Record one answer: was the danger seen, and how fast. Returns the updated score."""
    if not _USERNAME_RE.match(username) or not _FLASH_ID_RE.match(drill_id):
        raise HTTPException(400, "invalid username or drill id")
    return _with_mastery(username, account, drill_id, i18n.get(req.lang), lambda: FlashBook(REVIEWS_DIR, username, account).record(
        drill_id, req.correct, max(0, min(req.ms, 60_000)), stages={"threat": req.threat, "defend": req.defend, "transfer": req.transfer}))


# ---------- personal puzzles ----------

_PUZZLE_ID_RE = re.compile(r"^(?:\d{5,20}|[A-Za-z0-9]{8})-c?\d{1,4}$")  # c: a chance missed in a game


class PuzzleAnswer(BaseModel):
    correct: bool
    lang: str = "he"


@app.get("/api/puzzles/{username}")
def get_puzzles(username: str, lang: str = "he", account: str = Depends(me)) -> dict:
    """Today's puzzles from the player's own mistakes: the ones due again first, then new ones."""
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid chess.com username")
    return PuzzleBook(REVIEWS_DIR, username, account).due(i18n.get(lang))


@app.post("/api/puzzles/{username}/{puzzle_id}")
def answer_puzzle(username: str, puzzle_id: str, req: PuzzleAnswer, account: str = Depends(me)) -> dict:
    """Record an answer and schedule the puzzle's next appearance."""
    if not _USERNAME_RE.match(username) or not _PUZZLE_ID_RE.match(puzzle_id):
        raise HTTPException(400, "invalid username or puzzle id")
    L = i18n.get(req.lang)
    book = PuzzleBook(REVIEWS_DIR, username, account)
    out = _with_mastery(username, account, puzzle_id, L, lambda: book.answer(puzzle_id, req.correct, L))
    puzzles = book.all(L, time.time())
    this = next((p for p in puzzles if p["id"] == puzzle_id), None)
    main = [t for t in (this or {}).get("themes") or [] if t not in ("endgame_tactic", "defense")]
    if main:  # how the theme goes in practice, over every puzzle that shows it
        row = skills.practice(book.schedule(), puzzles).get(main[0], {"right": 0, "tries": 0})
        out["theme"] = {"theme": main[0], "name": L.t(f"theme.{main[0]}"), **row}
    return out


# ---------- play the decisive moment again ----------

_engines: rematch.Engines | None = None


class RematchRequest(BaseModel):
    fen: str
    moves: list[str] = []
    rating: int | None = None


@app.post("/api/rematch")
def rematch_move(req: RematchRequest) -> dict:
    """The engine's reply (at the player's level) and a verdict on the player's last move."""
    global _engines
    if len(req.moves) > 2 * rematch.PLAYER_MOVES + 2:
        raise HTTPException(400, "too many moves")
    try:
        chess.Board(req.fen)
    except ValueError as e:
        raise HTTPException(400, "invalid position") from e
    if _engines is None:
        _engines = rematch.Engines(find_stockfish())
    try:
        return rematch.play(_engines, req.fen, req.moves, req.rating)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/explain")
def explain_move(fen: str, san: str, lang: str = "he") -> dict:
    """Why a move is good: what it does now, and where the engine's line pays off."""
    global _engines
    try:
        chess.Board(fen).parse_san(san)
    except ValueError as e:
        raise HTTPException(400, "invalid position or move") from e
    if _engines is None:
        _engines = rematch.Engines(find_stockfish())
    with _engines.lock:
        _engines._ensure()
        return explain(fen, san, _Probe(_engines.judge, depth=12), i18n.get(lang))


@app.get("/api/languages")
def languages() -> list[dict]:
    """The languages the coach writes in, for the app's settings."""
    return [{"code": L.code, "name": L.name, "rtl": L.rtl} for L in i18n.LANGS.values()]


# Last, so every API route above wins: the web app itself (index.html at /).
# ---------- the account: sign in by email, progress kept before accounts, privacy ----------

class EmailIn(BaseModel):
    email: str


@app.get("/api/me")
def get_me(request: Request, account: str = Depends(me)) -> dict:
    # can this browser sign in by email (a mail server, or this computer, where the link comes back)
    return {**accounts.info(_db(), account), "email_ok": mailer.configured() or _local(request)}


# ---------- chess.com players: proof that one is yours, and asking not to be analysed (identity.py) ----------

_resolved: dict[str, float] = {}


def _games_client(username: str):
    """The games client for this player's site (its methods take sources.name(username))."""
    return sources.LichessGames() if sources.platform(username) == sources.LICHESS else ChessComClient()


def _connect(account: str, username: str) -> None:
    """The account uses this player's games (a chess.com player is also looked up now and then)."""
    accounts.connect(_db(), account, sources.name(username), platform=sources.platform(username))
    if sources.platform(username) == sources.CHESSCOM:
        _resolve_soon(username)


def _resolve_soon(username: str) -> None:
    """Look the player up on chess.com now and then (in the background): a new username moves everything."""
    key = username.lower()
    if time.time() - _resolved.get(key, 0) < identity.RECHECK_SECONDS:
        return
    _resolved[key] = time.time()

    def run():
        try:
            identity.resolve(_db(), ChessComClient(), username)
        except Exception:
            pass  # chess.com not answering, or no such player: try again another day

    threading.Thread(target=run, daemon=True).start()


def _player(username: str) -> str:
    if not _USERNAME_RE.match(username):
        raise HTTPException(400, "invalid username")
    return username.lower()


def _chesscom_player(username: str) -> str:
    """Proof by a code in the profile is for chess.com; a Lichess player proves it by signing in."""
    name = _player(username)
    if sources.platform(name) != sources.CHESSCOM:
        raise HTTPException(400, "a Lichess player proves it by signing in with Lichess")
    return name


@app.get("/api/players/{username}")
def get_player(username: str, account: str = Depends(me)) -> dict:
    """What this account may say about a chess.com player: is it yours, and may it be analysed."""
    name = _player(username)
    return {"username": name, "mine": identity.owns(_db(), account, name), "excluded": identity.excluded(_db(), name)}


@app.post("/api/players/{username}/verify")
def verify_start(username: str, account: str = Depends(me)) -> dict:
    """A one-time code to put in the Location field of the player's chess.com profile."""
    name = _chesscom_player(username)
    try:
        return {**identity.start(_db(), ChessComClient(), account, name), "minutes": identity.CHALLENGE_MINUTES}
    except identity.NoSuchPlayer:
        raise HTTPException(404, "no such chess.com player")
    except httpx.HTTPError:
        raise HTTPException(502, "chess.com did not answer, try again")


@app.post("/api/players/{username}/check")
def verify_check(username: str, account: str = Depends(me)) -> dict:
    name = _chesscom_player(username)
    try:
        status = identity.check(_db(), ChessComClient(), account, name)
    except httpx.HTTPError:
        raise HTTPException(502, "chess.com did not answer, try again")
    return {"status": status, "mine": identity.owns(_db(), account, name)}


@app.delete("/api/players/{username}")
def verify_release(username: str, account: str = Depends(me)) -> dict:
    identity.release(_db(), account, _chesscom_player(username))
    return {"mine": False}


@app.post("/api/players/{username}/exclude")
def player_exclude(username: str, account: str = Depends(me)) -> dict:
    """The player (verified) asks not to be analysed: their analysis is deleted and not made again."""
    name = _player(username)
    try:
        identity.exclude(_db(), REVIEWS_DIR, account, name)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    _profile_jobs.pop(name, None)
    _game_lists.pop(name, None)
    return {"excluded": True}


@app.delete("/api/players/{username}/exclude")
def player_include(username: str, account: str = Depends(me)) -> dict:
    name = _player(username)
    try:
        identity.include(_db(), account, name)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    return {"excluded": False}


@app.post("/api/auth/email")
def sign_in_email(req: EmailIn, request: Request, account: str = Depends(me)) -> dict:
    """Send a one-time sign-in link. Without a mail server, on this computer, the link comes back here; a
    visitor (through the tunnel) is told email sign-in is not open yet, and no link is made."""
    if not mailer.configured() and not _local(request):
        raise HTTPException(503, "email_unavailable: sign in with Lichess")
    try:
        token = accounts.start_login(_db(), req.email, account)
    except ValueError:
        raise HTTPException(400, "invalid email") from None
    except accounts.TooMany:
        raise HTTPException(429, "too_many_emails: try again in a few minutes") from None
    # the address the link points to: fixed for the public site, so a request cannot choose it
    base = os.environ.get("BLINT_PUBLIC_URL") or str(request.base_url)
    link = f"{base.rstrip('/')}/auth/verify?token={token}"
    try:
        sent = mailer.send_login(req.email.strip().lower(), link)
    except mailer.MailError:
        raise HTTPException(502, "mail_failed: the email could not be sent") from None
    return {"sent": sent, **({"dev_link": link} if not sent and _local(request) else {})}


_CONFIRM_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in to BlintChess</title>
<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0D1424;color:#F3F4F6;
font:15px/1.5 Inter,"Segoe UI",Arial,sans-serif}}main{{max-width:380px;margin:16px;background:#141F34;
border:1px solid #26344F;border-radius:14px;padding:28px;text-align:center}}h1{{font-size:22px;margin:0 0 8px}}
p{{color:#C9CED7;margin:0 0 20px}}button,a.b{{font:700 15px/1 inherit;background:#FFAC42;color:#0D1424;border:0;
border-radius:10px;padding:13px 24px;cursor:pointer;text-decoration:none;display:inline-block}}</style></head>
<body><main><img src="/icons/logo.png" alt="" width="56" height="56">{body}</main></body></html>"""


@app.get("/auth/verify", response_class=HTMLResponse)
def verify_page(token: str = "") -> str:
    """The link in the email opens this page, which does not use the link: mail scanners open every link in
    an email, and would use up a one-time link before its owner taps it. The button signs in."""
    if not accounts.login_link_ok(_db(), token[:200]):
        return _CONFIRM_PAGE.format(body='<h1>This link no longer works</h1><p>Sign-in links work once, for 30 minutes.'
                                         ' Ask for a new one in Settings.</p><a class="b" href="/#/today">Open BlintChess</a>')
    return _CONFIRM_PAGE.format(body=f'''<h1>Sign in to BlintChess</h1><p>Tap to finish signing in on this device.</p>
<form method="post" action="/auth/verify"><input type="hidden" name="token" value="{html.escape(token, quote=True)}">
<button type="submit">Sign in</button></form>''')


@app.post("/auth/verify")
async def verify_sign_in(request: Request) -> Response:
    """The button on that page: use the link and sign in (only from our own page)."""
    origin = request.headers.get("origin")
    if origin and origin.split("://")[-1] != request.headers.get("host"):
        raise HTTPException(403, "sign in from BlintChess's own page")
    token = (parse_qs((await request.body()).decode("utf-8", "replace")).get("token") or [""])[0][:200]
    current = accounts.session_account(_db(), request.cookies.get(SESSION_COOKIE))
    try:
        account = accounts.finish_login(_db(), token, current)
    except ValueError:
        return RedirectResponse("/#/today?signin=expired", status_code=303)
    out = RedirectResponse("/#/today?signin=ok", status_code=303)
    if account != current:
        accounts.end_session(_db(), request.cookies.get(SESSION_COOKIE))
        _set_session(request, out, accounts.new_session(_db(), account))
    return out


# ---------- signing in with Lichess (lichess.py) ----------

def _lichess_client() -> httpx.Client:
    return httpx.Client(timeout=15, headers={"User-Agent": "BlintChess/0.1"})


@app.get("/auth/lichess")
def lichess_sign_in(request: Request) -> Response:
    """Off to Lichess, which asks the player to let BlintChess know who they are (nothing more)."""
    current = accounts.session_account(_db(), request.cookies.get(SESSION_COOKIE))
    fresh = None
    if current is None:
        current = accounts.new_account(_db())
        fresh = accounts.new_session(_db(), current)
    out = RedirectResponse(lichess.start(_db(), current, str(request.url_for("lichess_callback"))), status_code=303)
    if fresh:
        _set_session(request, out, fresh)
    return out


@app.get("/auth/lichess/callback", name="lichess_callback")
def lichess_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None) -> Response:
    if error or not code or not state:
        return RedirectResponse("/#/today?lichess=denied", status_code=303)
    current = accounts.session_account(_db(), request.cookies.get(SESSION_COOKIE))
    try:
        with _lichess_client() as http:
            account, _ = lichess.finish(_db(), http, state, code, current)
    except lichess.SignInError:
        return RedirectResponse("/#/today?lichess=expired", status_code=303)
    except httpx.HTTPError:
        return RedirectResponse("/#/today?lichess=offline", status_code=303)
    out = RedirectResponse("/#/today?lichess=ok", status_code=303)
    if account != current:
        accounts.end_session(_db(), request.cookies.get(SESSION_COOKIE))
        _set_session(request, out, accounts.new_session(_db(), account))
    return out


@app.post("/api/auth/logout")
def sign_out(request: Request, response: Response) -> dict:
    """Sign out on this device: it continues as a new anonymous account."""
    accounts.end_session(_db(), request.cookies.get(SESSION_COOKIE))
    account = accounts.new_account(_db())
    _set_session(request, response, accounts.new_session(_db(), account))
    return accounts.info(_db(), account)


@app.get("/auth/claim")
def claim_progress(token: str, request: Request) -> Response:
    """Adopt training kept before accounts (the link the server prints when it starts)."""
    out = RedirectResponse("/#/today?claimed=1", status_code=303)
    account = accounts.session_account(_db(), request.cookies.get(SESSION_COOKIE))
    if account is None:
        account = accounts.new_account(_db())
        _set_session(request, out, accounts.new_session(_db(), account))
    try:
        accounts.claim(REVIEWS_DIR, _db(), token, account)
    except ValueError:
        return RedirectResponse("/#/today?claimed=0", status_code=303)
    return out


@app.get("/api/me/export")
def export_me(account: str = Depends(me)) -> JSONResponse:
    return JSONResponse(accounts.export(_db(), account),
                        headers={"Content-Disposition": 'attachment; filename="blintchess-my-data.json"'})


@app.delete("/api/me")
def delete_me(request: Request, response: Response, account: str = Depends(me)) -> dict:
    """Forget this account and everything it trained; the device continues as a new anonymous account."""
    accounts.delete(REVIEWS_DIR, _db(), account)
    fresh = accounts.new_account(_db())
    _set_session(request, response, accounts.new_session(_db(), fresh))
    return {"deleted": True}


# ---------- coach mode: a coach follows students' training and sets each a pattern (coaching.py) ----------

class CoachName(BaseModel):
    name: str


class FocusIn(BaseModel):
    pattern: str | None = None
    note: str | None = None


class JoinIn(BaseModel):
    username: str


def _pattern_ids(book: FlashBook, records: list[dict], pattern: str) -> set[str]:
    analyses = book.analyses()
    return {f"{r['game_id']}-{l['ply']}" for r in records for l in r.get("lessons", [])
            if (analyses.get(f"{r['game_id']}-{l['ply']}") or {}).get("pattern") == pattern}


def _coach_focus(account: str, key: str, book: FlashBook, records: list[dict], L) -> dict | None:
    """What a coach asked this student to work on, named, with how it has gone since."""
    f = coaching.focus_for(_db(), account, key)
    if not f:
        return None
    names = {p["pattern"]: p["name"] for p in atlas(book, records, L)}
    return {**f, "name": names.get(f["pattern"], f["pattern"]),
            "progress": coaching.focus_progress(book.answers(), _pattern_ids(book, records, f["pattern"]), f["since"])}


def _signed_in_coach(account: str) -> str:
    if not accounts.info(_db(), account)["signed_in"]:
        raise HTTPException(403, "sign_in_first: a coach signs in (email or Lichess) so the class is kept")
    return account


def _student_view(row: dict, L, detail: bool = False) -> dict:
    """What a coach sees of one student: their training on the shared player (never their email)."""
    key = row["username"]
    out = {"id": row["id"], "username": key, "since": row["created_at"], "focus": None,
           "mine": identity.owns(_db(), row["student_id"], key), "excluded": identity.excluded(_db(), key)}
    if out["excluded"]:  # the player asked not to be analysed: nothing about their games, for anyone
        return out
    try:
        book = FlashBook(REVIEWS_DIR, key, row["student_id"])
    except ValueError:
        return out
    records = profiles.ProfileStore(REVIEWS_DIR, key).records()
    schedule = PuzzleBook(REVIEWS_DIR, key, row["student_id"]).schedule()
    ids = {r["game_id"] for r in records}
    puzzle_times = [v["last"] for k, v in schedule.items() if v.get("last") and k.split("-")[0] in ids]
    answers = book.answers()
    patterns = atlas(book, records, L)
    built = profiles.build(records, L)
    spot = (built["blind_spots"] or [None])[0]
    out.update({
        "games": len(records),
        "activity": coaching.activity(answers, puzzle_times, ids),
        "spot": {"name": spot["name"], "games": spot["games"]} if spot else None,
        "top": [{"pattern": p["pattern"], "name": p["name"], "count": p["count"]} for p in patterns[:3]],
    })
    if row.get("focus"):
        names = {p["pattern"]: p["name"] for p in patterns}
        out["focus"] = {"pattern": row["focus"], "name": names.get(row["focus"], row["focus"]), "note": row["note"],
                        "since": row["focus_at"],
                        "progress": coaching.focus_progress(answers, _pattern_ids(book, records, row["focus"]), row["focus_at"])}
    if detail:
        out["patterns"] = patterns
        out["window"] = built["games"]
        out["blind_spots"] = [{"name": s["name"], "games": s["games"], "category": s["category"]} for s in built["blind_spots"]]
        out["transfer"] = recurrence.transfer(book.scans(), records, answers, book.analyses())["summary"]
    return out


@app.get("/api/coach")
def coach_home(request: Request, lang: str = "he", account: str = Depends(me)) -> dict:
    """The coach's page: their name, the invite link, and every student at a glance."""
    L = i18n.get(lang)
    db = _db()
    return {"signed_in": accounts.info(db, account)["signed_in"], "email_ok": mailer.configured() or _local(request),
            "name": coaching.name(db, account),
            "invite": coaching.current_invite(db, account),
            "students": [_student_view(r, L) for r in coaching.students(db, account)]}


@app.post("/api/coach/name")
def coach_set_name(req: CoachName, account: str = Depends(me)) -> dict:
    try:
        return {"name": coaching.set_name(_db(), _signed_in_coach(account), req.name)}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@app.post("/api/coach/invite")
def coach_invite(account: str = Depends(me)) -> dict:
    """A new invite link (the old one stops working). The coach names themself first: students see it."""
    if not coaching.name(_db(), _signed_in_coach(account)):
        raise HTTPException(400, "name_first: students see the coach's name before they join")
    return coaching.invite(_db(), account)


@app.delete("/api/coach/invite")
def coach_revoke(account: str = Depends(me)) -> dict:
    coaching.revoke_invite(_db(), account)
    return {"invite": None}


def _my_student(account: str, link: str) -> dict:
    row = coaching.student(_db(), account, link)
    if row is None:
        raise HTTPException(404, "no such student")
    return row


@app.get("/api/coach/students/{link}")
def coach_student(link: str, lang: str = "he", account: str = Depends(me)) -> dict:
    return _student_view(_my_student(account, link), i18n.get(lang), detail=True)


@app.post("/api/coach/students/{link}/focus")
def coach_focus(link: str, req: FocusIn, lang: str = "he", account: str = Depends(me)) -> dict:
    """Set (or clear, with no pattern) what this student should work on: one of their own patterns."""
    row = _my_student(account, link)
    if req.pattern:
        book = FlashBook(REVIEWS_DIR, row["username"], row["student_id"])
        records = profiles.ProfileStore(REVIEWS_DIR, row["username"]).records()
        if req.pattern not in {p["pattern"] for p in atlas(book, records, i18n.get(lang))}:
            raise HTTPException(400, "not one of this student's patterns")
    coaching.set_focus(_db(), account, link, req.pattern, req.note)
    return _student_view(_my_student(account, link), i18n.get(lang), detail=True)


@app.delete("/api/coach/students/{link}")
def coach_remove(link: str, account: str = Depends(me)) -> dict:
    if not coaching.remove(_db(), account, link):
        raise HTTPException(404, "no such student")
    return {"removed": True}


@app.get("/api/join/{code}")
def join_peek(code: str) -> dict:
    """Who is inviting, before the student decides."""
    found = coaching.peek(_db(), code)
    if not found:
        raise HTTPException(404, "invite_expired")
    return found


@app.post("/api/join/{code}")
def join_coach(code: str, req: JoinIn, account: str = Depends(me)) -> dict:
    """The student shares their training on this player with the coach."""
    if not _USERNAME_RE.match(req.username):
        raise HTTPException(400, "invalid username")
    if identity.excluded(_db(), req.username):
        raise HTTPException(403, "excluded")
    try:
        link = coaching.join(_db(), code, account, req.username)
    except ValueError as e:
        raise HTTPException(404 if "valid" in str(e) else 400, str(e)) from None
    _connect(account, req.username)
    return {"id": link, **(coaching.peek(_db(), code) or {})}


@app.delete("/api/me/coaches/{link}")
def leave_coach(link: str, account: str = Depends(me)) -> dict:
    """The student stops sharing with this coach."""
    if not coaching.leave(_db(), account, link):
        raise HTTPException(404, "no such coach")
    return {"left": True}


@app.get("/api/admin/usage")
def admin_usage(request: Request, days: int = 30) -> dict:
    """Spending (tokens, engine time) and recent background work. Only from this computer."""
    if not _local(request):
        raise HTTPException(403, "only from the server's own computer")
    return {**usage.summary(_db(), max(1, min(days, 365))), "jobs": joblog.recent(_db(), 30)}


@app.on_event("startup")
def _mark_interrupted() -> None:
    try:
        n = joblog.interrupt_running(_db())
        if n:
            print(f"[BlintChess] {n} background job(s) did not finish before the last stop; they start again when asked for.", flush=True)
    except Exception as e:
        print(f"[BlintChess] could not check earlier jobs: {e}", flush=True)


@app.on_event("startup")
def _offer_claims() -> None:
    """Training kept before accounts: print a one-time link that adopts it into the browser that opens it."""
    try:
        for name in accounts.legacy_players(REVIEWS_DIR, _db()):
            token = accounts.claim_link(_db(), name)
            print(f"[BlintChess] progress kept for {name} before accounts: open "
                  f"http://127.0.0.1:8000/auth/claim?token={token} in your browser to keep it.", flush=True)
    except Exception as e:  # never stop the server for this
        print(f"[BlintChess] could not look for earlier progress: {e}", flush=True)


if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")


def main() -> None:
    import uvicorn

    # behind the tunnel: trust the scheme (https) and address that cloudflared, on this computer, passes on
    uvicorn.run("coach.server:app", host="127.0.0.1", port=int(os.environ.get("BLINT_PORT", "8000")),
                proxy_headers=True, forwarded_allow_ips="127.0.0.1")


if __name__ == "__main__":
    main()
