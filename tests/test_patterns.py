import chess

from coach.patterns import kernel, reduce, signature


def test_reduce_keeps_only_what_the_predicate_needs():
    # A toy predicate: the story holds while the pieces on c4 and d6 are on the board.
    board = chess.Board("rnbq1rk1/1p2bppp/p2ppn2/2p5/2B1P3/2NPBN1P/PPP2PP1/R2Q1RK1 b - - 2 8")
    need = {chess.C4, chess.D6}
    holds = lambda b: all(b.piece_at(sq) for sq in need)  # noqa: E731
    kings = {sq for sq, p in board.piece_map().items() if p.piece_type == chess.KING}
    small = reduce(board, holds, kings, list(board.piece_map()))
    assert set(small.piece_map()) == need | kings


def test_kernel_never_removes_the_kings_or_the_moving_piece():
    board = chess.Board("rnbq1rk1/1p2bppp/p2ppn2/2p5/2B1P3/2NPBN1P/PPP2PP1/R2Q1RK1 b - - 2 8")
    killer = board.parse_san("d5")
    small = kernel(board, killer, holds=lambda b: True)  # everything removable
    assert {p.piece_type for p in small.piece_map().values()} == {chess.KING, chess.PAWN}
    assert small.piece_at(chess.D6).piece_type == chess.PAWN


def test_the_signature_of_the_players_d5_moment():
    # The kernel the engine found in the player's game: a pawn push, supported, hitting the bishop.
    board = chess.Board("r5k1/8/3pp3/8/2B5/8/8/6K1 b - - 0 8")
    s = signature(board, board.parse_san("d5"))
    assert (s.mover, s.kind, s.targets, s.supported) == (chess.PAWN, "quiet", (chess.BISHOP,), True)
    assert s.key() == "pawn:quiet:bishop+support"


def test_a_fork_is_a_fork_whatever_it_hits():
    board = chess.Board("4k3/8/8/1q3r2/8/8/2N5/4K3 w - - 0 1")
    assert signature(board, board.parse_san("Nd4")).key().startswith("knight:quiet:fork")
    board = chess.Board("4k3/8/8/1r3b2/8/8/2N5/4K3 w - - 0 1")
    assert signature(board, board.parse_san("Nd4")).key().startswith("knight:quiet:fork")


def test_mate_check_capture_pin_and_discovery_are_told_apart():
    mate = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
    assert signature(mate, mate.parse_san("Qxf7#")).kind == "mate"
    pin = chess.Board("4k3/8/4n3/8/8/R7/8/4K3 w - - 0 1")  # Re3 pins the knight to its king
    assert signature(pin, pin.parse_san("Re3")).pin
    disc = chess.Board("4k3/4q3/8/8/4N3/8/8/4RK2 w - - 0 1")  # the knight steps away, the rook hits the queen
    s = signature(disc, disc.parse_san("Nc3"))
    assert s.discovered and s.kind == "quiet"


def test_what_is_in_danger_is_the_answer_a_drill_expects():
    from coach.patterns import danger
    # d5 threatens dxc4: the bishop on c4 is in danger.
    b = chess.Board("r5k1/8/3pp3/8/2B5/8/8/6K1 b - - 0 8")
    assert danger(b, b.parse_san("d5"), {"won": "bishop", "threat": "dxc4"}) == ["c4"]
    # a capture: the piece taken.
    b = chess.Board("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1")
    assert danger(b, b.parse_san("Qxd5"), {"won": "knight"}) == ["d5"]
    # mate: the king.
    b = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
    assert danger(b, b.parse_san("Qxf7#"), {"won": "mate"}) == ["e8"]
    # a fork: both pieces, the more valuable first.
    b = chess.Board("4k3/8/8/1q3r2/8/8/2N5/4K3 w - - 0 1")
    assert danger(b, b.parse_san("Nd4"), {"won": "queen"}) == ["b5", "f5"]


def test_good_moves_accepts_every_move_close_to_the_best():
    import chess.engine

    from coach.patterns import good_moves

    board = chess.Board()
    scores = {"e2e4": 40, "d2d4": 35, "g1f3": 0, "a2a4": -60}

    class Engine:
        def analyse(self, b, limit, multipv):
            return [{"pv": [chess.Move.from_uci(u)], "score": chess.engine.PovScore(chess.engine.Cp(cp), chess.WHITE)}
                    for u, cp in scores.items()]

    assert [m.uci() for m in good_moves(Engine(), board, within=50)] == ["e2e4", "d2d4", "g1f3"]
    assert [m.uci() for m in good_moves(Engine(), board, within=10)] == ["e2e4", "d2d4"]


def test_a_decoy_is_an_attacked_piece_with_nothing_to_win():
    import chess.engine

    from coach.patterns import find_decoys, lures, nothing_to_win

    # white just played Nf3; black's bishop on g4 pins nothing and hits the knight, which the queen covers
    b = chess.Board("rn1qkbnr/ppp2ppp/3p4/4p3/4P1b1/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 4")
    assert lures(b) == ["f3"]

    class Engine:  # the side to move gets `gain` more than if it passed
        def __init__(self, gain): self.gain = gain
        def analyse(self, board, limit):
            cp = self.gain if board.turn == chess.BLACK else -0
            return {"score": chess.engine.PovScore(chess.engine.Cp(cp), board.turn)}

    assert nothing_to_win(Engine(30), b) and not nothing_to_win(Engine(150), b)
    sans = ["e4", "e5", "Nf3", "d6", "d4", "Bg4", "dxe5", "Bxf3", "Qxf3", "dxe5", "Bc4", "Nf6", "Qb3", "Qe7", "Nc3", "c6"]
    probs = [0.5] * (len(sans) + 1)
    found = find_decoys(sans, "white", probs, Engine(30), skip=1)
    assert found and all(chess.Board(d["fen"]).turn == chess.BLACK and d["lure"] for d in found)
    assert find_decoys(sans, "white", probs, Engine(150), skip=1) == []
    # a move that threw away a lot is no example of safety
    assert find_decoys(sans, "white", [0.5] + [0.1, 0.9] * 8, Engine(30), skip=1) == []
