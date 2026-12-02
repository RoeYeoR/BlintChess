"""Behind the Cloudflare tunnel every request reaches the server from this computer: a visitor must still
be a visitor (no sign-in link handed out, no admin page) and count as themself for the rate limits."""

from fastapi.testclient import TestClient

from coach import server

VISITOR = {"CF-Connecting-IP": "203.0.113.7"}


def test_a_visitor_through_the_tunnel_is_not_this_computer():
    c = TestClient(server.app)
    assert "dev_link" in c.post("/api/auth/email", json={"email": "a@b.co"}).json()  # this computer: the link
    assert "dev_link" not in c.post("/api/auth/email", json={"email": "a@b.co"}, headers=VISITOR).json()
    assert c.get("/api/admin/usage").status_code == 200
    assert c.get("/api/admin/usage", headers=VISITOR).status_code == 403


def test_each_visitor_has_their_own_rate_limit():
    c = TestClient(server.app)
    hit = lambda ip: c.post("/api/auth/email", json={"email": "a@b.co"}, headers={"CF-Connecting-IP": ip}).status_code  # noqa: E731
    codes = [hit("203.0.113.7") for _ in range(40)]
    assert 429 in codes  # one visitor is slowed down
    assert hit("198.51.100.9") != 429  # another is not
