"""How often do the LLM's explanations survive verification?

A fixed set of critical moments from real games (evals/moments.jsonl) is explained by a model,
and every answer is graded by `verify`: each cited line is replayed with python-chess and must
follow a Stockfish line, every move in the prose must appear in those lines, every claim about
the board is checked, and the question must not give the answer away. No LLM judges another LLM.

    python -m coach.evals build                       # freeze the dataset from reviews/*.json
    python -m coach.evals build --user NAME --games 40   # ...plus moments from 40 recent chess.com games
    python -m coach.evals run --limit 10              # show what would run (no API call)
    python -m coach.evals run --limit 10 --yes        # run it; writes evals/results/<stamp>-<model>.{json,md}

The headline number is the first-try pass rate (1 - the hallucination rate): the share of
explanations the verifier accepts before the model sees any feedback.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .analysis import PROJECT_ROOT
from .models import CriticalMoment

EVALS_DIR = PROJECT_ROOT / "evals"
DATASET = EVALS_DIR / "moments.jsonl"
RESULTS_DIR = EVALS_DIR / "results"

# USD per million tokens (input, output), first-party API list prices as of 2026-10. Used only to
# estimate what a run cost; a model missing here is reported without a cost.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
}

# What a verifier error says, reduced to the kind of mistake the model made.
CATEGORIES = [
    ("illegal_move", "illegal move"),
    ("invented_line", "is not an engine line"),
    ("out_of_order", "out of order"),
    ("invented_move", "which is not in any engine line"),
    ("misquoted_claim", "claim quote"),
    ("false_claim", "false claim"),
    ("unclaimed_square", "no claim covers"),
    ("leaked_answer", "gives away the best move"),
    ("no_output", "model refused"),
    ("no_output", "no parsed output"),
]


def classify(error: str) -> str:
    return next((name for name, marker in CATEGORIES if marker in error), "other")


# ---------- the dataset ----------

def _saved_reviews(reviews_dir: Path):
    for path in sorted(reviews_dir.glob("*.json")):
        try:
            review = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(review, dict) and "moments" in review and "player_color" in review:
            yield review


def analysed_games(username: str, count: int, *, depth: int = 14):
    """Recent chess.com games of the player, analysed here with Stockfish, as review-like dicts.
    Inaccuracies count too, so the set is not only blunders."""
    import io

    import chess
    import chess.engine
    import chess.pgn

    from .analysis import analyze_game, find_stockfish
    from .chesscom import ChessComClient
    from .moments import find_critical_moments
    from .review import _rating, parse_time_control, player_color

    games = [g for g in ChessComClient().recent_games(username, months=6) if g.get("pgn")][:count]
    with chess.engine.SimpleEngine.popen_uci(find_stockfish()) as engine:
        for i, g in enumerate(games, 1):
            game = chess.pgn.read_game(io.StringIO(g["pgn"]))
            if game is None:
                continue
            try:
                color = player_color(game, username)
            except ValueError:
                continue
            tc = game.headers.get("TimeControl")
            plies = analyze_game(game, engine, depth=depth)
            moments = find_critical_moments(plies, color, limit=4, min_severity="inaccuracy",
                                            base_time_s=parse_time_control(tc))
            print(f"  game {i}/{len(games)}: {len(moments)} moments", file=sys.stderr)
            yield {"player_color": "white" if color == chess.WHITE else "black", "player_rating": _rating(game, color),
                   "time_control": tc, "moments": [asdict(m) for m in moments]}


def build_dataset(reviews_dir: Path, out: Path | None = None, *, games=()) -> int:
    """Every critical moment from the saved reviews (and any analysed games), once each (the same game
    is saved per language), with what the prompt needs about the player and nothing else: no names,
    no game links."""
    items: dict[str, dict] = {}
    for review in [*_saved_reviews(reviews_dir), *games]:
        for m in review["moments"]:
            key = f'{m["fen_before"]}|{m["played"]}'
            if key in items or not m.get("best_line"):
                continue
            items[key] = {
                "id": f"m{len(items) + 1:03d}",
                "player_color": review["player_color"],
                "player_rating": review.get("player_rating"),
                "time_control": review.get("time_control"),
                "moment": {f.name: m[f.name] for f in fields(CriticalMoment) if f.name in m},
            }
    out = out or DATASET
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items.values()), encoding="utf-8")
    return len(items)


def load_dataset(path: Path | None = None) -> list[dict]:
    path = path or DATASET
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def select(items: list[dict], limit: int) -> list[dict]:
    """A small run still covers every kind of moment: take one from each (severity, phase) group in
    turn, in the dataset's order. Deterministic, so two runs with the same limit see the same moments."""
    groups: dict[tuple, list[dict]] = {}
    for item in items:
        m = item["moment"]
        groups.setdefault((m.get("severity"), m.get("phase")), []).append(item)
    queues = [list(g) for g in groups.values()]
    picked: list[dict] = []
    while len(picked) < limit and any(queues):
        for q in queues:
            if q and len(picked) < limit:
                picked.append(q.pop(0))
    return picked


