"""The post-game conversation: a short sequence of cards.

Code decides everything that has a right answer: which moments become cards,
in what order, which position each card shows, the arrows, and the move that
solves each question. The LLM only writes the words, and the words are
checked against the engine the same way single explanations are.

Order: what went well first, then the moments where the player could have
taken over, then one lesson, then a takeaway.
"""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Literal

import anthropic
import chess
from pydantic import BaseModel, Field

from .explain import DEFAULT_MODEL
from .claims import Claim, check_claims, mentioned_squares
from .facts import move_facts, position_facts
from .models import CriticalMoment, GameReview, Highlight
from .verify import check_prose_order, mentioned_moves, normalize_san

MAX_PRAISE = 2
MAX_CHANCES = 2
MAX_ATTEMPTS = 2
# Lines shown to the model. Deep engine lines invite it to jump to a late move
# without the moves that lead there, so it only sees the first few.
LINE_PLIES = 6


# ---------- cards planned by code ----------


@dataclass
class MoveRef:
    san: str
    from_square: str
    to_square: str


@dataclass
class Card:
    id: str
    type: str  # "praise" | "chance" | "lesson"
    ply: int  # the player's move this card is about
    show_ply: int  # position to show: after the move for praise, before it otherwise
    move_label: str
    played: MoveRef
    answer: MoveRef | None  # the move the player is asked to find (chance / lesson)
    answer_placement: str | None  # board after the answer, to recognise it on the page
    played_placement: str | None  # board after what was actually played
    lines: list[list[str]]  # engine lines the text may narrate, each from its first move
    fen: str  # position before the move; claims are checked from here
    start_lines: list[list[str]]  # the lines that start from `fen`; a claim's `after` follows one
    facts: dict  # what the LLM is told about this moment
    # Filled in by the LLM:
    title: str = ""
    text: str = ""
    question: str = ""
    hints: list[str] = field(default_factory=list)
    reveal: str = ""
    claims: list[dict] = field(default_factory=list)  # the checked claims behind the words


def _move_ref(board: chess.Board, san: str) -> MoveRef:
    move = board.parse_san(san)
    return MoveRef(san=san, from_square=chess.square_name(move.from_square), to_square=chess.square_name(move.to_square))


def _placement_after(board: chess.Board, san: str) -> str:
    b = board.copy(stack=False)
    b.push_san(san)
    return b.board_fen()


def _praise_card(h: Highlight) -> Card:
    board = chess.Board(h.fen_before)
    best_line = h.best_line[:LINE_PLIES]
    return Card(
        id=f"praise-{h.ply}",
        type="praise",
        ply=h.ply,
        show_ply=h.ply,
        move_label=h.move_label,
        played=_move_ref(board, h.played),
        answer=None,
        answer_placement=None,
        played_placement=None,
        lines=[best_line, *([[h.alternative]] if h.alternative else [])],
        fen=h.fen_before,
        start_lines=[best_line, *([[h.alternative]] if h.alternative else [])],
        facts={
            "kind": h.kind,
            "move": f"{h.move_label}{h.played}",
            "win_chance_before": h.win_prob_before,
            "win_chance_after": h.win_prob_after,
            "engine_line_from_this_move": best_line,
            "engine_second_choice_and_it_was_much_worse": h.alternative,
            "phase": h.phase,
            "board_facts": position_facts(h.fen_before, {"move played": h.played}),
        },
    )


def _moment_facts(m: CriticalMoment) -> list[str]:
    facts = position_facts(m.fen_before, {"move played": m.played, "engine's best move": m.best})
    if m.refutation:
        after = chess.Board(m.fen_before)
        after.push_san(m.played)
        facts += [f"(opponent's best reply) {f}" for f in move_facts(after, m.refutation[0])]
    return facts


