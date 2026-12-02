"""coach --user NAME [--game-id ID | --pgn FILE] [--time-class blitz] [--explain] [--json]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import chess.engine
from dotenv import load_dotenv

from .analysis import find_stockfish
from .chesscom import ChessComClient
from .review import review_pgn


def print_review(review) -> None:
    print(f"{review.white} vs {review.black}  {review.result}  ({review.time_class or '?'} {review.time_control or ''})")
    if review.game_url:
        print(review.game_url)
    print(f"You played {review.player_color}.\n")
    for h in review.highlights:
        what = (
            "punished the opponent's mistake"
            if h.kind == "punished"
            else f"only good move (engine's next choice: {h.alternative})"
        )
        print(f"GOOD  {h.move_label}{h.played}  {what}  win chance {h.win_prob_before:.0%} -> {h.win_prob_after:.0%}")
    if review.highlights:
        print()
    if not review.moments:
        print("No critical mistakes found.")
        return
    explained = {e.ply: e for e in review.explanations}
    for m in review.moments:
        label = "MISSED CHANCE" if m.kind == "missed_chance" else m.severity.upper()
        print(f"{m.move_label}{m.played}  {label}  ({m.phase})")
        print(f"  win chance {m.win_prob_before:.0%} -> {m.win_prob_after:.0%}")
        if m.best:
            print(f"  best: {m.best}   line: {' '.join(m.best_line)}")
        if m.refutation:
            print(f"  opponent's answer: {' '.join(m.refutation)}")
        if m.tags:
            print(f"  tags: {', '.join(m.tags)}")
        if m.clock_left_s is not None:
            print(f"  clock left: {m.clock_left_s:.0f}s")
        e = explained.get(m.ply)
        if e is not None:
            print_explanation(e)
        print()


def print_explanation(e) -> None:
    status = "verified" if e.verified else "FAILED verification"
    print(f"  --- coach ({status}, {e.attempts} attempt(s)) ---")
    if not e.verified:
        for err in e.errors:
            print(f"  ! {err}")
        return
    x = e.explanation
    print(f"  {x['headline']}")
    print(f"  {x['explanation']}")
    print(f"  Principle: {x['principle']}")
    print(f"  Try it: {x['question']}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="coach", description="Find the moments that decided a game.")
    p.add_argument("--user", required=True, help="chess.com username (the player being coached)")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--game-id", help="chess.com game id (the number at the end of the game URL)")
    src.add_argument("--pgn", type=Path, help="analyze a local PGN file instead of fetching")
    p.add_argument("--time-class", choices=["bullet", "blitz", "rapid", "daily"], help="with neither --game-id nor --pgn: latest game of this type")
    p.add_argument("--depth", type=int, default=14)
    p.add_argument("--limit", type=int, default=3, help="max critical moments")
    p.add_argument("--min-severity", choices=["inaccuracy", "mistake", "blunder"], default="mistake")
    p.add_argument("--stockfish", help="path to the Stockfish binary")
    p.add_argument("--explain", action="store_true", help="add coach explanations (Claude API)")
    p.add_argument("--lang", default="Hebrew", help="language of the explanations")
    p.add_argument("--json", action="store_true", help="print the review as JSON")
    p.add_argument("--html", type=Path, help="also write the review as an HTML page")
    args = p.parse_args(argv)
    load_dotenv()
    sys.stdout.reconfigure(encoding="utf-8")

    game_url = time_class = None
    if args.pgn:
        pgn = args.pgn.read_text(encoding="utf-8")
    else:
        client = ChessComClient()
        game = (
            client.find_game(args.user, args.game_id)
            if args.game_id
            else client.latest_game(args.user, args.time_class)
        )
        if game is None:
            sys.exit("Game not found in the player's recent archives.")
        pgn, game_url, time_class = game["pgn"], game.get("url"), game.get("time_class")

    try:
        stockfish = find_stockfish(args.stockfish)
    except FileNotFoundError as e:
        sys.exit(str(e))

    with chess.engine.SimpleEngine.popen_uci(stockfish) as engine:
        review = review_pgn(
            pgn,
            args.user,
            engine,
            depth=args.depth,
            limit=args.limit,
            min_severity=args.min_severity,
            game_url=game_url,
            time_class=time_class,
        )

    if args.explain:
        import anthropic

        from .explain import explain_review

        review.explanations = explain_review(anthropic.Anthropic(), review, language=args.lang)

    if args.html:
        from .report import render

        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(render(review.to_dict()), encoding="utf-8")

    if args.json:
        print(json.dumps(review.to_dict(), indent=2, ensure_ascii=False))
    else:
        print_review(review)


if __name__ == "__main__":
    main()
