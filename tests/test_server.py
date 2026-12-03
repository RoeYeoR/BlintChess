from fastapi.testclient import TestClient

from coach import server
from coach.replay import REPLAY_VERSION

SAVED = '{"replay": {"version": %d, "decisive": null}}' % REPLAY_VERSION

client = TestClient(server.app)


def test_rejects_malformed_ids():
    r = client.post("/api/reviews", json={"username": "roey", "game_id": "../../etc"})
    assert r.status_code == 400
    assert client.get("/reviews/abc").status_code == 400


def test_serves_cached_review(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    (tmp_path / "123456789.html").write_text("<p>review</p>", encoding="utf-8")
    (tmp_path / "123456789.json").write_text(SAVED, encoding="utf-8")
    assert client.head("/reviews/123456789").status_code == 200
    assert client.get("/reviews/123456789").text == "<p>review</p>"
    r = client.post("/api/reviews", json={"username": "roey", "game_id": "123456789"})
    assert r.json() == {
        "status": "ready",
        "url": "/reviews/123456789?lang=he",
        "cached": True,
        "review": {"replay": {"version": REPLAY_VERSION, "decisive": None}},
    }


def test_review_saved_before_the_replay_is_redone(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    (tmp_path / "123456789.html").write_text("<p>old</p>", encoding="utf-8")
    (tmp_path / "123456789.json").write_text("{}", encoding="utf-8")

    class NoGames:
        def find_game(self, username, game_id):
            return None

    monkeypatch.setattr(server, "ChessComClient", NoGames)
    r = client.post("/api/reviews", json={"username": "roey", "game_id": "123456789"})
    assert r.status_code == 404  # went back to chess.com instead of serving the old review


def test_unknown_game_is_not_found(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)

    class NoGames:
        def find_game(self, username, game_id):
            return None

    monkeypatch.setattr(server, "ChessComClient", NoGames)
    r = client.post("/api/reviews", json={"username": "roey", "game_id": "123456789"})
    assert r.status_code == 404
    assert client.head("/reviews/123456789").status_code == 404


def test_game_status_reports_finished_only_when_archived(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    archive = {}

    class Archive:
        def find_game(self, username, game_id):
            return archive.get(game_id)

    monkeypatch.setattr(server, "ChessComClient", Archive)
    status = lambda: client.get("/api/games/555555555/status?username=roey").json()
    assert status() == {"finished": False, "ended_at": None, "reviewed": False}
    archive["555555555"] = {"pgn": "", "end_time": 1790000000}
    assert status() == {"finished": True, "ended_at": 1790000000, "reviewed": False}


def test_analysis_runs_in_the_background_and_is_polled(tmp_path, monkeypatch):
    import threading

    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_jobs", {})

    class Archive:
        def find_game(self, username, game_id):
            return {"pgn": "", "end_time": 1}

    release = threading.Event()

    def fake_run(req, game, account=None):
        release.wait(5)  # stands in for a minute of Stockfish and Claude
        (tmp_path / f"{req.game_id}.json").write_text(SAVED, encoding="utf-8")
        (tmp_path / f"{req.game_id}.html").write_text("<p>done</p>", encoding="utf-8")
        server._jobs[req.game_id].update(status="ready", stage="done")

    monkeypatch.setattr(server, "ChessComClient", Archive)
    monkeypatch.setattr(server, "_run_review", fake_run)

    started = client.post("/api/reviews", json={"username": "roey", "game_id": "777777777"}).json()
    assert started["status"] == "running" and started["stage"] == "engine"
    assert client.get("/api/reviews/777777777").json()["status"] == "running"
    # A second click joins the running job instead of starting another.
    assert client.post("/api/reviews", json={"username": "roey", "game_id": "777777777"}).json()["status"] == "running"

    release.set()
    for _ in range(50):
        polled = client.get("/api/reviews/777777777").json()
        if polled["status"] == "ready":
            break
        import time; time.sleep(0.05)
    assert polled == {"status": "ready", "url": "/reviews/777777777?lang=he", "review": {"replay": {"version": REPLAY_VERSION, "decisive": None}}}


def test_failed_analysis_reports_the_error(monkeypatch):
    monkeypatch.setattr(server, "_jobs", {"888888888": {"status": "error", "stage": "writing", "started": 0, "error": "RateLimitError: slow down"}})
    r = client.get("/api/reviews/888888888").json()
    assert r["status"] == "error" and "RateLimitError" in r["error"]


def test_polling_an_unknown_game_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_jobs", {})
    assert client.get("/api/reviews/999999999").status_code == 404


def test_page_moves_stand_in_while_the_archive_lags(tmp_path, monkeypatch):
    import io
    import chess.pgn

    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_jobs", {})

    class Archive:
        def find_game(self, username, game_id):
            return None  # the game ended seconds ago

    ran = {}
    monkeypatch.setattr(server, "ChessComClient", Archive)
    monkeypatch.setattr(server, "_run_review", lambda req, game, account=None: ran.update(game))

    body = {"username": "roey", "game_id": "666666666", "moves": ["e4", "e5", "Qh5", "Nc6", "Bc4", "Nf6", "Qxf7"],
            "color": "black", "result": "White Won by checkmate"}
    assert client.post("/api/reviews", json=body).json()["status"] == "running"
    game = chess.pgn.read_game(io.StringIO(ran["pgn"]))
    assert game.headers["Black"] == "roey" and game.headers["Result"] == "1-0"
    assert game.end().board().is_checkmate()


def test_page_moves_must_be_legal(monkeypatch):
    class Archive:
        def find_game(self, username, game_id):
            return None

    monkeypatch.setattr(server, "ChessComClient", Archive)
    monkeypatch.setattr(server, "_jobs", {})
    body = {"username": "roey", "game_id": "666666667", "moves": ["e4", "Ke2"], "color": "white", "result": "White Won"}
    assert client.post("/api/reviews", json=body).status_code == 400


def test_pgn_from_page_reads_the_result_line():
    pgn = server.pgn_from_page("roey", ["e4", "e5"], "white", "Black Won on time")
    assert '[Result "0-1"]' in pgn and '[Termination "Black Won on time"]' in pgn
    assert '[Result "1/2-1/2"]' in server.pgn_from_page("roey", ["e4"], "white", "Draw by agreement")


def test_each_language_has_its_own_review(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    (tmp_path / "123456789.json").write_text(SAVED, encoding="utf-8")
    (tmp_path / "123456789.html").write_text("<p>he</p>", encoding="utf-8")
    assert client.get("/api/reviews/123456789?lang=he").json()["status"] == "ready"
    assert client.get("/api/reviews/123456789?lang=en").status_code == 404  # an English review is its own analysis
    (tmp_path / "123456789.en.json").write_text(SAVED, encoding="utf-8")
    (tmp_path / "123456789.en.html").write_text("<p>en</p>", encoding="utf-8")
    assert client.get("/reviews/123456789?lang=en").text == "<p>en</p>"
    assert {"code": "en", "name": "English", "rtl": False} in client.get("/api/languages").json()


def test_profile_is_built_from_recent_games_and_served(tmp_path, monkeypatch):
    import contextlib
    from coach import profile

    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_profile_jobs", {})
    monkeypatch.setattr(server, "_game_lists", {})
    profile.ProfileStore(tmp_path, "roey").save("400000", profile.record(color="black", result="1-0", end_time=1, lessons=[], tactics=[]))

    class Archive:
        def games(self, username, n):
            return [{"url": f"https://www.chess.com/game/live/{400000 + i}", "pgn": "x", "end_time": 10 - i} for i in range(3)][:n]

    def fake_lessons(pgn, username, engine, cache=None):
        return {"color": "black", "result": "1-0", "time_control": "180",
                "lessons": [{"category": "allowed:fork", "move_number": 12, "clock_left_s": None}]}

    monkeypatch.setattr(server, "ChessComClient", Archive)
    monkeypatch.setattr(server, "lessons_pgn", fake_lessons)
    monkeypatch.setattr(server, "find_stockfish", lambda: "stockfish")
    monkeypatch.setattr(server.chess.engine.SimpleEngine, "popen_uci", lambda path: contextlib.nullcontext())

    server._profile_jobs["roey"] = {"status": "running", "done": 0, "total": None, "started": 0}
    server._build_profile("roey", 3)
    assert server._profile_jobs["roey"] | {} == {"status": "ready", "done": 2, "total": 2, "started": 0, "tried": ["400001", "400002"]}  # 400000 was already there

    p = client.get("/api/profile/roey?lang=en&game_id=400001").json()
    assert p["games"] == 3 and p["blind_spots"][0]["name"] == "Allowed a fork"
    assert p["memory"]["text"] == "It happened in 2 of your last 3 games. It's your number one blind spot."
    assert client.get("/api/profile/../etc").status_code in (400, 404)
    # a game analysed before the chances were read is read again, once
    profile.ProfileStore(tmp_path, "roey").save("400000", profile.record(color="black", result="1-0", end_time=1, lessons=[]))
    server._build_profile("roey", 3)
    assert "400000" in server._profile_jobs["roey"]["tried"]


def test_pgn_from_page_understands_you_won_and_you_lost():
    assert '[Result "0-1"]' in server.pgn_from_page("roey", ["e4", "e5"], "black", "You Won on time")
    assert '[Result "1-0"]' in server.pgn_from_page("roey", ["e4", "e5"], "black", "You Lost by resignation")
    assert '[Result "1-0"]' in server.pgn_from_page("roey", ["e4", "e5"], "white", "You Won")


def test_a_running_job_shows_how_far_the_engine_is(monkeypatch):
    monkeypatch.setattr(server, "_jobs", {"555000111": {"status": "running", "stage": "engine", "started": 0,
                                                        "done": 3, "total": 40, "curve": [0.5, 0.52, 0.49, 0.55]}})
    view = client.get("/api/reviews/555000111").json()
    assert view["done"] == 3 and view["total"] == 40 and view["curve"] == [0.5, 0.52, 0.49, 0.55]


def test_game_list_starts_analysing_pending_games(tmp_path, monkeypatch):
    import httpx
    from coach import profile

    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(server, "_game_lists", {})
    monkeypatch.setattr(server, "_profile_jobs", {})
    started = []
    monkeypatch.setattr(server, "_start_build", lambda u, n: started.append((u, n)) or {"status": "running", "done": 0, "total": 2})

    def g(n):
        return {"url": f"https://www.chess.com/game/live/{n}", "end_time": n, "white": {"username": "roey", "result": "win"},
                "black": {"username": "opp", "result": "resigned"}}

    class Archive:
        def games(self, username, n):
            if username == "nobody":
                raise httpx.HTTPStatusError("404", request=httpx.Request("GET", "x"), response=httpx.Response(404))
            return [g(1000002), g(1000001)][:n]

    monkeypatch.setattr(server, "ChessComClient", Archive)
    profile.ProfileStore(tmp_path, "roey").save("1000001", profile.record(color="white", result="1-0", end_time=1000001, lessons=[]))
    d = client.get("/api/games/Roey?n=10&lang=en").json()
    assert [(r["id"], r["state"]) for r in d["games"]] == [("1000002", "pending"), ("1000001", "analysed")]
    assert started == [("Roey", 10)] and d["build"]["status"] == "running" and d["spotlight"] is None
    assert profile.ProfileStore(tmp_path, "roey").records()[0]["opponent"] == "opp"  # an older record learns its opponent
    assert client.get("/api/games/nobody").status_code == 404
    assert client.get("/api/games/bad name!").status_code == 400


def test_the_web_app_is_served_at_the_root_and_the_api_still_wins():
    page = client.get("/")
    assert page.status_code == 200 and "<title>BlintChess" in page.text and 'src="app.js"' in page.text
    assert client.get("/app.js").status_code == 200 and client.get("/icons/logo.png").status_code == 200
    assert client.get("/health").json()["ok"] is True


def test_today_interleaves_puzzles_and_drills_without_repeating_a_moment():
    puzzles = [{"id": f"1-{i}"} for i in range(3)]
    drills = [{"id": "1-0"}] + [{"id": f"2-{i}"} for i in range(8)]  # 1-0 is also a puzzle
    items = server.today_items(puzzles, drills, most=10)
    assert [(x["kind"], x["id"]) for x in items[:4]] == [("puzzle", "1-0"), ("drill", "2-0"), ("drill", "2-1"), ("puzzle", "1-1")]
    assert len(items) == 10 and len({x["id"] for x in items}) == 10
    assert server.today_items([], [], most=10) == []
