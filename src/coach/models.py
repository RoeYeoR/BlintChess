from __future__ import annotations

from dataclasses import asdict, dataclass, field

import chess


@dataclass(frozen=True)
class Eval:
    """Engine evaluation of one position, always from White's point of view."""

    cp: int | None = None
    mate: int | None = None  # >0: White mates in N, <0: Black mates in N
    terminal: str | None = None  # "white_won" | "black_won" | "draw" once the game is over
    best_line: tuple[str, ...] = ()  # SAN, starting from this position
    # The engine's second choice, to tell an only move from one of several good ones.
    alt_cp: int | None = None
    alt_mate: int | None = None
    alt_move: str | None = None

    def alternative(self) -> "Eval | None":
        if self.alt_cp is None and self.alt_mate is None:
            return None
        return Eval(cp=self.alt_cp, mate=self.alt_mate)


@dataclass
class Ply:
    """One half-move of the game with the evaluation before and after it."""

    index: int  # 1-based half-move number
    color: chess.Color
    san: str
    uci: str
    fen_before: str
    clock_s: float | None  # clock left for the mover after the move, if the PGN has it
    before: Eval
    after: Eval

    @property
    def move_label(self) -> str:
        number = (self.index + 1) // 2
        return f"{number}." if self.color == chess.WHITE else f"{number}..."


@dataclass
class CriticalMoment:
    ply: int
    kind: str  # "mistake" | "missed_chance" (the opponent had just erred and it was not punished)
    move_label: str
    played: str
    best: str | None
    best_line: list[str]
    refutation: list[str]  # the opponent's best line after the played move
    win_prob_before: float  # player's point of view, 0..1
    win_prob_after: float
    drop: float
    severity: str  # "inaccuracy" | "mistake" | "blunder"
    phase: str  # "opening" | "middlegame" | "endgame"
    tags: list[str]
    clock_left_s: float | None
    fen_before: str
    opponent_gain: float = 0.0  # how much the opponent's previous move had just handed the player


@dataclass
class Highlight:
    """A move the player should feel good about."""

    ply: int
    kind: str  # "punished" (made the opponent pay for a mistake) | "only_move" (found the one good move)
    move_label: str
    played: str
    best_line: list[str]  # what the engine expected next, starting with the played move
    alternative: str | None  # the engine's second choice, which was clearly worse
    win_prob_before: float
    win_prob_after: float
    score: float  # how impressive: win chance kept vs the alternative, or the gain punished
    phase: str
    clock_left_s: float | None
    fen_before: str


@dataclass
class GameReview:
    game_url: str | None
    white: str
    black: str
    player: str
    player_color: str  # "white" | "black"
    player_rating: int | None
    result: str
    time_class: str | None
    time_control: str | None
    win_probs: list[float]  # player's win probability after each ply (index 0 = start)
    sans: list[str] = field(default_factory=list)  # every move of the game, SAN
    positions: list[str] = field(default_factory=list)  # board FEN after each ply (index 0 = start)
    moments: list[CriticalMoment] = field(default_factory=list)
    highlights: list[Highlight] = field(default_factory=list)
    explanations: list = field(default_factory=list)  # explain.ExplainedMoment, one per moment
    replay: dict = field(default_factory=dict)  # the templated post-game replay (replay.py)
    lessons: list[dict] = field(default_factory=list)  # each mistake's category, for the profile (lessons.py)
    clock: dict | None = None  # how the player used the clock (clock.py); None without clocks in the PGN

    def to_dict(self) -> dict:
        return asdict(self)
