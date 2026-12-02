import threading
from types import SimpleNamespace

import chess.engine

from coach.claims import Claim
from coach.review import review_pgn
from coach.script import CardText, FrameText, ScriptText, card_prompt, plan_cards, verify_script, write_script
from conftest import FakeEngine, board_after
from test_moments import MISSED_PGN

Cp, Mate = chess.engine.Cp, chess.engine.Mate


def missed_review():
    """roey (White) finds 5.Nxe5, then misses 6.Bxf7+ and plays 6.Kxd1."""
    engine = FakeEngine(
        {
            board_after(MISSED_PGN, 7).epd(): (Cp(0), ["b8c6"]),
            board_after(MISSED_PGN, 8).epd(): (Cp(0), ["f3e5"], Cp(-300), ["d2d3"]),
            board_after(MISSED_PGN, 9).epd(): (Cp(150), ["d6e5", "d1g4"]),
            board_after(MISSED_PGN, 10).epd(): (Mate(2), ["c4f7", "e8e7", "c3d5"]),
            board_after(MISSED_PGN, 11).epd(): (Cp(-450), ["d6e5"]),
        }
    )
    return review_pgn(MISSED_PGN, "roey", engine)


def test_cards_go_praise_then_chance():
    cards = plan_cards(missed_review())
    assert [(c.type, c.move_label + c.played.san) for c in cards] == [
        ("praise", "5.Nxe5"),
        ("chance", "6.Kxd1"),
    ]
    praise, chance = cards
    assert praise.show_ply == 9  # after the praised move
    assert (praise.played.from_square, praise.played.to_square) == ("f3", "e5")
    assert chance.show_ply == 10  # before the missed move
    assert chance.answer.san == "Bxf7+"
    assert (chance.answer.from_square, chance.answer.to_square) == ("c4", "f7")
    # Board after the answer / after the move played, so the page can recognise what the user tries.
    assert chance.answer_placement != chance.played_placement


def text_for(cards, **overrides):
    texts = []
    for c in cards:
        t = dict(id=c.id, title="כותרת", text="טקסט", question="", hints=[], reveal="", claims=[])
        if c.type != "praise":
            c4 = Claim(kind="occupies", after=[], square="c4", piece="bishop", color="white", target="", quote="הרץ ב-c4")
            t.update(question="מה הלבן יכול לעשות כאן?", hints=["חפש שח", "הרץ ב-c4"], reveal="אחרי Bxf7+ Ke7 בא Nd5#.", claims=[c4])
        t.update(overrides.get(c.id, {}))
        texts.append(CardText(**t))
    return ScriptText(opening="משחק לא פשוט.", cards=texts, takeaway="לפני שלוקחים, בודקים שחים.")


def test_grounded_script_passes():
    cards = plan_cards(missed_review())
    assert verify_script(text_for(cards), cards) == []


def test_hint_that_gives_away_the_answer_fails():
    cards = plan_cards(missed_review())
    bad = text_for(cards, **{"chance-11": {"hints": ["נסה Bxf7+"]}})
    assert any("gives away" in e for e in verify_script(bad, cards))


def test_move_from_another_card_is_rejected():
    cards = plan_cards(missed_review())
    bad = text_for(cards, **{"praise-9": {"text": "גם Bxf7+ היה טוב."}})
    assert any("praise-9" in e and "Bxf7" in e for e in verify_script(bad, cards))


def test_cards_must_keep_ids_and_order():
    cards = plan_cards(missed_review())
    script = text_for(cards)
    script.cards.reverse()
    assert any("card ids" in e for e in verify_script(script, cards))


class FakeClient:
    """Answers like client.beta.messages.parse, per call type, whatever order the parallel calls arrive in.

    replies: {"frame": [FrameText, ...], "<card id>": [CardText, ...]}, used in turn for each retry.
    """

    def __init__(self, replies):
        self.replies = {k: list(v) for k, v in replies.items()}
        self.calls = {}
        self.lock = threading.Lock()
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        prompt = kwargs["messages"][0]["content"]
        key = "frame" if kwargs["output_format"] is FrameText else prompt.split("card ", 1)[1].split(".", 1)[0]
        with self.lock:
            self.calls.setdefault(key, []).append(kwargs)
            answer = self.replies[key].pop(0)
        return SimpleNamespace(
            stop_reason="end_turn",
            parsed_output=answer,
            content=[SimpleNamespace(type="text", text=answer.model_dump_json())],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=300),
        )


def replies_for(script, **extra):
    """One good reply per card and for the frame, plus any extra replies placed first."""
    replies = {t.id: [t] for t in script.cards}
    replies["frame"] = [FrameText(opening=script.opening, takeaway=script.takeaway)]
    for key, first in extra.items():
        replies[key] = [*first, *replies[key]]
    return replies


def test_each_card_is_written_and_checked_on_its_own():
    review = missed_review()
    cards = plan_cards(review)
    good = text_for(cards)
    bad_chance = text_for(cards, **{"chance-11": {"question": "למה לא Bxf7+?"}}).cards[1]
    client = FakeClient(replies_for(good, **{"chance-11": [bad_chance]}))

    script = write_script(client, review)

    assert script.verified and script.attempts == 2
    assert len(client.calls["chance-11"]) == 2 and len(client.calls["praise-9"]) == 1  # only the bad card retried
    assert "gives away" in client.calls["chance-11"][1]["messages"][-1]["content"]
    assert script.first_try_errors and not script.errors
    assert script.cards[1].hints == ["חפש שח", "הרץ ב-c4"]
    assert script.cards[1].claims[0]["square"] == "c4"
    assert script.to_dict()["cards"][1]["answer"]["san"] == "Bxf7+"
    assert script.opening == "משחק לא פשוט."
    assert script.input_tokens == 4000  # 2 calls for the chance card, 1 for praise, 1 for the frame


def test_a_card_that_keeps_failing_is_dropped_and_the_rest_kept():
    review = missed_review()
    cards = plan_cards(review)
    good = text_for(cards)
    bad = text_for(cards, **{"chance-11": {"reveal": "העיקר הוא Nd5#."}}).cards[1]  # skips Bxf7+ Ke7
    replies = replies_for(good)
    replies["chance-11"] = [bad, bad]
    script = write_script(FakeClient(replies), review)
    assert not script.verified
    assert script.dropped == ["chance-11"]
    assert [c.id for c in script.cards] == ["praise-9"]
    assert script.cards[0].title == "כותרת"
    assert script.opening == "משחק לא פשוט."


def test_card_prompt_holds_only_its_own_facts():
    review = missed_review()
    cards = plan_cards(review)
    prompt = card_prompt(review, cards[1], cards)
    assert '"id": "chance-11"' in prompt and "Bxf7+" in prompt
    assert '"alternative' not in prompt  # the praise card's facts stay out


def test_false_claim_in_a_card_fails():
    cards = plan_cards(missed_review())
    lie = Claim(kind="pinned", after=[], square="c4", piece="bishop", color="white", target="", quote="הרץ ב-c4")
    bad = text_for(cards, **{"chance-11": {"claims": [lie]}})
    assert any("chance-11: false claim" in e and "not pinned" in e for e in verify_script(bad, cards))


def test_squares_in_the_opening_are_rejected():
    cards = plan_cards(missed_review())
    script = text_for(cards)
    script.opening = "הכל התחיל על f7."
    assert any("opening/takeaway mentions the square f7" in e for e in verify_script(script, cards))
