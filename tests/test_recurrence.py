from coach import recurrence
from coach.recurrence import ENOUGH, scan_game, tally, transfer, verdict

DAY = 86400


def games(n, start_day, could, fell_every=0):
    """n games, one a day from start_day, each with one position where `could` were possible; every
    `fell_every`-th game the player fell into the first of them."""
    scans, records = {}, []
    for i in range(n):
        gid = f"{start_day}{i:03d}"
        fell = could[0] if fell_every and i % fell_every == 0 else None
        scans[gid] = {"v": 1, "plies": [{"ply": 20, "could": could, "fell": fell}]}
        records.append({"game_id": gid, "end_time": (start_day + i) * DAY})
    return scans, records


def test_a_miss_is_counted_once_per_opportunity_on_its_side_of_the_first_drill():
    scans, records = games(4, 10, ["fork:queen", "pin:rook"], fell_every=2)
    t = tally(scans, records, {"fork:queen": 12 * DAY - 1})
    assert t["fork:queen"] == {"before": [2, 1], "after": [2, 1]}
    assert t["pin:rook"] == {"before": [4, 0], "after": [0, 0]}  # never drilled: all "before"


def test_no_conclusion_until_both_sides_have_enough_opportunities():
    assert verdict({"before": [ENOUGH - 1, 3], "after": [10, 0]}) == "early"
    assert verdict({"before": [10, 5], "after": [10, 1]}) == "better"
    assert verdict({"before": [10, 2], "after": [10, 2]}) == "same"
    assert verdict({"before": [10, 1], "after": [10, 5]}) == "worse"


def test_trained_patterns_are_compared_with_the_untrained_ones():
    s1, r1 = games(10, 10, ["fork:queen", "pin:rook"], fell_every=2)  # before: falls into forks half the time
    s2, r2 = games(10, 30, ["fork:queen", "pin:rook"])  # after: never
    answers = [{"id": "x-1", "at": 20 * DAY, "correct": True, "ms": 900}]
    analyses = {"x-1": {"pattern": "fork:queen"}}
    t = transfer({**s1, **s2}, r1 + r2, answers, analyses)
    fork = t["patterns"]["fork:queen"]
    assert fork["trained"] and fork["rate_before"] == 0.5 and fork["rate_after"] == 0.0 and fork["verdict"] == "better"
    assert not t["patterns"]["pin:rook"]["trained"] and t["patterns"]["pin:rook"]["verdict"] is None
    assert t["summary"]["trained"]["verdict"] == "better"
    assert t["summary"]["control"]["before"] == [10, 0] and t["summary"]["control"]["after"] == [10, 0]
    assert transfer(s1, r1, [], {})["summary"] is None  # nothing drilled yet: nothing to compare


def test_a_known_mistake_keeps_its_atlas_pattern(monkeypatch):
    monkeypatch.setattr(recurrence, "traps", lambda board, engine, played=None, **kw: {"d2d4": "capture:pawn"} if board.fullmove_number == 1 else {})
    plies = scan_game(["e4", "e5"], "white", engine=None, skip=0, known={1: "threat:rook"})
    assert plies == [{"ply": 1, "could": ["capture:pawn", "threat:rook"], "fell": "threat:rook"}]
