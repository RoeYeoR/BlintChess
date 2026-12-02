from coach.report import _prose, render
from coach.review import review_pgn
from conftest import LEGAL_PGN


def test_moves_in_prose_are_isolated_as_one_run():
    out = _prose("אחרי 6.Bxf7+ Ke7 7.Nd5# נגמר, והרגלי ב-e5 חלש")
    assert '<span class="san">6.Bxf7+ Ke7 7.Nd5#</span>' in out
    assert '<span class="san">e5</span>' in out


def test_prose_is_escaped():
    assert "<script>" not in _prose("<script>alert(1)</script>")


def test_render_without_explanations(legal_engine):
    page = render(review_pgn(LEGAL_PGN, "roey", legal_engine).to_dict())
    assert "5...Bxd1" in page
    assert "<svg" in page  # board and chart
    assert 'dir="rtl"' in page


def test_without_an_llm_a_moment_still_has_the_coachs_words():
    from coach import i18n
    from coach.report import _coach_words

    review = {
        "lessons": [{"category": "allowed:fork", "ply": 9}, {"category": "missed:quiet", "ply": 21}],
        "replay": {"decisive": {"ply": 21, "texts": {"headline": "The game turned here", "played": "You took.", "better": "Hold first.", "takeaway": "Quiet moves count."}}},
    }
    words = _coach_words(review, i18n.EN)
    assert words[9] == {"headline": i18n.EN.t("cat.allowed:fork"), "principle": i18n.EN.t("take.fork")}
    assert words[21] == {"headline": "The game turned here", "principle": "Quiet moves count.", "texts": ["You took.", "Hold first."]}


def test_the_same_mistake_in_other_games_links_back_into_the_app():
    from coach import i18n
    from coach.report import _also_html
    games = [{"game_id": str(100000 + i), "ply": 10 + i, "opponent": f"opp{i}", "move": f"{5 + i}."} for i in range(6)]
    out = _also_html({"games": games}, i18n.get("en"))
    assert "also cost you in 6 other games" in out and out.count("<a ") == 4 and "+2 more" in out
    assert 'href="/#/game/100000/10" target="_top"' in out and "vs opp0 · move 5" in out
    assert _also_html(None, i18n.get("en")) == ""


def test_the_review_steps_through_one_mistake_at_a_time():
    import json
    from pathlib import Path
    from coach import i18n
    from coach.report import render
    src = next(Path("reviews").glob("*.en.json"), None)
    if src is None:  # no saved review on this machine
        return
    data = json.loads(src.read_text(encoding="utf-8"))
    if len(data["moments"]) < 2:
        return
    out = render(data, i18n.get("en"))
    n = len(data["moments"])
    assert out.count('class="card moment"') == n and 'data-i="0"' in out and 'class="card stepper"' in out
    assert 'data-count="Mistake {i} of {n}"' in out and out.count('data-go="next">Next mistake') == n - 1
    assert 'href="/#/today" target="_top">Train today' in out  # the last mistake ends in training


def test_review_boards_use_the_apps_pieces_and_draw_the_moves():
    import chess
    from coach.report import board_html
    b = chess.Board()
    out = board_html(b, chess.BLACK, [(chess.E2, chess.E4, "#f00"), (chess.G8, chess.F6, "#0f0")])
    assert out.count('class="sq ') == 64 and out.count('<img src="/pieces/') == 32
    assert '/pieces/wK.png' in out and '/pieces/bN.png' in out and out.count("<line ") == 2
    assert out.index('<span class="rk">1</span>') < out.index('<span class="rk">8</span>')  # seen from Black: rank 1 on top