def to_moment(item: dict) -> CriticalMoment:
    return CriticalMoment(**item["moment"])


# ---------- running ----------

def run(
    items: list[dict],
    explain: Callable[..., object],
    *,
    model: str,
    language: str = "English",
    workers: int = 4,
) -> list[dict]:
    """Explain and grade every item. `explain` has explain_moment's signature without the client."""

    def one(item: dict) -> dict:
        started = time.perf_counter()
        e = explain(
            to_moment(item),
            player_color=item["player_color"],
            player_rating=item.get("player_rating"),
            time_control=item.get("time_control"),
            language=language,
            model=model,
        )
        m = item["moment"]
        return {
            "id": item["id"],
            "severity": m.get("severity"),
            "phase": m.get("phase"),
            "verified": e.verified,
            "first_try_ok": e.verified and e.attempts == 1,
            "attempts": e.attempts,
            "first_try_errors": e.first_try_errors,
            "first_try_categories": sorted({classify(x) for x in e.first_try_errors}),
            "errors": e.errors,
            "input_tokens": e.input_tokens,
            "output_tokens": e.output_tokens,
            "seconds": round(time.perf_counter() - started, 2),
            "explanation": e.explanation,
        }

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(one, items))


# ---------- the numbers ----------

def _rate(rows: list[dict], key: str) -> float | None:
    return round(sum(1 for r in rows if r[key]) / len(rows), 3) if rows else None


def _by(results: list[dict], field_name: str) -> dict:
    groups: dict[str, list[dict]] = {}
    for r in results:
        groups.setdefault(r.get(field_name) or "unknown", []).append(r)
    return {k: {"n": len(v), "first_try_pass": _rate(v, "first_try_ok"), "final_pass": _rate(v, "verified")}
            for k, v in sorted(groups.items())}


