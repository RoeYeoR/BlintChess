"""Behind the Cloudflare tunnel every request reaches the server from this computer: a visitor must still
be a visitor (no sign-in link handed out, no admin page) and count as themself for the rate limits."""

from fastapi.testclient import TestClient

from coach import server

VISITOR = {"CF-Connecting-IP": "203.0.113.7"}


def test_a_visitor_through_the_tunnel_is_not_this_computer():
    c = TestClient(server.app)
    assert "dev_link" in c.post("/api/auth/email", json={"email": "a@b.co"}).json()  # this computer: the link
    assert c.post("/api/auth/email", json={"email": "a@b.co"}, headers=VISITOR).status_code == 503
    assert c.get("/api/admin/usage").status_code == 200
    assert c.get("/api/admin/usage", headers=VISITOR).status_code == 403


def test_each_visitor_has_their_own_rate_limit():
    c = TestClient(server.app)
    hit = lambda ip: c.post("/api/auth/email", json={"email": "a@b.co"}, headers={"CF-Connecting-IP": ip}).status_code  # noqa: E731
    codes = [hit("203.0.113.7") for _ in range(40)]
    assert 429 in codes  # one visitor is slowed down
    assert hit("198.51.100.9") != 429  # another is not


def test_a_visitor_by_http_goes_to_https():
    c = TestClient(server.app, base_url="http://blintchess.com")
    r = c.get("/privacy.html", headers={**VISITOR, "CF-Visitor": '{"scheme":"http"}'}, follow_redirects=False)
    assert r.status_code == 308 and r.headers["location"] == "https://blintchess.com/privacy.html"
    assert c.get("/health", headers={**VISITOR, "CF-Visitor": '{"scheme":"https"}'}).status_code == 200
    assert c.get("/health").status_code == 200  # this computer, by http, as always


def test_without_a_mail_server_a_visitor_is_not_offered_email_and_no_link_is_made(capsys):
    c = TestClient(server.app)
    assert c.get("/api/me", headers=VISITOR).json()["email_ok"] is False
    assert c.get("/api/me").json()["email_ok"] is True  # this computer: the link comes back on screen
    r = c.post("/api/auth/email", json={"email": "a@b.co"}, headers=VISITOR)
    assert r.status_code == 503 and "sign-in link" not in capsys.readouterr().out


def test_the_apps_files_are_revalidated_so_updates_arrive_at_once():
    from fastapi.testclient import TestClient
    from coach import server
    c = TestClient(server.app)
    for path in ("/", "/app.js", "/app.css", "/pieces/wK.png", "/icons/crepe-frame.webp"):
        assert c.get(path).headers.get("cache-control") == "no-cache", path  # pictures too: a redrawn one shows at once
    assert "no-cache" not in c.get("/fonts/assistant-latin.woff2").headers.get("cache-control", "")  # the fonts never change


def test_a_game_review_has_no_link_out_to_chess_com_or_lichess():
    """The player stays in BlintChess: the review page never sends them to the game on another site."""
    import inspect
    from coach import i18n, report
    assert "game_url" not in inspect.getsource(report)
    assert "r.game_link" not in i18n.EN.strings and "r.game_link" not in i18n.HE.strings
