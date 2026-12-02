import json
import threading

from coach import db as dbs
from coach.flash import FlashBook
from coach.profile import ProfileStore
from coach.puzzles import PuzzleBook


def test_documents_round_trip_and_survive_a_new_connection(tmp_path):
    d = dbs.Database(tmp_path / "x.db")
    d.put("user:roey", "puzzles", {"a": 1})
    again = dbs.Database(tmp_path / "x.db")  # as after a restart
    assert again.get("user:roey", "puzzles") == {"a": 1}
    assert again.get("user:roey", "missing", default=[]) == []


def test_a_document_stored_before_the_database_is_read_from_its_file(tmp_path):
    legacy = tmp_path / "puzzles.json"
    legacy.write_text(json.dumps({"p1": {"box": 2}}), encoding="utf-8")
    d = dbs.Database(tmp_path / "x.db")
    assert d.get("user:roey", "puzzles", legacy) == {"p1": {"box": 2}}
    d.put("user:roey", "puzzles", {"p1": {"box": 3}})  # the next write moves it in
    assert d.get("user:roey", "puzzles", legacy) == {"p1": {"box": 3}}


def test_old_game_files_and_new_records_are_one_list(tmp_path):
    old = tmp_path / "profiles" / "roey" / "games"
    old.mkdir(parents=True)
    (old / "100001.json").write_text(json.dumps({"game_id": "100001", "end_time": 1}), encoding="utf-8")
    s = ProfileStore(tmp_path, "Roey")
    s.save("100002", {"end_time": 2})
    assert [r["game_id"] for r in s.records()] == ["100002", "100001"]
    assert s.has("100001") and s.has("100002") and not s.has("100003")


def test_two_accounts_training_on_one_player_keep_separate_histories(tmp_path):
    a = FlashBook(tmp_path, "roey", account="A")
    b = FlashBook(tmp_path, "roey", account="B")
    a.record("d1", True, 900)
    a.record("d2", False, 3000)
    b.record("d1", False, 4000)
    assert [x["id"] for x in a.answers()] == ["d1", "d2"]
    assert [x["correct"] for x in b.answers()] == [False]
    # what is derived from the player's public games is shared by both
    a.save_analysis("100001-12", {"status": "ok"})
    assert "100001-12" in b.analyses()


def test_an_account_does_not_inherit_the_old_files_of_a_player(tmp_path):
    folder = tmp_path / "profiles" / "roey"
    folder.mkdir(parents=True)
    (folder / "puzzles.json").write_text(json.dumps({"p1": {"box": 5}}), encoding="utf-8")
    assert PuzzleBook(tmp_path, "roey").schedule() == {"p1": {"box": 5}}  # no account: as before
    assert PuzzleBook(tmp_path, "roey", account="someone").schedule() == {}  # typing a name claims nothing


def test_move_owner_keeps_the_receivers_own_documents(tmp_path):
    d = dbs.Database(tmp_path / "x.db")
    d.put("acct:anon", "flash", [1])
    d.put("acct:anon", "gear", {"star": 1})
    d.put("acct:mail", "gear", {"crown": 2})
    d.move_owner("acct:anon", "acct:mail")
    assert d.get("acct:mail", "flash") == [1]
    assert d.get("acct:mail", "gear") == {"crown": 2}
    assert d.docs("acct:anon") == {}


def test_writes_from_many_threads_all_land(tmp_path):
    d = dbs.Database(tmp_path / "x.db")

    def write(i):
        d.put("acct:x", f"n{i}", i)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(d.names("acct:x", "n")) == 20


def test_names_treat_underscores_and_percent_literally(tmp_path):
    d = dbs.Database(tmp_path / "x.db")
    d.put("o", "game:1", 1)
    d.put("o", "gameX1", 2)
    d.put("o", "a_b", 3)
    d.put("o", "axb", 4)
    assert d.names("o", "game:") == ["game:1"]
    assert d.names("o", "a_") == ["a_b"]
