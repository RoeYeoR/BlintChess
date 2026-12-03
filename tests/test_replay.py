import chess.engine

from coach.review import review_pgn
from conftest import LEGAL_PGN, FakeEngine, board_after

Cp = chess.engine.Cp

# roey (Black) plays 5...Qc7 and walks into 6.Nd5, a knight fork on the queen and the bishop.
FORK_PGN = """[White "opp"]
[Black "roey"]
[Result "1-0"]
[Termination "opp won by resignation"]

1. e4 e5 2. Nf3 d6 3. Nc3 c6 4. d4 Be7 5. Bc4 Qc7 6. Nd5 1-0
"""


def fork_review():
    engine = FakeEngine(
        {
            board_after(FORK_PGN, 9).epd(): (Cp(0), ["g8f6"]),  # after 5.Bc4
            board_after(FORK_PGN, 10).epd(): (Cp(250), ["c3d5"]),  # after 5...Qc7??
        }
    )
    return review_pgn(FORK_PGN, "roey", engine)


def test_the_decisive_moment_is_the_biggest_drop():
    d = fork_review().replay["decisive"]
    assert d["move_label"] == "5..." and d["played"]["san"] == "Qc7"
    assert d["show_ply"] == 9
    assert d["killer"] == {"san": "Nd5", "from": "c3", "to": "d5"}


def test_a_fork_names_every_piece_it_hits_and_the_piece_just_moved():
    d = fork_review().replay["decisive"]
    assert d["pattern"] == "fork"
    assert sorted(d["targets"]) == ["c7", "e7"]
    t = d["texts"]
    assert t["xray_title"] == "Nd5 תוקף 2 כלים"
    assert "המלכה" in t["xray"] and "הרץ" in t["xray"]
    assert "כולל המלכה שהרגע הזזת" in t["xray"]
    # Nd5 hits the queen and the bishop on e7, but the king defends the bishop: an attack on the queen, no fork
    assert t["hint"] == "זה לא שח ולא לקיחה: חפש מסע שקט של הפרש שתוקף את המלכה."


def test_xray_lists_the_other_captures_and_checks():
    d = fork_review().replay["decisive"]
    sans = {f["san"] for f in d["forcing"]}
    assert "Nd5" not in sans  # the punishing move is drawn on its own
    assert {"Bxf7+", "dxe5", "Nxe5"} <= sans


def test_killer_placement_lets_the_page_recognise_the_move():
    d = fork_review().replay["decisive"]
    assert d["killer_placement"] == board_after(FORK_PGN, 11).board_fen()


def test_mate_is_named_as_mate(legal_engine):
    replay = review_pgn(LEGAL_PGN, "roey", legal_engine).replay
    d = replay["decisive"]
    assert d["pattern"] == "mate" and d["killer"]["san"] == "Bxf7+"
    assert "מט" in d["texts"]["xray_title"]
    assert replay["intro"].startswith("הפסד")


def test_end_text_and_final_ply():
    replay = fork_review().replay
    assert replay["end_text"] == "הפסדת בכניעה"
    assert replay["final_ply"] == 11


def test_winner_with_no_mistakes_gets_a_clean_game(legal_engine):
    replay = review_pgn(LEGAL_PGN, "opp", legal_engine).replay
    assert replay["decisive"] is None
    assert replay["intro"].startswith("משחק נקי")
    assert replay["praise"] and replay["praise"][0]["played"]["san"] == "Bxf7+"


def test_quiet_refutation_names_the_piece_it_exposes():
    # Before 19.Bh6 in RoeYeoR vs johansalamanca: 19...Bg6 blocks the g-file, the g7 pawn is
    # no longer pinned, and the bishop on h6 is attacked and undefended.
    from coach.replay import _newly_hanging
    import chess

    board = chess.Board("r2q1rk1/1p3ppp/8/p1p1P3/3P4/2NbBP2/PP3Q1P/2K3R1 w - - 0 19")
    board.push_san("Bh6")
    assert [chess.square_name(s) for s in _newly_hanging(board, board.parse_san("Bg6"))] == ["h6"]


