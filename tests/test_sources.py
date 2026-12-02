"""Games from Lichess: read from its public API, in the shape of a chess.com archive game, under the
app name lichess.<username> so they never mix with a chess.com player of the same name."""

import json

import httpx
from fastapi.testclient import TestClient

from coach import profile, server, sources

PGN = '[Event "Rated blitz game"]\n[White "Magnus"]\n[Black "Opp"]\n[Result "1-0"]\n\n1. e4 { [%clk 0:03:00] } e5 { [%clk 0:03:00] } 1-0\n'


def lichess_game(gid, end, status="resign", winner="white", variant="standard"):
    return {"id": gid, "variant": variant, "speed": "blitz", "status": status, "winner": winner,
            "createdAt": end * 1000 - 60000, "lastMoveAt": end * 1000, "clock": {"initial": 180, "increment": 2},
            "players": {"white": {"user": {"name": "Magnus", "id": "magnus"}, "rating": 2900},
                        "black": {"user": {"name": "Opp", "id": "opp"}, "rating": 2500}}, "pgn": PGN}


def test_names_in_the_app():
    assert sources.split("lichess.magnus") == ("lichess", "magnus") and sources.split("roey") == ("chess.com", "roey")
    assert sources.key("lichess", "Magnus") == "lichess.magnus" and sources.key("chess.com", "Roey") == "roey"


def test_a_lichess_game_in_the_shape_of_an_archive_game():
    g = sources.to_archive_game(lichess_game("abcd1234", 1700000000))
    assert g["url"] == "https://lichess.org/abcd1234" and g["end_time"] == 1700000000
    assert g["time_class"] == "blitz" and g["time_control"] == "180+2"
    assert g["white"] == {"username": "Magnus", "rating": 2900, "result": "win"}
    assert g["black"]["result"] == "resigned"
    assert sources.to_archive_game(lichess_game("x", 1, status="draw", winner=None))["white"]["result"] == "agreed"
    assert sources.to_archive_game(lichess_game("x", 1, status="aborted")) is None
    assert sources.to_archive_game(lichess_game("x", 1, variant="chess960")) is None


def test_the_client_reads_finished_games_and_one_game():
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.path == "/api/games/user/magnus":
            lines = [lichess_game("aaaa1111", 1), lichess_game("bbbb2222", 2), lichess_game("cccc3333", 3, status="aborted")]
            return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))
        if req.url.path == "/game/export/bbbb2222":
            return httpx.Response(200, json=lichess_game("bbbb2222", 2))
        return httpx.Response(404)

    c = sources.LichessGames(httpx.Client(base_url="https://lichess.org", transport=httpx.MockTransport(handler)))
    assert [g["url"].rsplit("/", 1)[-1] for g in c.games("magnus", 10)] == ["bbbb2222", "aaaa1111"]
    assert seen[0].headers["accept"] == "application/x-ndjson" and seen[0].url.params["finished"] == "true"
    assert c.find_game("magnus", "bbbb2222")["url"].endswith("bbbb2222")
    assert c.find_game("someone", "bbbb2222") is None  # not their game
    assert c.find_game("magnus", "zzzz9999") is None


def test_a_lichess_player_in_the_app(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_game_lists", {})
    monkeypatch.setattr(server, "_profile_jobs", {})
    monkeypatch.setattr(server, "_start_build", lambda u, n: {"status": "running", "done": 0, "total": 1})
    asked = []

    class Fake:
        def games(self, username, n):
            asked.append(username)
            return [sources.to_archive_game(lichess_game("aaaa1111", 5))]

    monkeypatch.setattr(sources, "LichessGames", Fake)
    c = TestClient(server.app)
    d = c.get("/api/games/lichess.magnus?n=5&lang=en").json()
    assert asked == ["magnus"]  # the site gets its own username
    assert [(r["id"], r["opponent"], r["color"]) for r in d["games"]] == [("aaaa1111", "Opp", "white")]
    profile.ProfileStore(server.REVIEWS_DIR, "lichess.magnus").save("aaaa1111", profile.record(color="white", result="1-0", end_time=5, lessons=[]))
    assert c.get("/api/games/lichess.magnus?n=5").json()["games"][0]["state"] == "analysed"
    assert profile.ProfileStore(server.REVIEWS_DIR, "magnus").records() == []  # the chess.com magnus is someone else
    assert c.get("/api/today/lichess.magnus").status_code == 200
    assert c.post("/api/players/lichess.magnus/verify").status_code == 400  # proof is by signing in


def test_the_analysis_compares_the_pgn_with_the_lichess_username(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "_profile_jobs", {"lichess.magnus": {"status": "running", "done": 0}})
    monkeypatch.setattr(server, "_recent_games", lambda u, n: [sources.to_archive_game(lichess_game("aaaa1111", 5))])
    monkeypatch.setattr(server, "find_stockfish", lambda: "stockfish")

    class Engine:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(server.chess.engine.SimpleEngine, "popen_uci", lambda path: Engine())
    names = []
    monkeypatch.setattr(server, "lessons_pgn", lambda pgn, username, engine, cache=None: names.append(username) or {
        "color": "white", "result": "1-0", "lessons": [], "time_control": "180+2"})
    server._build_profile("lichess.magnus", 5)
    assert names == ["magnus"] and server._profile_jobs["lichess.magnus"]["status"] == "ready"
    assert profile.ProfileStore(server.REVIEWS_DIR, "lichess.magnus").records()[0]["opponent"] == "Opp"