def _moment_card(m: CriticalMoment, card_type: str) -> Card:
    board = chess.Board(m.fen_before)
    best_line, refutation = m.best_line[:LINE_PLIES], m.refutation[: LINE_PLIES - 1]
    return Card(
        id=f"{card_type}-{m.ply}",
        type=card_type,
        ply=m.ply,
        show_ply=m.ply - 1,
        move_label=m.move_label,
        played=_move_ref(board, m.played),
        answer=_move_ref(board, m.best) if m.best else None,
        answer_placement=_placement_after(board, m.best) if m.best else None,
        played_placement=_placement_after(board, m.played),
        lines=[best_line, [m.played, *refutation], refutation],
        fen=m.fen_before,
        start_lines=[best_line, [m.played, *refutation]],
        facts={
            "kind": m.kind,
            "move_played": f"{m.move_label}{m.played}",
            "severity": m.severity,
            "win_chance_before": m.win_prob_before,
            "win_chance_after": m.win_prob_after,
            "opponent_had_just_handed_over": m.opponent_gain,
            "engine_best_line": best_line,
            "opponent_best_reply_to_move_played": refutation,
            "tags": m.tags,
            "phase": m.phase,
            "clock_left_s": m.clock_left_s,
            "fen_before_move": m.fen_before,
            "board_facts": _moment_facts(m),
        },
    )


def plan_cards(review: GameReview) -> list[Card]:
    cards = [_praise_card(h) for h in review.highlights[:MAX_PRAISE]]
    chances = [m for m in review.moments if m.kind == "missed_chance" and m.best][:MAX_CHANCES]
    cards += [_moment_card(m, "chance") for m in chances]
    rest = [m for m in review.moments if m not in chances and m.best]
    if rest:
        cards.append(_moment_card(max(rest, key=lambda m: m.drop), "lesson"))
    return cards


# ---------- text written by the LLM ----------


class CardText(BaseModel):
    id: str = Field(description="The id of the card this text belongs to, copied from the input.")
    title: str = Field(description="2-6 words.")
    text: str = Field(description="1-3 short sentences.")
    question: str = Field(description="Chance and lesson cards: a question that sets up the search. Empty for praise.")
    hints: list[str] = Field(
        description="Chance and lesson cards: 2-3 hints, from general to specific. Never the answer move. Empty for praise."
    )
    reveal: str = Field(description="Chance and lesson cards: shown after the answer, explains why it works. Empty for praise.")
    claims: list[Claim] = Field(
        description="Every statement this card's text makes about the board, as a checkable claim."
    )


class ScriptText(BaseModel):
    """A whole script: the cards plus the opening and takeaway (used to check a script as one)."""

    opening: str
    cards: list[CardText]
    takeaway: str


class FrameText(BaseModel):
    opening: str = Field(description="One or two sentences to open the conversation.")
    takeaway: str = Field(description="One short sentence for the player to remember before the next game.")


_COACH = """You are a chess coach talking with a club player right after their game ended. The conversation happens next to the board, in short cards the player clicks through. Keep it human and encouraging; after a loss the player is frustrated, so be warm and brief.

A chess engine has already analysed the game and code has already chosen the cards. Write the words only; do not analyse the position yourself.

Card types:
- praise: something the player did well. Say specifically what was good about the move and why it mattered.
- chance: the opponent had just made a mistake and the player could have taken over, but didn't. Frame it as an opportunity, not a failure ("your opponent opened a door here"). Ask a question that sets up the search, give 2-3 hints from general to specific, and a reveal that explains the winning idea.
- lesson: the one mistake worth remembering. Frame it as a habit to build, with a question, 2-3 hints and a reveal.
"""

