"""Transfer: the same pattern in a position the player has never seen.

A drill from the player's own game can be answered from memory ("I remember this one"). Seeing the
same shape somewhere else is the real test of the eye. The positions come from the Lichess puzzle
database (CC0, database.lichess.org): each puzzle starts with a mistake and the move that punishes
it, which is exactly what a flash drill shows.

`build_index` reads the database once, classifies puzzles with the same classifier the player's
mistakes go through (patterns.classify), and keeps a few dozen per pattern in a small JSON file that
ships with the code. `pick` hands a drill one of them.

    python -m coach.transfer data/lichess/lichess_db_puzzle.csv.zst
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterator

import chess
import chess.engine

from .patterns import _move, classify, danger

INDEX = Path(__file__).parent / "data" / "transfer.json"
DRILLABLE = {"pawn", "knight", "bishop", "rook", "queen", "mate", "promotion"}


def rows(path: Path) -> Iterator[dict]:
    """The puzzles, streamed out of the .csv.zst (or a plain .csv)."""
    if path.suffix != ".zst":
        with path.open(encoding="utf-8", newline="") as f:
            yield from csv.DictReader(f)
        return
    try:
        import zstandard  # optional
        with path.open("rb") as raw:
            yield from csv.DictReader(io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(raw), encoding="utf-8"))
        return
    except ImportError:
        pass
    exe = shutil.which("zstd")
    if not exe:
        raise RuntimeError("needs the zstd command or `pip install zstandard`")
    proc = subprocess.Popen([exe, "-dc", str(path)], stdout=subprocess.PIPE)
    try:
        yield from csv.DictReader(io.TextIOWrapper(proc.stdout, encoding="utf-8"))
    finally:
        proc.kill()


def candidate(row: dict, lo: int = 600, hi: int = 1900) -> bool:
    """A clear, well-tested puzzle near club level."""
    try:
        return lo <= int(row["Rating"]) <= hi and int(row["Popularity"]) >= 85 and int(row["NbPlays"]) >= 300
    except (KeyError, ValueError):
        return False


def drill(row: dict, engine: chess.engine.SimpleEngine) -> dict | None:
    """One puzzle as a flash drill: the position after the mistake, the punishing move, the pattern
    and what was in danger. None when it doesn't make a drill."""
    moves = row["Moves"].split()
    if len(moves) < 2:
        return None
    board = chess.Board(row["FEN"])
    board.push_uci(moves[0])  # the mistake; the player is the side that made it
    killer = chess.Move.from_uci(moves[1])
    if killer not in board.legal_moves:
        return None
    c = classify(board, killer, engine)
    if c["won"] not in DRILLABLE:
        return None
    hit = danger(board, killer, c)
    if not hit:
        return None
    return {"id": row["PuzzleId"], "fen": board.fen(), "killer": _move(board, killer), "danger": hit,
            "pattern": f"{c['motif']}:{c['won']}", "rating": int(row["Rating"]),
            "orientation": "white" if board.turn == chess.BLACK else "black"}


def build_index(path: Path, engine: chess.engine.SimpleEngine, per_pattern: int = 24, every: int = 40,
                limit: int = 6000, out: Path = INDEX) -> dict:
    """Up to `per_pattern` puzzles for each pattern, from every `every`-th candidate (spread across the
    database), classifying at most `limit` of them."""
    index: dict[str, list[dict]] = {}
    seen = tried = 0
    for row in rows(path):
        if not candidate(row):
            continue
        seen += 1
        if seen % every:
            continue
        tried += 1
        try:
            d = drill(row, engine)
        except (ValueError, chess.engine.EngineError):
            d = None
        if d and len(index.setdefault(d["pattern"], [])) < per_pattern:
            index[d["pattern"]].append(d)
        if tried % 250 == 0:
            print(f"{tried} classified, {sum(map(len, index.values()))} kept in {len(index)} patterns", flush=True)
        if tried >= limit:
            break
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    return index


_cache: dict | None = None


def load_index(path: Path = INDEX) -> dict:
    global _cache
    if _cache is None or path != INDEX:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if path != INDEX:
            return data
        _cache = data
    return _cache


def pick(pattern: str, turn: int, index: dict | None = None) -> dict | None:
    """A puzzle of `pattern` for the `turn`-th time the player meets it: a different one each time."""
    pool = (index if index is not None else load_index()).get(pattern) or []
    return pool[turn % len(pool)] if pool else None


if __name__ == "__main__":  # python -m coach.transfer <lichess_db_puzzle.csv.zst> [limit]
    from .analysis import find_stockfish

    with chess.engine.SimpleEngine.popen_uci(find_stockfish()) as eng:
        idx = build_index(Path(sys.argv[1]), eng, limit=int(sys.argv[2]) if len(sys.argv) > 2 else 6000)
    print(json.dumps({k: len(v) for k, v in sorted(idx.items())}, indent=1))