def test_big_picture_names_the_weakness_and_the_plan_that_fixes_it():
    import chess
    from coach.strategy import big_picture

    # budda110 vs RoeYeoR before 15...Rac8: the e7 pawn hangs to the d5 knight; 15...Rfe8 covers it.
    bp = big_picture("r4rk1/1p2ppbp/2qp1np1/p2N1P2/4P3/1P2B3/1PPQ2PP/R4RK1 b - - 0 15",
                     chess.BLACK, ["Rfe8", "Qd3", "b5", "c3", "a4", "h3"], "middlegame")
    assert bp["facts"][0]["text"] == "הרגלי שלך ב-e7 מותקף ולא מוגן מספיק."
    assert bp["facts"][0]["tone"] == "bad" and bp["facts"][0]["squares"] == ["e7"]
    assert bp["plan"].startswith("התוכנית: קודם לתקן את החולשה: הרגלי ב-e7.")
    assert "Rfe8" in bp["plan"]


def test_big_picture_in_the_opening_is_about_development():
    import chess
    from coach.strategy import big_picture

    bp = big_picture("rnbq1rk1/ppp1bppp/8/4P3/3Pp3/4B3/PP3PPP/RN1QK1NR w KQ - 0 9",
                     chess.WHITE, ["Nc3", "h6", "Nxe4", "Bb4+", "Nc3", "c5"], "opening")
    assert "עוד לא פיתחת את הפרש ב-b1 והפרש ב-g1." in [f["text"] for f in bp["facts"]]
    assert bp["plan"].startswith("התוכנית: לסיים את הפיתוח.")


def test_an_outpost_is_recognised():
    import chess
    from coach.strategy import outposts

    # White knight on d5, backed by the e4 pawn; no black c- or e-pawn can ever attack it.
    board = chess.Board("4k3/pp3ppp/8/3N4/4P3/8/PP3PPP/4K3 w - - 0 1")
    assert [chess.square_name(s) for s in outposts(board, chess.WHITE)] == ["d5"]


def test_the_replay_speaks_english_too():
    from coach import i18n

    engine = FakeEngine(
        {
            board_after(FORK_PGN, 9).epd(): (Cp(0), ["g8f6"]),
            board_after(FORK_PGN, 10).epd(): (Cp(250), ["c3d5"]),
        }
    )
    replay = review_pgn(FORK_PGN, "roey", engine, lang=i18n.EN).replay
    d = replay["decisive"]
    assert replay["lang"] == "en" and replay["rtl"] is False and replay["outcome"] == "loss"
    assert replay["end_text"] == "You lost by resignation"
    assert d["texts"]["xray_title"] == "Nd5 attacks 2 pieces"
    assert "your queen and bishop" in d["texts"]["xray"] and "including the queen you just moved" in d["texts"]["xray"]
    assert d["texts"]["headline"] == "The game was decided on move 5"
    assert d["texts"]["hint"] == "Not a check and not a capture: look for a quiet knight move that attacks the queen."


def test_every_language_has_every_sentence():
    from coach import i18n

    keys = set(i18n.HE.strings)
    for lang in i18n.LANGS.values():
        # Feminine forms are Hebrew grammar; every other key exists in every language.
        assert {k for k in keys if not k.endswith(".f")} <= set(lang.strings), lang.code
    assert i18n.get("en-US") is i18n.EN and i18n.get("xx") is i18n.HE and i18n.get("English") is i18n.EN


def test_big_picture_in_english():
    import chess
    from coach import i18n
    from coach.strategy import big_picture

    bp = big_picture("r4rk1/1p2ppbp/2qp1np1/p2N1P2/4P3/1P2B3/1PPQ2PP/R4RK1 b - - 0 15",
                     chess.BLACK, ["Rfe8", "Qd3", "b5", "c3", "a4", "h3"], "middlegame", lang=i18n.EN)
    assert bp["facts"][0]["text"] == "Your pawn on e7 is attacked and not defended enough."
    assert bp["plan"].startswith("The plan: first fix the weakness: the pawn on e7. The first move of the engine's line, Rfe8")
