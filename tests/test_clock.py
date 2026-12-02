import chess

from coach import clock, i18n
from coach.models import Eval, Ply


def plies(clocks_white, clocks_black=None):
    """Alternating plies with the given clocks (seconds left after each move)."""
    out, i = [], 0
    for n, cw in enumerate(clocks_white):
        i += 1
        out.append(Ply(i, chess.WHITE, "e4", "e2e4", "", cw, Eval(), Eval()))
        if clocks_black and n < len(clocks_black):
            i += 1
            out.append(Ply(i, chess.BLACK, "e5", "e7e5", "", clocks_black[n], Eval(), Eval()))
    return out


def test_think_time_is_the_clock_drop_plus_the_increment():
    p = plies([179, 176, 170, 169], [180, 179, 178, 177])
    assert clock.think_times(p, chess.WHITE, "180+2") == {1: 3.0, 3: 5.0, 5: 8.0, 7: 3.0}
    assert clock.parse_time_control("600") == (600, 0) and clock.parse_time_control("1/86400") == (None, 0)


def test_a_game_clock_and_the_speed_of_a_move():
    p = plies([178, 175, 172, 160, 158, 155])
    g = clock.game_clock(p, chess.WHITE, "180", "opp won on time", lost=True)
    assert g["median"] == 3.0 and g["timeout"] and g["base"] == 180
    assert clock.speed(12.0, g, 150) == "slow" and clock.speed(1.0, g, 150) == "fast"
    assert clock.speed(3.0, g, 10) == "low" and clock.speed(3.0, g, 150) == "normal"
    assert clock.game_clock(plies([None] * 6), chess.WHITE, "180", "", False) is None


def test_the_decisive_move_against_the_usual_time():
    g = {"base": 180, "median": 3.0}
    assert clock.move_line(12.0, g, i18n.EN).startswith("You thought 12 seconds on this move, 4x your usual in this game (3).")
    assert clock.move_line(1.0, g, i18n.HE) == "המסע הזה שוחק מהר: 1 שניות, כשבמשחק הזה לקחת בדרך כלל 3."
    assert clock.move_line(None, g, i18n.EN) == ""


def test_insights_tell_rushing_from_overthinking():
    def rec(speed, think):
        return {"clock": {"base": 180, "median": 3.0, "opening_share": 0.4, "timeout": False},
                "lessons": [{"category": "allowed:fork", "think_s": think, "speed": speed}]}
    records = [rec("slow", 9.0) for _ in range(4)] + [rec("normal", 3.0)]
    c = clock.insights(records, i18n.EN)
    assert c["mistake_s"] == 9.0 and c["usual_s"] == 3.0 and c["slow"] == 0.8
    assert c["lines"][0] == "On the moves that decided games you thought 9 seconds on average, against 3 on a usual move."
    assert any(line.startswith("On 80% of your mistakes you thought more than twice") for line in c["lines"])
    assert any(line.startswith("You spend 40% of your clock") for line in c["lines"])
    assert clock.insights(records[:2], i18n.EN) is None  # too little to say anything


def test_without_a_dominant_pattern_the_split_is_spelled_out():
    def rec(speed, think):
        return {"clock": {"base": 60, "median": 1.5, "opening_share": 0.15, "timeout": False},
                "lessons": [{"category": "allowed:fork", "think_s": think, "speed": speed}]}
    records = [rec("fast", 0.5), rec("slow", 4.0), rec("low", 1.0), rec("normal", 1.5), rec("normal", 1.6)]
    lines = clock.insights(records, i18n.EN)["lines"]
    assert lines[1] == ("No single pattern: 20% of your mistakes came on fast moves, 20% after long thought, "
                        "20% in time trouble, the rest at your usual pace.")
