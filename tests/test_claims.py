from coach.claims import Claim, check_claim, check_claims, mentioned_squares

# RoeYeoR vs johansalamanca before 17.Rxd3: the knight on d3 checks the king on
# c1 and forks the queen on f2. The coach once wrote that the rook on d1 was
# "attacked and undefended"; it was neither.
RXD3_FEN = "r2q1rk1/1pp2ppp/8/p3Pb2/3P4/2NnBP2/PP3Q1P/2KR3R w - - 0 17"
RXD3_LINES = [["Rxd3", "Bxd3", "h4", "b5", "Rg1", "Ra6", "h5", "f6"], ["Kd2"]]

BH6_FEN = "r2q1rk1/1p3ppp/8/p1p1P3/3P4/2NbBP2/PP3Q1P/2K3R1 w - - 0 19"
BH6_LINES = [["d5", "Bg6", "h4"], ["Bh6", "Bg6", "d5", "gxh6", "f4"]]


def claim(**kw):
    base = dict(after=[], target="", quote="")
    return Claim(**{**base, **kw})


def test_the_rxd3_hallucination_is_caught():
    c = claim(kind="attacked", square="d1", piece="rook", color="white")
    assert "attacked by: none" in check_claim(c, RXD3_FEN, RXD3_LINES)
    c = claim(kind="undefended", square="d1", piece="rook", color="white")
    assert "defended by" in check_claim(c, RXD3_FEN, RXD3_LINES)


def test_true_claims_about_the_fork_pass():
    assert check_claim(claim(kind="attacks", square="d3", piece="knight", color="black", target="f2"), RXD3_FEN, RXD3_LINES) is None
    assert check_claim(claim(kind="in_check", square="c1", piece="king", color="white"), RXD3_FEN, RXD3_LINES) is None
    assert check_claim(claim(kind="can_capture", square="d1", piece="rook", color="white", target="d3"), RXD3_FEN, RXD3_LINES) is None


def test_the_pin_before_bh6_is_checked_both_ways():
    after_bh6 = claim(kind="cannot_capture", after=["Bh6"], square="g7", piece="pawn", color="black", target="h6")
    assert check_claim(after_bh6, BH6_FEN, BH6_LINES) is None
    too_soon = claim(kind="can_capture", after=["Bh6"], square="g7", piece="pawn", color="black", target="h6")
    assert "pinned" in check_claim(too_soon, BH6_FEN, BH6_LINES)
    after_block = claim(kind="can_capture", after=["Bh6", "Bg6", "d5"], square="g7", piece="pawn", color="black", target="h6")
    assert check_claim(after_block, BH6_FEN, BH6_LINES) is None


def test_wrong_piece_on_the_square_is_caught():
    c = claim(kind="occupies", square="d3", piece="bishop", color="black")
    assert "no black bishop on d3" in check_claim(c, RXD3_FEN, RXD3_LINES)


def test_after_must_follow_an_engine_line():
    c = claim(kind="occupies", after=["Kd2", "Nxf2"], square="f2", piece="knight", color="black")
    assert "does not follow an engine line" in check_claim(c, RXD3_FEN, RXD3_LINES)


def test_squares_in_prose_need_a_claim():
    text = "הפרש על d3 נותן שח ומזלג על המלכה ב-f2, ו-17.Rxd3 מחסל אותו."
    errors = check_claims([], fen=RXD3_FEN, start_lines=RXD3_LINES, texts=[text])
    assert len(errors) == 2 and "d3" in errors[0] and "f2" in errors[1]

    claims = [
        claim(kind="attacks", square="d3", piece="knight", color="black", target="f2", quote="הפרש על d3 נותן שח ומזלג על המלכה ב-f2"),
    ]
    assert check_claims(claims, fen=RXD3_FEN, start_lines=RXD3_LINES, texts=[text]) == []


def test_quote_must_be_in_the_text():
    c = claim(kind="occupies", square="d3", piece="knight", color="black", quote="הפרש על d3")
    errors = check_claims([c], fen=RXD3_FEN, start_lines=RXD3_LINES, texts=["אין כאן כלום"])
    assert any("not in the text" in e for e in errors)


def test_pawn_moves_and_numbered_moves_are_not_square_mentions():
    assert mentioned_squares("אחרי 20.d5 ואז d5 שוב, והרגלי על e5", {"d5"}) == ["e5"]
    assert mentioned_squares("Nxe5 ו-gxh6", set()) == []


def test_safe_ignores_pinned_attackers():
    after_bh6 = dict(after=["Bh6"], square="h6", piece="bishop", color="white", target="", quote="")
    assert check_claim(Claim(kind="safe", **after_bh6), BH6_FEN, BH6_LINES) is None  # only the pinned g7 pawn hits h6
    assert "can be taken" in check_claim(
        Claim(kind="safe", after=[], square="f2", piece="queen", color="white", target="", quote=""), RXD3_FEN, RXD3_LINES
    )
