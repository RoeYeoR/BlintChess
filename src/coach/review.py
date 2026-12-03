"""PGN in, GameReview out."""

from __future__ import annotations

import io

import chess
import chess.pgn

from . import i18n, skills
from .analysis import Engine, analyze_game
from .clock import game_clock
from .lessons import game_lessons
from .models import GameReview
from .motifs import _Probe
from .moments import find_critical_moments, find_highlights
from .replay import build_replay
from .winprob import win_prob


def parse_time_control(tc: str | None) -> int | None:
    """Base time in seconds for "180+2" / "600". None for daily games or unknown."""
    if not tc or "/" in tc or tc == "-":
        return None
    try:
        return int(tc.split("+")[0])
    except ValueError:
        return None


def _rating(game: chess.pgn.Game, color: chess.Color) -> int | None:
    value = game.headers.get("WhiteElo" if color == chess.WHITE else "BlackElo", "")
    return int(value) if value.isdigit() else None


def player_color(game: chess.pgn.Game, username: str) -> chess.Color:
    name = username.lower()
    if game.headers.get("White", "").lower() == name:
        return chess.WHITE
    if game.headers.get("Black", "").lower() == name:
        return chess.BLACK
    raise ValueError(f"{username!r} did not play in this game")


def review_pgn(
    pgn: str,
    username: str,
    engine: Engine,
    *,
    depth: int = 14,
    limit: int = 3,
    min_severity: str = "mistake",
    game_url: str | None = None,
    time_class: str | None = None,
    lang: i18n.Lang = i18n.DEFAULT,
    progress=None,
    cache=None,
) -> GameReview:
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        raise ValueError("could not parse PGN")
    color = player_color(game, username)
    time_control = game.headers.get("TimeControl")

    # progress(done, total, win_chance): the player's win chance after each evaluated ply, as it comes.
    on_ply = (lambda done, total, ev: progress(done, total, round(win_prob(ev, color), 3))) if progress else None
    plies = analyze_game(game, engine, depth=depth, cache=cache, on_ply=on_ply)
    moments = find_critical_moments(
        plies,
        color,
        limit=limit,
        min_severity=min_severity,
        base_time_s=parse_time_control(time_control),
    )
    win_probs = [round(win_prob(plies[0].before, color), 3)] if plies else []
    win_probs += [round(win_prob(p.after, color), 3) for p in plies]

    board = game.board()
    positions = [board.board_fen()]
    for ply in plies:
        board.push_san(ply.san)
        positions.append(board.board_fen())

    review = GameReview(
        game_url=game_url or game.headers.get("Link"),
        white=game.headers.get("White", "?"),
        black=game.headers.get("Black", "?"),
        player=username,
        player_color="white" if color == chess.WHITE else "black",
        player_rating=_rating(game, color),
        result=game.headers.get("Result", "*"),
        time_class=time_class,
        time_control=time_control,
        win_probs=win_probs,
        sans=[p.san for p in plies],
        positions=positions,
        moments=moments,
        highlights=find_highlights(plies, color),
    )
    think = _clock(review, plies, color, game)
    review.replay = build_replay(review, plies, game.headers.get("Termination", ""), engine, lang, think)
    review.lessons = game_lessons(review, plies, _Probe(engine, depth=depth), think)
    return review


def _clock(review: GameReview, plies, color: chess.Color, game: chess.pgn.Game) -> dict[int, float]:
    """Fill review.clock (small enough to store) and return the think time per ply."""
    lost = review.result in ("1-0", "0-1") and (review.result == "1-0") != (color == chess.WHITE)
    full = game_clock(plies, color, review.time_control, game.headers.get("Termination", ""), lost)
    if full is None:
        return {}
    think = full.pop("think")
    review.clock = full
    return think


def lessons_pgn(pgn: str, username: str, engine: Engine, *, depth: int = 12, cache=None) -> dict:
    """Only what the profile needs from a game: who played what, the result, and its lessons.

    Lighter than review_pgn (no replay, no texts), for analysing many past games at once.
    """
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        raise ValueError("could not parse PGN")
    color = player_color(game, username)
    time_control = game.headers.get("TimeControl")
    plies = analyze_game(game, engine, depth=depth, cache=cache)
    moments = find_critical_moments(plies, color, base_time_s=parse_time_control(time_control))
    review = GameReview(
        game_url=None, white=game.headers.get("White", "?"), black=game.headers.get("Black", "?"),
        player=username, player_color="white" if color == chess.WHITE else "black", player_rating=_rating(game, color),
        result=game.headers.get("Result", "*"), time_class=None, time_control=time_control, win_probs=[], moments=moments,
    )
    think = _clock(review, plies, color, game)
    probe = _Probe(engine, depth=depth)
    return {
        "color": review.player_color,
        "result": review.result,
        "time_control": time_control,
        "clock": review.clock,
        "lessons": game_lessons(review, plies, probe, think),
        "tactics": skills.scan(plies, color, extra=_engine_motifs(plies, probe)),
        "facts": skills.game_facts(plies, color, dict(game.headers)),
    }


def _engine_motifs(plies, probe):
    """The two themes only an engine can see (zugzwang, the in-between move), for the best move of a chance."""
    from .motifs import describe_move

    last = {p.fen_before: p for p in plies}
    prev_capture: dict[str, int | None] = {}
    for a, b in zip(plies, plies[1:]):
        board = chess.Board(a.fen_before)
        mv = board.parse_san(a.san)
        prev_capture[b.fen_before] = mv.to_square if board.is_capture(mv) else None

    def extra(board: chess.Board, san: str) -> list[str]:
        fen = board.fen()
        p = last.get(fen)
        try:
            idea = describe_move(board, san, probe, pv=list(p.before.best_line) if p else None,
                                 last_capture_square=prev_capture.get(fen))
        except ValueError:
            return []
        return [m for m in idea.motifs if m in ("zugzwang", "intermezzo")]

    return extra
