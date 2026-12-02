import chess

from coach import i18n
from coach.hints import fact_hint

EN = i18n.EN


def hint(fen, san):
    return fact_hint(chess.Board(fen), san, EN)


def test_each_kind_of_move_gets_a_hint_that_is_true_on_the_board():
    # Scholar's mate: Qxf7# is mate.
    assert hint("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4", "Qxf7#") == EN.t("fh.mate")
    # Bxf7+ takes and checks.
    assert hint("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 2 3", "Bxf7+") == EN.t("fh.check_capture")
    # Nxe5 takes a pawn, no check.
    assert hint("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 2 3", "Nxe5") == "Look for a capture with the knight."
    # A quiet knight jump that hits queen and rook.
    assert hint("4k3/8/8/1q3r2/8/8/2N5/4K3 w - - 0 1", "Nd4") == "Look for a knight move that attacks two pieces at once."
    # Quiet, attacking one piece.
    assert hint("4k3/8/8/8/8/2r5/8/R3K3 w - - 0 1", "Ra3") == "Not a check and not a capture: look for a quiet rook move that attacks the rook."
    # Quiet, attacking nothing.
    assert hint("4k3/8/8/8/8/8/P7/4K3 w - - 0 1", "a3") == "Not a check and not a capture: look for a quiet move with the pawn."


def test_a_quiet_answer_is_never_hinted_as_a_capture_or_a_check():
    # The bug the player found: the hint said "a capture or a check" and the answer was a quiet move.
    board = chess.Board("r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP2BPPP/R2QKB1R w KQ - 0 8")
    for move in board.legal_moves:
        after = board.copy()
        after.push(move)
        text = fact_hint(board, move, EN).lower()
        if not after.is_check():
            assert "check" not in text or "not a check" in text
        if not board.is_capture(move):
            assert "capture with" not in text and "capture that" not in text