def summarize(results: list[dict], model: str) -> dict:
    n = len(results)
    tokens_in = sum(r["input_tokens"] for r in results)
    tokens_out = sum(r["output_tokens"] for r in results)
    price = PRICES.get(model)
    seconds = sorted(r["seconds"] for r in results)
    return {
        "model": model,
        "n": n,
        "first_try_pass": _rate(results, "first_try_ok"),
        "hallucination_rate": round(1 - _rate(results, "first_try_ok"), 3) if n else None,
        "final_pass": _rate(results, "verified"),
        "mean_attempts": round(statistics.mean(r["attempts"] for r in results), 2) if n else None,
        # How many explanations had each kind of error on the first try (one count per explanation).
        "first_try_errors": dict(Counter(c for r in results for c in r["first_try_categories"]).most_common()),
        "by_severity": _by(results, "severity"),
        "by_phase": _by(results, "phase"),
        "tokens": {"input": tokens_in, "output": tokens_out},
        "cost_usd": round((tokens_in * price[0] + tokens_out * price[1]) / 1e6, 4) if price else None,
        "seconds": {"p50": seconds[n // 2], "p95": seconds[min(n - 1, int(n * 0.95))]} if n else None,
    }


def report_md(s: dict) -> str:
    pct = lambda x: "-" if x is None else f"{x:.0%}"  # noqa: E731
    rows = "\n".join(f"| {k} | {v['n']} | {pct(v['first_try_pass'])} | {pct(v['final_pass'])} |"
                     for group in ("by_severity", "by_phase") for k, v in s[group].items())
    errors = "\n".join(f"| {k} | {v} |" for k, v in s["first_try_errors"].items()) or "| (none) | 0 |"
    cost = "-" if s["cost_usd"] is None else f"${s['cost_usd']:.4f}"
    return f"""# Explanation eval: {s['model']}

| | |
|---|---|
| Moments | {s['n']} |
| **First-try pass** (verified before any feedback) | **{pct(s['first_try_pass'])}** |
| Hallucination rate (1 - first-try pass) | {pct(s['hallucination_rate'])} |
| Pass after one retry with the verifier's errors | {pct(s['final_pass'])} |
| Mean attempts | {s['mean_attempts']} |
| Tokens in / out | {s['tokens']['input']:,} / {s['tokens']['output']:,} |
| Estimated cost | {cost} |
| Latency p50 / p95 (s) | {s['seconds']['p50'] if s['seconds'] else '-'} / {s['seconds']['p95'] if s['seconds'] else '-'} |

## First-try errors, by kind (explanations affected)

| Kind | Count |
|---|---|
{errors}

## By severity and phase

| Group | n | First-try pass | Final pass |
|---|---|---|---|
{rows}
"""


# ---------- command line ----------

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m coach.evals", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="freeze the dataset from the saved reviews")
    b.add_argument("--reviews", type=Path, default=PROJECT_ROOT / "reviews")
    b.add_argument("--user", help="also analyse this chess.com player's recent games (local Stockfish, free)")
    b.add_argument("--games", type=int, default=30)
    r = sub.add_parser("run", help="explain and grade the dataset")
    r.add_argument("--model", default=None, help="defaults to COACH_MODEL or explain.DEFAULT_MODEL")
    r.add_argument("--limit", type=int, default=10, help="how many moments (default 10)")
    r.add_argument("--language", default="English")
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--yes", action="store_true", help="actually call the API (it costs money)")
    args = parser.parse_args(argv)

    if args.cmd == "build":
        games = analysed_games(args.user, args.games) if args.user else ()
        n = build_dataset(args.reviews, games=games)
        rows = load_dataset()
        print(f"wrote {n} moments to {DATASET}")
        for key in ("severity", "phase"):
            print(f"  by {key}:", dict(Counter(r["moment"].get(key) for r in rows).most_common()))
        return

    import os

    from .explain import DEFAULT_MODEL

    model = args.model or os.environ.get("COACH_MODEL") or DEFAULT_MODEL
    if not DATASET.exists():
        sys.exit(f"no dataset at {DATASET}; run `python -m coach.evals build` first")
    items = select(load_dataset(), args.limit)
    if not args.yes:
        print(f"would explain {len(items)} moments with {model} in {args.language} "
              f"(up to 2 calls each). Add --yes to run it; it uses your API key and costs money.")
        return

    import anthropic
    from dotenv import load_dotenv

    from .explain import explain_moment

    load_dotenv(PROJECT_ROOT / ".env")
    client = anthropic.Anthropic()
    results = run(items, lambda m, **kw: explain_moment(client, m, **kw),
                  model=model, language=args.language, workers=args.workers)
    summary = summarize(results, model)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = RESULTS_DIR / f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{model}"
    stem.with_suffix(".json").write_text(json.dumps({"summary": summary, "results": results}, indent=2,
                                                     ensure_ascii=False), encoding="utf-8")
    stem.with_suffix(".md").write_text(report_md(summary), encoding="utf-8")
    print(report_md(summary))
    print(f"saved {stem}.json and .md")


if __name__ == "__main__":
    main()
