"""Bugs found on real games. Each test is a position where the coach got it wrong once."""

from coach.facts import position_facts
from coach.verify import check_prose_order

# RoeYeoR vs johansalamanca, before 19.Bh6. The g7 pawn is pinned by the rook
# on g1, so 19...gxh6 is illegal until Black blocks the file with ...Bg6.
# The coach wrote "after 19.Bh6 gxh6 the attack is gone".
BH6_FEN = "r2q1rk1/1p3ppp/8/p1p1P3/3P4/2NbBP2/PP3Q1P/2K3R1 w - - 0 19"
BH6_LINES = [
    ["d5", "Bg6", "h4", "a4", "a3", "Qd7", "f4", "Qf5"],  # engine's best line
    ["Bh6", "Bg6", "d5", "gxh6", "f4", "Kh8", "f5", "Bh5", "d6"],  # played, then the reply
    ["Bg6", "d5", "gxh6", "f4", "Kh8", "f5", "Bh5", "d6"],
]


def test_skipping_moves_to_reach_a_capture_is_rejected():
    errors = check_prose_order(["היריב פתח לך דלת, ו-19.Bh6 היה פיתוי טבעי, אבל אחרי gxh6 המתקפה נגמרת."], BH6_LINES)
    assert len(errors) == 1
    assert "gxh6" in errors[0] and "out of order" in errors[0] and "Bh6 Bg6 d5" in errors[0]


def test_narrating_the_whole_line_is_accepted():
    text = "אחרי 19.Bh6 השחור חוסם עם Bg6, ורק אחרי 20.d5 הוא לוקח gxh6."
    assert check_prose_order([text], BH6_LINES) == []


def test_starting_from_the_reply_line_is_accepted():
    assert check_prose_order(["אחרי Bg6 ו-d5, רק אז gxh6."], BH6_LINES) == []


def test_facts_state_the_pin_and_that_the_capture_is_impossible():
    facts = position_facts(BH6_FEN, {"move played": "Bh6"})
    assert "The black pawn on g7 is pinned to its king by the white rook on g1; it cannot move off that line." in facts
    assert any("g7 attacks h6 but cannot capture there right now, because it is pinned" in f for f in facts)
    # The pinned pawn is not a real attacker, so the bishop is not called hanging.
    assert not any("h6 is attacked and undefended" in f for f in facts)
