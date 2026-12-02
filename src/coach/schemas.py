"""The structured output the LLM must return for each critical moment."""

from typing import Literal

from pydantic import BaseModel, Field

from .claims import Claim


class Line(BaseModel):
    start: Literal["before_move", "after_move"] = Field(
        description="before_move: from the position before the player's move. "
        "after_move: from the position after the move the player actually played."
    )
    moves: list[str] = Field(description="Moves in SAN, copied from the engine lines provided.")


class Explanation(BaseModel):
    headline: str = Field(description="One sentence: what went wrong.")
    explanation: str = Field(description="2-4 short sentences explaining why, for this player's level.")
    lines: list[Line] = Field(description="The engine lines the explanation relies on.")
    principle: str = Field(description="One general rule the player can reuse in future games.")
    question: str = Field(
        description="A question that nudges the player to find the better move without giving it away."
    )
    claims: list[Claim] = Field(description="Every statement the text makes about the board, as a checkable claim.")
