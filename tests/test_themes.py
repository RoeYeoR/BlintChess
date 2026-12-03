"""The tactical themes of a winning line (themes.py): one classic position for each theme on chess.com's list."""

import chess
import pytest

from coach.themes import THEMES, detect

CASES = [
    # (theme the line must show, FEN with the side playing it to move, the line, the engine's score)
    ("attacking_f7f2", "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "Qxf7#", {}),
    ("mate_in_1", "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "Qxf7#", {}),
    ("support_mate", "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "Qxf7#", {}),
    ("smothered_mate", "6rk/6pp/8/6N1/8/8/8/6K1 w - - 0 1", "Nf7#", {}),
    ("back_rank_mate", "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", "Rd8#", {}),
    ("basic_mate", "7k/8/6K1/8/8/8/8/1Q6 w - - 0 1", "Qb8#", {}),
    ("mate_in_2", "5rk1/5ppp/5n2/7Q/8/3B4/1B6/6K1 w - - 0 1", "Bxf6 gxf6 Qxh7#", {}),
    ("mate_in_3_plus", "7k/8/6K1/8/8/8/8/1Q6 w - - 0 1", "Qb7", {"mate": 3}),
    ("mating_net", "5rk1/5ppp/8/8/8/8/3Q1PPP/3R2K1 w - - 0 1", "Qd8 Rxd8 Rxd8#", {}),
    ("castled_king", "5rk1/5ppp/5n2/7Q/8/3B4/1B6/6K1 w - - 0 1", "Bxf6 gxf6 Qxh7#", {}),
    ("vulnerable_king", "rnbq1bnr/ppp3pp/4k3/8/8/8/PPPP1PPP/RNBQKBNR w KQ - 0 6", "Qg4+ Kd6 Qd4+ Ke6", {}),
    ("fork", "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8", {}),
    ("hanging_piece", "4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5", {}),
    ("pin", "4k3/8/2n5/8/8/8/8/4KB2 w - - 0 1", "Bb5", {}),
    ("skewer", "8/8/8/8/3k3q/8/8/R5K1 w - - 0 1", "Ra4+ Kd5 Rxh4", {}),
    ("discovered", "4k3/8/8/8/8/4N3/2q5/4RK2 w - - 0 1", "Nxc2+", {}),
    ("double_check", "4k3/8/8/8/4N3/8/8/4RK2 w - - 0 1", "Nf6+", {}),
    ("windmill", "7k/1p3pR1/5B2/8/8/8/8/6K1 w - - 0 1", "Rxf7+ Kg8 Rg7+ Kh8 Rxb7+", {}),
    ("x_ray", "4k3/8/8/4p3/2N5/4r3/8/4RK2 w - - 0 1", "Nxe5 Rxe5 Rxe5+", {}),
    ("sacrifice", "5rk1/5ppp/8/8/8/8/3Q1PPP/3R2K1 w - - 0 1", "Qd8 Rxd8 Rxd8#", {}),
    ("queen_sacrifice", "5rk1/5ppp/8/8/8/8/3Q1PPP/3R2K1 w - - 0 1", "Qd8 Rxd8 Rxd8#", {}),
    ("exchange_sacrifice", "6k1/5ppp/4p3/3n4/8/8/5PPP/3R2K1 w - - 0 1", "Rxd5 exd5", {"cp": 0}),
    ("clearance", "3r2k1/5ppp/8/8/3N4/8/5PPP/3Q2K1 w - - 0 1", "Nf5 h6 Qxd8+", {}),
    ("decoy_deflection", "3q2k1/8/8/6N1/8/8/8/6KR w - - 0 1", "Rh8+ Kxh8 Nf7+", {"cp": 500}),
    ("overloading", "2r3k1/3q2pp/5p2/3b4/8/8/Q4PPP/2R3K1 w - - 0 1", "Rxc8+ Qxc8 Qxd5+", {}),
    ("removal_of_defender", "5rk1/5ppp/5n2/7Q/8/3B4/1B6/6K1 w - - 0 1", "Bxf6 gxf6 Qxh7#", {}),
    ("interference", "k7/8/8/r6n/8/3N3Q/8/2K5 w - - 0 1", "Ne5 Kb8 Qxh5", {}),
    ("desperado", "kr6/8/8/8/4p3/3N4/1b6/7K w - - 0 1", "Nxb2 Rxb2", {}),
    ("trapped_piece", "k7/8/8/8/8/8/bPK5/R7 w - - 0 1", "b3 Kb7 Rxa2", {}),
    ("en_passant", "4k3/8/8/3Pp3/8/8/8/4K3 w - e6 0 1", "dxe6", {}),
    ("pawn_promotion", "8/4P3/8/8/8/8/k7/4K3 w - - 0 1", "e8=Q", {}),
    ("underpromotion", "8/2q1P1k1/8/8/8/8/8/4K3 w - - 0 1", "e8=N+ Kf7 Nxc7", {}),
    ("perpetual_check", "3Q4/5ppk/6p1/8/8/8/q7/7K w - - 0 1", "Qh4+ Kg8 Qd8+ Kh7 Qh4+ Kg8 Qd8+", {"cp": 0}),
    ("stalemate", "7k/8/6K1/8/8/8/8/5Q2 w - - 0 1", "Qf7", {}),
    ("simplification", "4k3/8/4p3/3q4/3Q4/8/8/R3K3 w - - 0 1", "Qxd5 exd5", {}),
    ("defense", "3r2k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1", "h3", {"cp": -50}),
    ("endgame_tactic", "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+ Kd7 Nxa8", {}),
    ("zugzwang", "8/8/8/8/8/8/8/K1k5 w - - 0 1", "Ka2", {"extra": ["zugzwang"]}),
    ("zwischenzug", "8/8/8/8/8/8/8/K1k5 w - - 0 1", "Ka2", {"extra": ["intermezzo"]}),
]


@pytest.mark.parametrize("theme,fen,line,kw", CASES, ids=[c[0] for c in CASES])
def test_each_theme_is_found_in_its_classic_position(theme, fen, line, kw):
    assert theme in detect(chess.Board(fen), line.split(), **kw)


def test_every_theme_has_a_position():
    assert {c[0] for c in CASES} == set(THEMES)


def test_what_is_not_there_is_not_said():
    # a plain trade is no sacrifice, no desperado; a rook taking a rook that attacks it is a trade
    trade = detect(chess.Board("2r3k1/6pp/8/8/8/8/6PP/2R3K1 w - - 0 1"), "Rxc8+".split())
    assert "sacrifice" not in trade and "desperado" not in trade
    # the knight taking back the rook it lost is no sacrifice either
    assert "sacrifice" not in detect(chess.Board("4k3/8/8/4p3/2N5/4r3/8/4RK2 w - - 0 1"), "Nxe5 Rxe5 Rxe5+".split())
    # a defended piece taken by a lesser one is not hanging
    assert "hanging_piece" not in detect(chess.Board("4k3/8/2p5/3n4/8/8/8/3QK3 w - - 0 1"), ["Qxd5"])
    # a mate in one is not a mating net, and a line that is not legal says nothing
    assert "mating_net" not in detect(chess.Board("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"), ["Rd8#"])
    assert detect(chess.Board(), ["Ke2"]) == []
