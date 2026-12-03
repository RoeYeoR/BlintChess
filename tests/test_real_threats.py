"""Only attacks that threaten something are said: a queen 'attacking' a rook its king defends threatens
nothing, so it is no fork and no attack (a user caught 'Qxh6 attacks the bishop on e6 and the rook on f8 at
once', both defended). Pins and skewers likewise must cost something."""

import chess

from coach import i18n
from coach.hints import attacked_by_move
from coach.motifs import _attacked_valuable, _pins_and_skewers
from coach.tags import real_target

# after 30.Qf4 gxh5 31.Qxh6 (the user's game): the queen hits e6 and f8, both defended
AFTER_QXH6 = "2r2rk1/p4p2/Pp2b2Q/2p4p/3pB3/1q5P/5PP1/R5K1 b - - 0 31"


def test_defended_pieces_worth_less_than_the_attacker_are_not_targets():
    b = chess.Board(AFTER_QXH6)
    h6, e6, f8 = chess.H6, chess.E6, chess.F8
    assert not real_target(b, h6, e6) and not real_target(b, h6, f8)
    assert _attacked_valuable(b, h6) == set()  # so no "attacks ... at once"


def test_the_king_a_bigger_piece_or_an_undefended_one_is_a_target():
    b = chess.Board("4k3/8/8/3r4/8/8/8/3QK3 w - - 0 1")  # queen vs undefended rook
    assert real_target(b, chess.D1, chess.D5)
    b = chess.Board("4k3/8/2p5/3r4/8/8/8/3RK3 w - - 0 1")  # rook vs rook defended by a pawn: an even trade
    assert not real_target(b, chess.D1, chess.D5)
    b = chess.Board("4k3/8/2p5/3q4/8/8/8/3RK3 w - - 0 1")  # rook vs defended queen: still a threat
    assert real_target(b, chess.D1, chess.D5)
    b = chess.Board("3k4/8/8/8/8/8/8/3RK3 w - - 0 1")
    assert real_target(b, chess.D1, chess.D8)


def test_a_knight_fork_of_two_defended_rooks_is_still_a_fork():
    b = chess.Board("r3k3/2N5/8/8/8/8/8/4K3 b - - 0 1")  # knight on c7: king and rook
    assert _attacked_valuable(b, chess.C7) == {chess.A8, chess.E8}


def test_a_pin_to_a_defended_piece_worth_less_than_the_slider_pins_nothing():
    L = i18n.get("en")
    # 30.Qf4 in the user's game: "pins the pawn on f7 to the rook" was said; the rook is defended, and the
    # pawn can push along the file anyway
    b = chess.Board("2r2rk1/p4p2/Pp2b1pp/2p4R/3pBQ2/1q5P/5PP1/R5K1 b - - 1 30")
    assert _pins_and_skewers(L, b, chess.F4) == ([], [])
    # a bishop pinning a knight to an undefended rook is a real pin
    b = chess.Board("7k/6r1/8/4n3/8/8/1B6/4K3 b - - 0 1")
    pins, _ = _pins_and_skewers(L, b, chess.B2)
    assert pins


def test_hints_do_not_count_defended_pieces_as_attacked():
    b = chess.Board("2r2rk1/p4p2/Pp2b1Q1/2p4p/3pB3/1q5P/5PP1/R5K1 w - - 0 31")
    # only the undefended h5 pawn is threatened, not the defended bishop on e6 or rook on f8
    assert attacked_by_move(b, chess.Move.from_uci("g6h6")) == [chess.H5]


def test_hebrew_sentence_does_not_open_with_and():
    L = i18n.get("he")
    assert L.bits([L.t("bit.threatens", san="Qxh6")]).startswith("מאיים")