CARD_SYSTEM = _COACH + """
You are writing ONE card of the conversation now; the others are written separately. `conversation` shows where this card sits.

Rules:
- Every claim about the position (what attacks what, what is pinned, defended, hanging or can be captured) must come from the card's board_facts. Never work these out from the FEN yourself.
- Only mention moves that appear in the card's engine lines, in SAN exactly as given.
- When you describe what happens after a move, follow the engine line move by move from its start. Never skip moves: if the line is "Bh6 Bg6 d5 gxh6", do not write "Bh6 is met by gxh6".
- The question and hints must never contain the answer move.
- Every statement about the board (what a piece attacks, defends or pins, whether it is attacked, hanging or pinned, what can or cannot be captured, a check, or simply which piece stands on a square) also goes into `claims`, quoting the words that state it. `after` is the list of moves from the position before the move, following one of the card's engine lines from its start ([] for that position). Every square you write in the text needs a claim; use kind "occupies" when you only name the piece there. Claims are checked with a chess library, and a false one fails the card.
- Match the player's rating: simple words below 1200, more precise ideas above 1800.
- Write all text in {language}. Keep moves in SAN."""

FRAME_SYSTEM = _COACH + """
Write only the opening (one or two sentences before the first card) and the takeaway (one sentence to remember before the next game). The cards themselves are written separately; `cards` lists what they cover.

Rules:
- Never mention squares. Mention a move only if it appears in `cards`, in SAN exactly as given.
- Match the player's rating and the result: after a loss, warm and brief.
- Write in {language}."""


def _player(review: GameReview) -> dict:
    return {
        "color": review.player_color,
        "rating": review.player_rating,
        "result": review.result,
        "time_control": review.time_control,
    }


def _outline(cards: list[Card]) -> list[dict]:
    return [{"id": c.id, "type": c.type, "move": f"{c.move_label}{c.played.san}"} for c in cards]


def card_prompt(review: GameReview, card: Card, cards: list[Card]) -> str:
    data = {
        "player": _player(review),
        "conversation": _outline(cards),
        "this_card": {"id": card.id, "type": card.type, **card.facts},
    }
    return f"Write the coach's words for card {card.id}.\n\n" + json.dumps(data, indent=2, ensure_ascii=False)


def frame_prompt(review: GameReview, cards: list[Card]) -> str:
    data = {"player": _player(review), "cards": _outline(cards)}
    return "Write the opening and the takeaway.\n\n" + json.dumps(data, indent=2, ensure_ascii=False)


def card_errors(text: CardText, card: Card) -> list[str]:
    texts = [text.title, text.text, text.question, *text.hints, text.reveal]
    errors = check_prose_order(texts, card.lines, label=f"{card.id}: ")
    errors += check_claims(text.claims, fen=card.fen, start_lines=card.start_lines, texts=texts, label=f"{card.id}: ")
    if card.answer:
        answer = normalize_san(card.answer.san)
        for part in (text.question, *text.hints):
            if answer in {normalize_san(s) for s in mentioned_moves(part)}:
                errors.append(f"{card.id}: the question or a hint gives away the answer {card.answer.san!r}")
    return errors


def frame_check(frame: FrameText, cards: list[Card]) -> list[str]:
    all_lines = [line for c in cards for line in c.lines]
    errors = check_prose_order([frame.opening, frame.takeaway], all_lines, label="opening/takeaway: ")
    for sq in mentioned_squares(f"{frame.opening} {frame.takeaway}", set()):
        errors.append(f"opening/takeaway mentions the square {sq}; keep squares inside the cards")
    return errors


def frame_errors(script: ScriptText, cards: list[Card]) -> list[str]:
    """Errors outside the cards: ids and order, opening and takeaway."""
    errors = []
    if [t.id for t in script.cards] != [c.id for c in cards]:
        errors.append(f"card ids must be exactly {[c.id for c in cards]} in this order")
    return errors + frame_check(FrameText(opening=script.opening, takeaway=script.takeaway), cards)


def verify_script(script: ScriptText, cards: list[Card]) -> list[str]:
    by_id = {c.id: c for c in cards}
    errors = frame_errors(script, cards)
    for t in script.cards:
        if t.id in by_id:
            errors += card_errors(t, by_id[t.id])
    return errors


