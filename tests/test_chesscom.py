import httpx

from coach.chesscom import BASE_URL, ChessComClient

ARCHIVES = [f"{BASE_URL}/player/roey/games/2026/08", f"{BASE_URL}/player/roey/games/2026/09"]
GAMES = {
    "/pub/player/roey/games/2026/08": [
        {"url": "https://www.chess.com/game/live/100", "end_time": 1, "rules": "chess", "time_class": "rapid", "pgn": "a"},
    ],
    "/pub/player/roey/games/2026/09": [
        {"url": "https://www.chess.com/game/live/200", "end_time": 5, "rules": "chess", "time_class": "blitz", "pgn": "b"},
        {"url": "https://www.chess.com/game/live/300", "end_time": 9, "rules": "chess960", "time_class": "blitz", "pgn": "c"},
        {"url": "https://www.chess.com/game/live/150", "end_time": 3, "rules": "chess", "time_class": "bullet", "pgn": "d"},
    ],
}


def make_client():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/pub/player/roey/games/archives":
            return httpx.Response(200, json={"archives": ARCHIVES})
        return httpx.Response(200, json={"games": GAMES[path]})

    return ChessComClient(httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler)))


def test_latest_game_skips_variants():
    assert make_client().latest_game("Roey")["url"].endswith("/200")


def test_latest_game_by_time_class():
    client = make_client()
    assert client.latest_game("roey", "bullet")["url"].endswith("/150")
    assert client.latest_game("roey", "rapid")["url"].endswith("/100")
    assert client.latest_game("roey", "daily") is None


def test_find_game_by_id():
    client = make_client()
    assert client.find_game("roey", "100")["pgn"] == "a"
    assert client.find_game("roey", "10") is None


def test_games_walks_back_through_archives_until_it_has_enough():
    client = make_client()
    assert [g["url"][-3:] for g in client.games("roey", 2)] == ["200", "150"]  # the newest month is enough
    assert [g["url"][-3:] for g in client.games("roey", 5)] == ["200", "150", "100"]  # all there is


def test_games_keeps_the_newer_months_when_an_older_one_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/pub/player/roey/games/archives":
            return httpx.Response(200, json={"archives": ARCHIVES})
        if path.endswith("/2026/08"):
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"games": GAMES[path]})

    client = ChessComClient(httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler)))
    assert [g["url"][-3:] for g in client.games("roey", 5)] == ["200", "150"]


def test_a_listed_month_that_answers_404_is_empty_not_a_missing_player():
    # chess.com lists the current month before it has games, and answers 404 for it
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/pub/player/roey/games/archives":
            return httpx.Response(200, json={"archives": [*ARCHIVES, f"{BASE_URL}/player/roey/games/2026/10"]})
        if path.endswith("/2026/10"):
            return httpx.Response(404)
        return httpx.Response(200, json={"games": GAMES[path]})

    c = ChessComClient(httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler)))
    assert [g["url"][-3:] for g in c.games("roey", 2)] == ["200", "150"]
    assert c.find_game("roey", "100")["url"].endswith("/100")
