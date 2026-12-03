"""Chances found and missed in each game, and what many games say about the player (skills.py)."""

from conftest import LEGAL_PGN

from coach import i18n, server, skills
from coach.review import lessons_pgn


def test_a_chance_the_player_handed_over_is_counted_with_its_themes(legal_engine):
    out = lessons_pgn(LEGAL_PGN, "roey", legal_engine)
    [c] = [c for c in out["tactics"] if c["who"] == "opp"]
    # 5...Bxd1?? let White mate in two with Bxf7+ and Nd5#, and White found it
    assert c["kind"] == "attack" and c["found"] and c["allowed"]
    assert {"mate_in_2", "attacking_f7f2"} <= set(c["themes"])
    assert out["facts"]["low"] < 0.1 and out["facts"]["first"][:2] == ["e4", "e5"]


def chance(themes, found, who="me", kind="attack", **kw):
    return {"ply": 20, "who": who, "kind": kind, "found": found, "themes": themes, "phase": "middlegame", "clock": None, **kw}


def rec(tactics, outcome="win", peak=0.6, low=0.4, opening="Italian-Game"):
    return {"color": "white", "outcome": outcome, "time_control": "180", "tactics": tactics,
            "facts": {"loss": {"opening": [0.1, 10], "middlegame": [0.5, 10], "endgame": [0.0, 0]}, "peak": peak, "low": low,
                      "opening": opening, "first": ["e4", "e5"]}}


def test_strengths_and_weaknesses_need_several_chances_and_a_clear_difference():
    games = [rec([chance(["fork"], True), chance(["pin"], False), chance(["back_rank_mate"], True, who="opp", allowed=True)])
             for _ in range(4)]
    games.append(rec([chance(["skewer"], True)]))  # one chance says nothing yet
    s = skills.infer(games)
    assert [x["theme"] for x in s["strengths"]] == ["fork"]
    names = [x["theme"] for x in s["weaknesses"]]
    assert names[:2] == ["back_rank_mate", "pin"]  # handed over (and punished) four times, then missed four times
    assert "skewer" not in names + [x["theme"] for x in s["strengths"]]
    fork = next(x for x in s["themes"] if x["theme"] == "fork")
    assert (fork["chances"], fork["found"], fork["games"]) == (4, 4, 4) and fork["rate"] < 1  # a prior keeps it honest
    assert skills.priorities(s)[:2] == ["back_rank_mate", "pin"]


def test_converting_saving_phases_and_openings():
    games = [rec([], outcome="draw", peak=0.95), rec([], outcome="win", peak=0.92), rec([], outcome="loss", low=0.05),
             rec([], outcome="draw", low=0.02)]
    s = skills.infer(games)
    assert s["conversion"] == {"games": 2, "won": 1} and s["saves"] == {"games": 2, "saved": 1}
    assert s["phase_loss"]["middlegame"]["per_move"] > s["phase_loss"]["opening"]["per_move"]
    assert s["openings"][0]["name"] == "Italian-Game" and s["openings"][0]["games"] == 4
    assert skills.infer([{"outcome": "win"}]) is None  # games read before the chances were: nothing to say


def test_the_profile_names_every_theme_in_the_players_language(tmp_path, monkeypatch):
    from coach import profile

    store = profile.ProfileStore(tmp_path, "roey")
    for i in range(3):
        store.save(f"50000{i}", {**rec([chance(["fork"], False)]), "result": "1-0", "end_time": i, "lessons": [], "clock": None})
    view = server.skills_view(store.records(), i18n.HE)
    assert len(view["themes"]) == 39 and next(x for x in view["themes"] if x["theme"] == "fork")["name"] == "מזלג"
    assert view["weaknesses"][0]["name"] == "מזלג" and view["practice"][0] == {"theme": "fork", "name": "מזלג"}
