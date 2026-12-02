"""Named ideas, checked on positions from real games (engine answers scripted)."""

import chess
import chess.engine

from coach.motifs import _Probe, describe_move, moment_kind
from conftest import FakeEngine

Cp = chess.engine.Cp

# Before 25...Qxg6 in jusbert8931 vs RoeYeoR: 25...Qxd2+ was the only move that held.
QXD2_FEN = "6k1/p1p4p/3q2P1/4rp2/2P5/5Q2/Pr1PB1P1/R3K2R b KQ - 0 25"
# After 15...Rac8 in budda110 vs RoeYeoR: 16.Nxe7+ forks queen, rook and king.
FORK_FEN = "2r2rk1/1p2ppbp/2qp1np1/p2N1P2/4P3/1P2B3/1PPQ2PP/R4RK1 w - - 1 16"
# After 19.Bh6 in RoeYeoR vs johansalamanca: 19...Bg6 blocks the g-file and frees the g7 pawn.
BG6_FEN = "r2q1rk1/1p3ppp/7B/p1p1P3/3P4/2Nb1P2/PP3Q1P/2K3R1 b - - 1 19"


def probe(script=None):
    return _Probe(FakeEngine(script or {}), depth=10)


def test_capture_with_check_that_trades_queens_into_rooks_on_the_second_rank():
    idea = describe_move(chess.Board(QXD2_FEN), "Qxd2+", probe(), pv=["Qxd2+", "Kf1", "Qxe2+", "Qxe2", "Rexe2", "gxh7+"])
    assert {"check", "capture", "queen_trade", "rooks_on_second"} <= set(idea.motifs)
    assert "לוקח את הרגלי על d2" in idea.text
    assert "החלפת מלכות" in idea.text and "לשורה השנייה" in idea.text


def test_knight_fork_names_all_three_targets():
    idea = describe_move(chess.Board(FORK_FEN), "Nxe7+", probe())
    assert "fork" in idea.motifs and "check" in idea.motifs
    assert "המלכה על c6" in idea.text and "הצריח על c8" in idea.text and "המלך על g8" in idea.text


def test_blocking_a_pin_is_named_as_releasing_it():
    idea = describe_move(chess.Board(BG6_FEN), "Bg6", probe())
    assert "unpin" in idea.motifs
    assert "משחרר את הריתוק של הרגלי על g7" in idea.text


def test_threat_comes_from_giving_the_mover_a_second_move():
    board = chess.Board(BG6_FEN)
    after = board.copy(); after.push_san("Bg6")
    passed = chess.Board(after.fen().replace(" w ", " b ", 1))  # Black to move again
    script = {passed.epd(): (Cp(-400), ["g7h6"])}  # Black would win the bishop
    idea = describe_move(board, "Bg6", probe(script))
    assert idea.threat == "gxh6"


def test_missed_vs_allowed():
    # After 25...Qxg6 Black is lost even if White passes; after 15...Rac8 Black would be fine.
    lost = chess.Board(QXD2_FEN); lost.push_san("Qxg6")
    lost_pass = chess.Board(lost.fen().replace(" w ", " b ", 1))
    assert moment_kind(QXD2_FEN, "Qxg6", probe({lost_pass.epd(): (Cp(665), [])})) == "missed"
    rac8 = "r4rk1/1p2ppbp/2qp1np1/p2N1P2/4P3/1P2B3/1PPQ2PP/R4RK1 b - - 0 15"
    assert moment_kind(rac8, "Rac8", probe()) == "allowed"


def test_english_sentence_reads_as_one_list():
    import chess
    from coach import i18n
    from coach.motifs import MoveIdea, _sentence

    idea = MoveIdea(san="cxd5", parts=["takes the knight on d5", "attacks the bishop on c4"], threat="dxc4", prevents="Nxc7+")
    assert _sentence(i18n.EN, idea) == "cxd5: takes the knight on d5, attacks the bishop on c4, threatens dxc4 and stops the opponent's Nxc7+."
    idea_he = MoveIdea(san="cxd5", parts=["לוקח את הפרש על d5"], threat="dxc4")
    assert _sentence(i18n.HE, idea_he) == "cxd5: לוקח את הפרש על d5, ומאיים dxc4."


def test_castling_is_described_without_crashing():
    # The rook lands on a square that was empty: it must not count as a piece that uncovered an attack.
    import chess
    from coach import motifs
    from conftest import FakeEngine

    board = chess.Board("r3k2r/pppq1ppp/2n1bn2/3pp3/3PP3/2N1BN2/PPPQ1PPP/R3K2R w KQkq - 0 1")
    idea = motifs.describe_move(board, "O-O-O", motifs._Probe(FakeEngine({}), 8))
    assert "discovered_attack" not in idea.motifs
