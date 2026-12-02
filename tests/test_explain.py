from types import SimpleNamespace

import pytest

from coach.claims import Claim
from coach.explain import build_prompt, explain_moment
from coach.review import review_pgn
from coach.schemas import Explanation, Line
from coach.verify import mentioned_moves, verify
from conftest import LEGAL_PGN


@pytest.fixture
def moment(legal_engine):
    return review_pgn(LEGAL_PGN, "roey", legal_engine).moments[0]  # 5...Bxd1??


F7 = Claim(kind="occupies", after=[], square="f7", piece="pawn", color="black", target="", quote="f7")


def make(lines=None, text="", headline="לקחת את המלכה ונכנסת למט.", question="מה קורה ל-f7 אם המלכה נעלמת?", claims=None):
    return Explanation(
        headline=headline,
        explanation=text or "אחרי Bxd1 הלבן משחק Bxf7+ ואחרי Ke7 המסע Nd5# הוא מט.",
        lines=lines if lines is not None else [
            Line(start="before_move", moves=["dxe5", "Qxg4"]),
            Line(start="after_move", moves=["Bxf7+", "Ke7", "Nd5#"]),
        ],
        principle="לפני שלוקחים כלי גדול, בודקים אילו שחים יש ליריב.",
        question=question,
        claims=[F7] if claims is None else claims,
    )


def test_grounded_explanation_passes(moment):
    check = verify(make(), moment)
    assert check.ok, check.errors
    assert check.moves_checked == 9  # 5 in lines + 4 in prose


def test_line_can_be_cut_short(moment):
    assert verify(make(lines=[Line(start="after_move", moves=["Bxf7+"])]), moment).ok


def test_invented_line_fails(moment):
    check = verify(make(lines=[Line(start="before_move", moves=["Be6"])]), moment)
    assert not check.ok
    assert "not an engine line" in check.errors[0]


def test_illegal_move_fails(moment):
    check = verify(make(lines=[Line(start="before_move", moves=["Qd5"])]), moment)
    assert "illegal" in check.errors[0]


def test_line_must_start_at_the_beginning(moment):
    check = verify(make(lines=[Line(start="after_move", moves=["Ke7"])]), moment)
    assert not check.ok


def test_prose_mentioning_unknown_move_fails(moment):
    check = verify(make(text="היה עדיף לשחק Nf6."), moment)
    assert check.errors == ["mentions 'Nf6', which is not in any engine line"]


def test_move_attached_to_hebrew_prefix_is_detected():
    assert mentioned_moves("אחרי ה-Nxe5 וב-5...Bxd1?? ו-O-O") == ["Nxe5", "Bxd1", "O-O"]
    assert mentioned_moves("הרגלי ב-e5 חלש") == []  # squares are not moves


def test_question_must_not_give_away_the_answer(moment):
    check = verify(make(question="מה עם dxe5?"), moment)
    assert "gives away" in check.errors[0]


def test_prompt_contains_only_engine_lines(moment):
    prompt = build_prompt(moment, player_color="black", player_rating=1190, time_control="180+2")
    assert '"5...Bxd1"' in prompt
    assert '"Bxf7+"' in prompt
    assert "1190" in prompt


class FakeClient:
    """Returns the queued explanations in order, like client.beta.messages.parse would."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        return SimpleNamespace(
            stop_reason="end_turn",
            parsed_output=answer,
            content=[SimpleNamespace(type="text", text=answer.model_dump_json())],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=200),
        )


def test_retries_with_feedback_after_a_hallucination(moment):
    bad = make(text="עדיף היה Nf6.")
    client = FakeClient([bad, make()])

    result = explain_moment(client, moment, player_color="black")

    assert result.verified
    assert result.attempts == 2
    assert result.first_try_errors and not result.errors
    assert result.input_tokens == 2000
    feedback = client.calls[1]["messages"][-1]["content"]
    assert "Nf6" in feedback


def test_gives_up_after_max_attempts(moment):
    bad = make(text="עדיף היה Nf6.")
    result = explain_moment(FakeClient([bad, bad]), moment, player_color="black")
    assert not result.verified
    assert result.attempts == 2
    assert result.errors


def test_false_claim_fails_the_explanation(moment):
    lie = Claim(kind="pinned", after=[], square="f7", piece="pawn", color="black", target="", quote="f7")  # attacked by Bc4, but not pinned
    check = verify(make(claims=[lie]), moment)
    assert any("false claim" in e for e in check.errors)


def test_square_without_a_claim_fails(moment):
    check = verify(make(claims=[]), moment)
    assert any("mentions f7 but no claim covers it" in e for e in check.errors)
