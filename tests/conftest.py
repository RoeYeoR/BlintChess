import io

import chess
import chess.engine
import chess.pgn
import pytest

# Legal's Mate. The player is Black ("roey") and falls for it with 5...Bxd1??
LEGAL_PGN = """[White "opp"]
[Black "roey"]
[Result "1-0"]
[TimeControl "180+2"]

1. e4 e5 2. Nf3 d6 3. Bc4 Bg4 4. Nc3 g6 5. Nxe5 Bxd1 6. Bxf7+ Ke7 7. Nd5# 1-0
"""


class FakeEngine:
    """Returns scripted evaluations keyed by position; a quiet +0.30 otherwise.

    A script entry is (score, pv) or (score, pv, second_score, second_pv).
    """

    def __init__(self, script: dict[str, tuple]):
        self.script = script
        self.calls = 0

    def analyse(self, board, limit, multipv=1):
        self.calls += 1
        entry = self.script.get(board.epd(), (chess.engine.Cp(30), []))
        lines = [entry[:2]] + ([entry[2:4]] if len(entry) == 4 else [])
        return [
            {
                "score": chess.engine.PovScore(score, chess.WHITE),
                "pv": [chess.Move.from_uci(u) for u in pv],
            }
            for score, pv in lines[:multipv]
        ]


def board_after(pgn: str, plies: int) -> chess.Board:
    game = chess.pgn.read_game(io.StringIO(pgn))
    board = game.board()
    for move in list(game.mainline_moves())[:plies]:
        board.push(move)
    return board


@pytest.fixture
def legal_engine():
    Cp, Mate = chess.engine.Cp, chess.engine.Mate
    return FakeEngine(
        {
            board_after(LEGAL_PGN, 7).epd(): (Cp(50), ["b8c6"]),  # 4.Nc3, Black to move
            board_after(LEGAL_PGN, 8).epd(): (Cp(150), ["f3e5"]),  # after 4...g6
            board_after(LEGAL_PGN, 9).epd(): (Cp(150), ["d6e5", "d1g4"]),  # after 5.Nxe5
            board_after(LEGAL_PGN, 10).epd(): (Mate(2), ["c4f7", "e8e7", "c3d5"], Cp(-600), ["e1d1"]),  # after 5...Bxd1
            board_after(LEGAL_PGN, 11).epd(): (Mate(1), ["e8e7", "c3d5"]),
            board_after(LEGAL_PGN, 12).epd(): (Mate(1), ["c3d5"]),
        }
    )


@pytest.fixture(autouse=True)
def _keep_tests_out_of_the_real_reviews(tmp_path, monkeypatch):
    """No test writes to reviews/ (its database, its accounts); a test that needs files sets its own folder."""
    from coach import server

    monkeypatch.setattr(server, "REVIEWS_DIR", tmp_path)
    server._buckets.clear()
    monkeypatch.setattr(server, "_resolve_soon", lambda username: None)  # no lookups on chess.com from tests
    monkeypatch.setattr(server, "DEEP_GAMES", 0)  # no background analysis of older games from tests
    for var in ("BLINT_SMTP_HOST", "BLINT_MAIL_FROM", "BLINT_PUBLIC_URL"):  # never real mail from tests (.env may set them)
        monkeypatch.delenv(var, raising=False)


def use_link(client, link):
    """Tap "Sign in" on the page a sign-in link opens (opening the link alone signs nobody in)."""
    token = link.split("token=", 1)[1]
    return client.post("/auth/verify", data={"token": token}, follow_redirects=False)
