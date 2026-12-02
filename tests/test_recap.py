from coach import i18n
from coach.recap import WEEK, weekly

NOW = 100 * WEEK


def rec(days_ago, outcome, *categories):
    return {"end_time": NOW - days_ago * 86400, "outcome": outcome,
            "lessons": [{"category": c, "move_number": 12, "clock_left_s": None} for c in categories]}


def test_the_week_says_what_improved_and_what_keeps_coming_back():
    records = [rec(1, "win", "allowed:pawn"), rec(2, "loss", "allowed:pawn"), rec(3, "win"),
               rec(8, "loss", "allowed:fork"), rec(9, "loss", "allowed:fork"), rec(10, "loss", "allowed:fork")]
    schedule = {"1-1": {"last": NOW - 3600, "last_correct": True}, "1-2": {"last": NOW - 3600, "last_correct": False},
                "1-3": {"last": NOW - 9 * 86400, "last_correct": True}}
    missions = {"a": {"done": True, "at": NOW - 86400}, "b": {"done": False, "at": NOW - 2 * 86400}, "c": True}
    texts = [x["text"] for x in weekly(records, schedule, missions, i18n.EN, NOW)["lines"]]
    assert texts[:5] == [
        "3 games this week: 2 won, 0 drawn, 1 lost.",
        "Improved: Allowed a fork. Last week in 3 of 3 games, this week in 0 of 3.",
        "Still coming back: Dropped a pawn, in 2 games this week.",
        "Puzzles from your own games solved this week: 1.",
        "You kept 1 of 2 pre-game missions.",
    ]
    assert texts[5].startswith("Next week: ")


def test_a_week_without_games_is_called_quiet():
    week = weekly([rec(20, "loss", "allowed:fork")], {}, {}, i18n.HE, NOW)
    assert week["games"] == 0 and week["lines"][0]["text"] == "שבוע שקט: לא היו משחקים מנותחים."
