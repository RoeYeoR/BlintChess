import chess

from coach.models import Eval, Ply
from coach.tags import game_phase, is_fork, tag_ply, wins_hanging_piece


def test_knight_fork_on_king_and_rook():
    board = chess.Board("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1")
    assert is_fork(board, chess.Move.from_uci("b5c7"))
    assert not is_fork(board, chess.Move.from_uci("b5d6"))


def test_defended_pieces_of_equal_value_are_not_fork_targets():
    # Nd4 hits the knights on b5 and f5, but a6 and e6 defend them.
    board = chess.Board("4k3/8/p3p3/1n3n2/8/8/2N5/4K3 w - - 0 1")
    assert not is_fork(board, chess.Move.from_uci("c2d4"))
    board.remove_piece_at(chess.A6)
    board.remove_piece_at(chess.E6)
    assert is_fork(board, chess.Move.from_uci("c2d4"))


def test_hanging_piece():
    board = chess.Board("4k3/8/8/3n4/8/8/8/3RK3 w - - 0 1")
    assert wins_hanging_piece(board, chess.Move.from_uci("d1d5"))
    board.set_piece_at(chess.E6, chess.Piece(chess.PAWN, chess.BLACK))  # now defended
    assert not wins_hanging_piece(board, chess.Move.from_uci("d1d5"))


def test_phases():
    assert game_phase(chess.Board()) == "opening"
    assert game_phase(chess.Board("4k3/pp6/8/8/8/8/PP3R2/4K3 w - - 0 40")) == "endgame"


def test_time_trouble():
    ply = Ply(
        index=41,
        color=chess.WHITE,
        san="e4",
        uci="e2e4",
        fen_before=chess.STARTING_FEN,
        clock_s=8.0,
        before=Eval(cp=0),
        after=Eval(cp=-300),
    )
    assert "time_trouble" in tag_ply(ply, base_time_s=180)
    ply.clock_s = 60.0
    assert "time_trouble" not in tag_ply(ply, base_time_s=180)
