"""Does training transfer to real games? Mistakes per opportunity, trained patterns against untrained.

Counting how often a pattern costs the player says little: fewer mistakes may just mean fewer
chances to make them. So every move of the player's is scanned for the patterns they *could* have
fallen into there (a legal move that loses at least 1.5 pawns to a punishing reply of that pattern):
each is an opportunity. If the move played fell into one, that is a miss; otherwise all were avoided.

`transfer` then splits each pattern's opportunities at the day the player first drilled it, and
compares the miss rate before and after, next to the same numbers for patterns never drilled (a
control: if everything got better, training isn't why). With few opportunities it says so instead of
drawing a line through noise.
"""

from __future__ import annotations

import chess
import chess.engine

from .patterns import classify

SCAN_VERSION = 1
DRILLABLE = {"pawn", "knight", "bishop", "rook", "queen", "mate", "promotion"}
DAY = 86400
ENOUGH = 10  # opportunities needed on each side of the split before anything is concluded


def _cp(info: dict, pov: chess.Color) -> int:
    return info["score"].pov(pov).score(mate_score=10000)


def traps(board: chess.Board, engine: chess.engine.SimpleEngine, played: chess.Move | None = None, depth: int = 8,
          drop: int = 150, looks_fine: int = 60, most: int = 6) -> dict[str, str]:
    """The traps here: moves that look fine at a glance (within `looks_fine` of the best in a 2-ply
    search) but lose at least `drop` centipawns to a punishing reply, as {move uci: pattern of the
    reply}, for up to `most` of them. Hanging the queen to a pawn is not a trap; any glance sees it.
    The move `played`, when it lost that much, is always classified, plausible or not."""
    me = board.turn
    n = board.legal_moves.count()
    glance = {i["pv"][0]: _cp(i, me) for i in engine.analyse(board, chess.engine.Limit(depth=2), multipv=n) if i.get("pv")}
    deep = [(i["pv"], _cp(i, me)) for i in engine.analyse(board, chess.engine.Limit(depth=depth), multipv=n) if i.get("pv")]
    if not deep or not glance:
        return {}
    best, top = max(s for _, s in deep), max(glance.values())
    out: dict[str, str] = {}
    for pv, s in sorted(deep, key=lambda x: x[1]):
        if best - s < drop:
            break
        plausible = top - glance.get(pv[0], -10000) <= looks_fine
        if len(pv) < 2 or not (plausible and len(out) < most or pv[0] == played):
            continue
        after = board.copy(stack=False)
        after.push(pv[0])
        if pv[1] not in after.legal_moves:
            continue
        c = classify(after, pv[1], engine)
        if c["won"] in DRILLABLE:
            out[pv[0].uci()] = f"{c['motif']}:{c['won']}"
    return out


def scan_game(sans: list[str], color: str, engine: chess.engine.SimpleEngine, skip: int = 8,
              known: dict[int, str] | None = None, **kw) -> list[dict]:
    """Every move of the player's after the opening: the patterns they could have fallen into, and
    the one they did (or None). `known` gives the pattern of mistakes already analysed for the atlas
    ({ply: pattern}), so a mistake counts as the same pattern everywhere."""
    known = known or {}
    player = chess.WHITE if color == "white" else chess.BLACK
    board = chess.Board()
    out = []
    for ply, san in enumerate(sans, start=1):
        try:
            move = board.parse_san(san)
        except ValueError:
            break
        if board.turn == player and ply > skip and not board.is_check():
            t = traps(board, engine, played=move, **kw)
            fell = known.get(ply) or t.get(move.uci())
            if fell:
                t[move.uci()] = fell
            if t:
                out.append({"ply": ply, "could": sorted(set(t.values())), "fell": fell})
        board.push(move)
    return out


def tally(scans: dict, records: list[dict], first_drill: dict[str, float]) -> dict[str, dict]:
    """Per pattern: opportunities and misses before and after the day it was first drilled (all of
    them count as "before" for a pattern never drilled)."""
    when = {r["game_id"]: r.get("end_time") or 0 for r in records}
    out: dict[str, dict] = {}
    for gid, scan in scans.items():
        if gid not in when:
            continue
        for pos in scan.get("plies", []):
            for p in pos["could"] if pos["fell"] is None else sorted({*pos["could"], pos["fell"]}):
                side = "after" if p in first_drill and when[gid] > first_drill[p] else "before"
                row = out.setdefault(p, {"before": [0, 0], "after": [0, 0]})
                row[side][0] += 1
                if pos["fell"] == p:
                    row[side][1] += 1
    return out


def _rate(n_miss: list[int]) -> float | None:
    n, miss = n_miss
    return round(miss / n, 2) if n else None


def verdict(row: dict) -> str:
    """"better" / "same" / "worse" when both sides have enough opportunities; else "early"."""
    (nb, mb), (na, ma) = row["before"], row["after"]
    if nb < ENOUGH or na < ENOUGH:
        return "early"
    rb, ra = mb / nb, ma / na
    return "better" if ra < rb - 0.1 else "worse" if ra > rb + 0.1 else "same"


def transfer(scans: dict, records: list[dict], answers: list[dict], analyses: dict) -> dict:
    """The whole picture: each pattern's miss rate before and after it was drilled, and the same for
    the patterns that weren't (split at the first drill of anything), as the control."""
    first: dict[str, float] = {}
    for a in answers:
        p = (analyses.get(a["id"]) or {}).get("pattern")
        if p and (p not in first or a["at"] < first[p]):
            first[p] = a["at"]
    rows = tally(scans, records, first)
    start = min(first.values()) if first else None
    control = tally(scans, records, {p: start for p in rows if p not in first}) if start is not None else {}

    def pooled(src: dict, keys) -> dict:
        b = [sum(src[k]["before"][i] for k in keys) for i in (0, 1)]
        a = [sum(src[k]["after"][i] for k in keys) for i in (0, 1)]
        return {"before": b, "after": a}

    trained = [p for p in rows if p in first]
    untrained = [p for p in control if p not in first]
    patterns = {p: {**r, "trained": p in first, "rate_before": _rate(r["before"]), "rate_after": _rate(r["after"]),
                    "verdict": verdict(r) if p in first else None} for p, r in rows.items()}
    summary = None
    if trained:
        t, c = pooled(rows, trained), pooled(control, untrained) if untrained else None
        summary = {"trained": {**t, "rate_before": _rate(t["before"]), "rate_after": _rate(t["after"]), "verdict": verdict(t)},
                   "control": {**c, "rate_before": _rate(c["before"]), "rate_after": _rate(c["after"]), "verdict": verdict(c)} if c else None}
    return {"games": len([g for g in scans if g in {r["game_id"] for r in records}]), "patterns": patterns, "summary": summary}