@dataclass
class CoachScript:
    opening: str
    cards: list[Card]
    takeaway: str
    verified: bool  # every card passed; if not, only the cards that passed are kept
    attempts: int  # the most attempts any one card (or the frame) needed
    first_try_errors: list[str]
    errors: list[str]
    dropped: list[str] = field(default_factory=list)  # ids of cards removed for failing verification
    input_tokens: int = 0
    output_tokens: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Outcome:
    value: BaseModel | None = None
    attempts: int = 0
    first_errors: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


def _write_checked(client, model: str, system: str, prompt: str, fmt, check, max_attempts: int) -> _Outcome:
    """One structured answer, checked; on failure the errors go back to the model for another try."""
    out = _Outcome()
    messages = [{"role": "user", "content": prompt}]
    for _ in range(max_attempts):
        out.attempts += 1
        response = client.beta.messages.parse(
            model=model,
            max_tokens=16000,
            system=system,
            messages=messages,
            output_format=fmt,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        out.input_tokens += response.usage.input_tokens
        out.output_tokens += response.usage.output_tokens
        if response.stop_reason == "refusal" or response.parsed_output is None:
            out.errors = [f"no usable output (stop_reason={response.stop_reason})"]
            break
        errors = check(response.parsed_output)
        if out.attempts == 1:
            out.first_errors = errors
        out.errors = errors
        if not errors:
            out.value = response.parsed_output
            break
        feedback = "Your answer failed verification against the engine:\n" + "\n".join(f"- {e}" for e in errors)
        text = next(b.text for b in response.content if b.type == "text")
        messages += [
            {"role": "assistant", "content": text},
            {"role": "user", "content": feedback + "\n\nRewrite it, keeping everything else."},
        ]
    return out


def write_script(
    client: anthropic.Anthropic,
    review: GameReview,
    *,
    language: str = "Hebrew",
    model: str | None = None,
    max_attempts: int = MAX_ATTEMPTS,
) -> CoachScript:
    """Each card, and the opening and takeaway, written in parallel and checked on its own.

    A card that still fails after its retry is dropped; the rest of the conversation stays.
    """
    cards = plan_cards(review)
    result = CoachScript(opening="", cards=cards, takeaway="", verified=False, attempts=0, first_try_errors=[], errors=[])
    if not cards:
        result.verified = True
        return result

    model = model or os.environ.get("COACH_MODEL") or DEFAULT_MODEL
    card_system = CARD_SYSTEM.format(language=language)
    with ThreadPoolExecutor(max_workers=len(cards) + 1) as pool:
        card_jobs = [
            pool.submit(
                _write_checked,
                client,
                model,
                card_system,
                card_prompt(review, card, cards),
                CardText,
                lambda text, card=card: card_errors(text, card),
                max_attempts,
            )
            for card in cards
        ]
        frame_job = pool.submit(
            _write_checked,
            client,
            model,
            FRAME_SYSTEM.format(language=language),
            frame_prompt(review, cards),
            FrameText,
            lambda frame: frame_check(frame, cards),
            max_attempts,
        )
        outcomes = [job.result() for job in card_jobs]
        frame = frame_job.result()

    kept = []
    for card, out in zip(cards, outcomes):
        if out.value is None:
            result.dropped.append(card.id)
            continue
        text = out.value
        card.title, card.text, card.question = text.title, text.text, text.question
        card.hints, card.reveal = list(text.hints), text.reveal
        card.claims = [c.model_dump() for c in text.claims]
        kept.append(card)
    result.cards = kept
    if frame.value is not None:
        result.opening, result.takeaway = frame.value.opening, frame.value.takeaway

    everything = [*outcomes, frame]
    result.attempts = max(o.attempts for o in everything)
    result.first_try_errors = [e for o in everything for e in o.first_errors]
    result.errors = [e for o in everything if o.value is None for e in o.errors]
    result.input_tokens = sum(o.input_tokens for o in everything)
    result.output_tokens = sum(o.output_tokens for o in everything)
    result.verified = all(o.value is not None for o in everything)
    return result
