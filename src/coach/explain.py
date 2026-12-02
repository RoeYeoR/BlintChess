"""Turn a critical moment into a coach's explanation with Claude.

The engine has already decided what went wrong. The model only explains it,
and every answer goes through `verify` before it is accepted. If verification
fails, the model gets the errors back and one more try.
"""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import anthropic
import chess

from .facts import move_facts, position_facts
from .models import CriticalMoment, GameReview
from .schemas import Explanation
from .verify import verify

DEFAULT_MODEL = "claude-opus-5-5"
MAX_ATTEMPTS = 2

SYSTEM_PROMPT = """You are a chess coach going over a game with a club player right after it ended.

A chess engine has already analysed the game. You receive one critical moment: the move the player made, the engine's best move and line, and the opponent's best reply to the move that was played. The engine is the source of truth. Your job is to explain what it found in plain language, not to analyse the position yourself.

Rules:
- Only mention moves that appear in the engine lines you are given. Do not invent variations or comment on moves the engine did not show.
- Every claim about the position (what attacks what, what is pinned, defended, hanging or can be captured) must come from board_facts. Never work these out from the FEN yourself.
- When you describe what happens after a move, follow the engine line move by move from its start. Never skip moves: if the line is "Bh6 Bg6 d5 gxh6", do not write "Bh6 is met by gxh6".
- Write moves in standard algebraic notation (SAN), exactly as they appear in the lines.
- In `lines`, copy moves from the start of an engine line. You may cut a line short, but it must begin at its first move.
- Explain the idea behind the moves: what gets attacked, what is left undefended, how the king becomes exposed. Do not just list moves.
- Keep it short and concrete. Match the player's rating: simple words below 1200, more precise ideas above 1800.
- The question must not contain the best move.
- Every statement about the board (what a piece attacks, defends or pins, whether it is attacked, hanging or pinned, what can or cannot be captured, a check, or which piece stands on a square) also goes into `claims`, quoting the words that state it. `after` = the moves from the position before the move, following an engine line from its start ([] for that position). Every square you write needs a claim; use kind "occupies" when you only name the piece there. Claims are checked with a chess library.
- Write all prose in {language}. Keep moves in SAN."""


@dataclass
class ExplainedMoment:
    ply: int
    explanation: dict | None  # Explanation.model_dump(), None if every attempt failed
    verified: bool
    attempts: int
    first_try_errors: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # errors left after the last attempt
    input_tokens: int = 0
    output_tokens: int = 0


def build_prompt(
    moment: CriticalMoment,
    *,
    player_color: str,
    player_rating: int | None,
    time_control: str | None,
) -> str:
    facts = position_facts(moment.fen_before, {"move played": moment.played, "engine's best move": moment.best})
    if moment.refutation:
        after = chess.Board(moment.fen_before)
        after.push_san(moment.played)
        facts += [f"(opponent's best reply) {f}" for f in move_facts(after, moment.refutation[0])]
    data = {
        "player": {"color": player_color, "rating": player_rating, "time_control": time_control},
        "moment": {
            "move": f"{moment.move_label}{moment.played}",
            "severity": moment.severity,
            "phase": moment.phase,
            "win_chance_before": moment.win_prob_before,
            "win_chance_after": moment.win_prob_after,
            "tags": moment.tags,
            "clock_left_s": moment.clock_left_s,
        },
        "fen_before_move": moment.fen_before,
        "board_facts": facts,
        "engine_lines": {
            "before_move": {
                "best": moment.best_line,
                "played_then_opponent_reply": [moment.played, *moment.refutation],
            },
            "after_move": {"opponent_best_reply": moment.refutation},
        },
    }
    return (
        "Explain this critical moment to the player.\n\n"
        + json.dumps(data, indent=2, ensure_ascii=False)
    )


def _feedback(errors: list[str]) -> str:
    listed = "\n".join(f"- {e}" for e in errors)
    return (
        "Your answer failed verification against the engine:\n"
        f"{listed}\n\n"
        "Rewrite it using only the moves in the engine lines provided."
    )


def explain_moment(
    client: anthropic.Anthropic,
    moment: CriticalMoment,
    *,
    player_color: str,
    player_rating: int | None = None,
    time_control: str | None = None,
    language: str = "Hebrew",
    model: str | None = None,
    max_attempts: int = MAX_ATTEMPTS,
) -> ExplainedMoment:
    model = model or os.environ.get("COACH_MODEL") or DEFAULT_MODEL
    result = ExplainedMoment(ply=moment.ply, explanation=None, verified=False, attempts=0)
    messages = [
        {
            "role": "user",
            "content": build_prompt(
                moment,
                player_color=player_color,
                player_rating=player_rating,
                time_control=time_control,
            ),
        }
    ]

    for _ in range(max_attempts):
        result.attempts += 1
        response = client.beta.messages.parse(
            model=model,
            max_tokens=16000,
            system=SYSTEM_PROMPT.format(language=language),
            messages=messages,
            output_format=Explanation,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        result.input_tokens += response.usage.input_tokens
        result.output_tokens += response.usage.output_tokens

        if response.stop_reason == "refusal":
            result.errors = ["model refused"]
            break
        explanation = response.parsed_output
        if explanation is None:
            result.errors = [f"no parsed output (stop_reason={response.stop_reason})"]
            break

        check = verify(explanation, moment)
        if result.attempts == 1:
            result.first_try_errors = check.errors
        result.explanation = explanation.model_dump()
        result.errors = check.errors
        if check.ok:
            result.verified = True
            break

        text = next(b.text for b in response.content if b.type == "text")
        messages += [
            {"role": "assistant", "content": text},
            {"role": "user", "content": _feedback(check.errors)},
        ]

    return result


def explain_review(
    client: anthropic.Anthropic,
    review: GameReview,
    *,
    language: str = "Hebrew",
    model: str | None = None,
) -> list[ExplainedMoment]:
    """Explain every critical moment of a review, in parallel."""
    if not review.moments:
        return []
    with ThreadPoolExecutor(max_workers=len(review.moments)) as pool:
        return list(
            pool.map(
                lambda m: explain_moment(
                    client,
                    m,
                    player_color=review.player_color,
                    player_rating=review.player_rating,
                    time_control=review.time_control,
                    language=language,
                    model=model,
                ),
                review.moments,
            )
        )
