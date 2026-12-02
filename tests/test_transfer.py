from coach import i18n
from coach.flash import FlashBook
from coach.transfer import candidate, pick, rows

from test_flash import analysis, store

PUZZLE = {"id": "0000D", "fen": "8/8/8/8/8/8/8/K6k w - - 0 1", "killer": {"san": "Qxd8+", "from": "d6", "to": "d8"},
          "danger": ["d8"], "pattern": "threat:bishop", "rating": 1433, "orientation": "black"}


def test_puzzles_are_read_from_the_csv_and_only_clear_club_level_ones_are_kept(tmp_path):
    f = tmp_path / "p.csv"
    f.write_text("PuzzleId,FEN,Moves,Rating,RatingDeviation,Popularity,NbPlays,Themes,GameUrl,OpeningTags\n"
                 "0000D,5rk1/1p3ppp/pq3b2/8/8/1P1Q1N2/P4PPP/3R2K1 w - - 2 27,d3d6 f8d8 d6d8 f6d8,1433,75,96,37700,advantage,u,\n"
                 "0000E,5rk1/1p3ppp/pq3b2/8/8/1P1Q1N2/P4PPP/3R2K1 w - - 2 27,d3d6 f8d8,2600,75,96,37700,advantage,u,\n", encoding="utf-8")
    got = list(rows(f))
    assert [r["PuzzleId"] for r in got] == ["0000D", "0000E"]
    assert [candidate(r) for r in got] == [True, False]


def test_each_meeting_with_a_pattern_brings_a_different_puzzle():
    index = {"threat:bishop": [{**PUZZLE, "id": "a"}, {**PUZZLE, "id": "b"}]}
    assert [pick("threat:bishop", n, index)["id"] for n in range(3)] == ["a", "b", "a"]
    assert pick("fork:queen", 0, index) is None


def test_a_drill_carries_a_puzzle_of_its_pattern_and_the_answer_keeps_it(tmp_path):
    records = store(tmp_path, 1)
    book = FlashBook(tmp_path, "roey")
    book.save_analysis("100000-15", analysis())
    index = {"threat:bishop": [{**PUZZLE, "id": "a"}, {**PUZZLE, "id": "b"}]}
    assert book.drills(records, i18n.EN, transfers=index)[0]["transfer"]["id"] == "a"
    book.record("100000-15", True, 900, stages={"transfer": False})
    assert book.drills(records, i18n.EN, transfers=index)[0]["transfer"]["id"] == "b"
    assert book.answers()[0]["transfer"] is False
    assert book.drills(records, i18n.EN, transfers={})[0]["transfer"] is None
