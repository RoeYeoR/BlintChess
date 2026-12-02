from coach import i18n, profile
from coach.gear import Wardrobe
from coach.puzzles import PuzzleBook


def rec(store, game_id, end_time, *categories):
    lessons = [{"category": c, "move_number": 12, "clock_left_s": None} for c in categories]
    store.save(game_id, profile.record(color="white", result="0-1", end_time=end_time, lessons=lessons))


def gear(w, lang=i18n.EN):
    return {g["id"]: g for g in w.gear(lang, now=1)}


def test_nothing_is_earned_by_just_playing(tmp_path):
    store = profile.ProfileStore(tmp_path, "roey")
    for i in range(12):
        rec(store, str(800000 + i), 100 - i, "allowed:fork")
    g = gear(Wardrobe(tmp_path, "roey"))
    assert not any(x["earned"] for x in g.values())
    assert g["glasses"]["progress"] == "0/5" and g["crown"]["progress"] == "0/5"


def test_each_accessory_follows_a_real_habit(tmp_path):
    store = profile.ProfileStore(tmp_path, "roey")
    # The 5 latest games are free of forks, which were the top blind spot before.
    for i in range(12):
        rec(store, str(800000 + i), 100 - i, *(["allowed:hanging"] if i < 5 else ["allowed:fork"]))
    w = Wardrobe(tmp_path, "roey")
    book = PuzzleBook(tmp_path, "roey")
    for p in range(5):
        for _ in range(5):
            book.answer(f"80000{p}-1", True, i18n.EN, now=0)
    for game in ("800000", "800001", "800002"):
        w.record_mission(game, True)
    g = gear(w, i18n.HE)
    assert g["glasses"]["earned"] and g["star"]["earned"] and g["crown"]["earned"]
    assert g["headband"]["earned"]  # forks fade: only in the older half
    assert g["glasses"]["name"] == "עין הספיר"  # the sapphire the rook wears


def test_an_accessory_once_earned_stays(tmp_path):
    w = Wardrobe(tmp_path, "roey")
    for game in ("800000", "800001", "800002"):
        w.record_mission(game, True)
    assert gear(w)["star"]["earned"]
    for game in ("800003", "800004", "800005", "800006"):
        w.record_mission(game, False)
    w._save("missions.json", {})  # even if the record is gone
    assert gear(w)["star"]["earned"]
