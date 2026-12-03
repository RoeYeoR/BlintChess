"""What a player's games say about them: the tactics they find, the ones they miss, the ones they let the
opponent have, and the rest a coach reads from many games (how they convert, defend, open, use the clock).

Per game (`scan`, `game_facts`), from the engine's evaluation of every move, no extra engine work:

    a chance       a position where one move stands out: the best move keeps the game (or wins it) and the
                   engine's second choice is clearly worse. "attack" when the best move wins (the side's
                   win chance with it at least 70%), "defense" when it only holds (30 to 70%).
    found          the move played kept what the best move kept (within 5%).
    allowed        a chance the opponent got right after one of the player's own mistakes.

Each chance carries the themes of the winning line (themes.py), so across games every theme has a count:
chances the player had, how many they found, how many they handed the opponent.

Across games (`infer`): strengths and weaknesses by theme (a rate with a prior, so 1 of 1 is not 100%),
how often a won position is won, how often a lost one is saved, which phase costs most, which openings
score, and how the clock changes the picture.
"""

from __future__ import annotations

import chess

from .models import Ply
from .tags import game_phase, time_trouble_threshold
from .themes import THEMES, detect
from .winprob import win_prob

UNIQUE_GAP = 0.15  # the engine's second choice is at least this much worse: one move stands out
WINNING = 0.70  # with the best move, at least this win chance: an attack to find
HOLDING = 0.30  # from here to WINNING: a defence to find
KEPT = 0.05  # the move played lost no more than this against the best: found
MISTAKE = 0.10  # a move that gave away at least this much (for "allowed")
_BROAD = ("endgame_tactic", "defense")
PRIOR = 2  # a theme's rate starts as if it had this many chances at the player's own overall rate
MIN_CHANCES = 3  # a theme is called a strength or a weakness only with at least this many chances


def _pov(ev, color: chess.Color) -> tuple[int | None, int | None]:
    sign = 1 if color == chess.WHITE else -1
    return (None if ev.cp is None else sign * ev.cp), (None if ev.mate is None else sign * ev.mate)


def scan(plies: list[Ply], color: chess.Color, extra=None) -> list[dict]:
    """Every chance in one game, for both sides. `extra(board, san)` may add engine motifs for the best
    move (zugzwang, in-between move)."""
    out = []
    for i, p in enumerate(plies):
        alt = p.before.alternative()
        if alt is None or not p.before.best_line:
            continue
        side = p.color
        best, second = win_prob(p.before, side), win_prob(alt, side)
        if best - second < UNIQUE_GAP or best < HOLDING:
            continue
        kind = "attack" if best >= WINNING else "defense"
        board = chess.Board(p.fen_before)
        cp, mate = _pov(p.before, side)
        line = list(p.before.best_line)
        themes = detect(board, line, mate=mate, cp=cp, extra=extra(board, line[0]) if extra else ())
        if kind == "defense" and "defense" not in themes:
            themes.append("defense")
        played = win_prob(p.after, side)
        found = p.san == line[0] or played >= best - KEPT
        row = {"ply": p.index, "who": "me" if side == color else "opp", "kind": kind, "found": found,
               "themes": themes, "phase": game_phase(board), "clock": p.clock_s}
        if side == color:  # the player's own chance: kept whole, so a missed one can be asked again as a puzzle
            row.update(fen=p.fen_before, best=line[0], line=line[:6])
        # handed over: the opponent got an attack right after one of the player's mistakes (an exact
        # defence the opponent had to find is the player's pressure, not a gift)
        if side != color and kind == "attack" and i > 0 and plies[i - 1].color == color:
            prev = plies[i - 1]
            row["allowed"] = win_prob(prev.before, color) - win_prob(prev.after, color) >= MISTAKE
        out.append(row)
    return out


def game_facts(plies: list[Ply], color: chess.Color, headers: dict | None = None) -> dict:
    """The rest of what one game says: how much each phase cost, the best and worst the game got, the
    opening, and the mistakes made with little time left."""
    loss = {"opening": [0.0, 0], "middlegame": [0.0, 0], "endgame": [0.0, 0]}
    peak, low = 0.5, 0.5
    for p in plies:
        if p.color != color:
            continue
        before, after = win_prob(p.before, color), win_prob(p.after, color)
        ph = game_phase(chess.Board(p.fen_before))
        loss[ph][0] += max(0.0, before - after)
        loss[ph][1] += 1
        peak, low = max(peak, after), min(low, after)
    h = headers or {}
    first = [p.san for p in plies[:6]]
    return {"loss": {k: [round(v[0], 3), v[1]] for k, v in loss.items()}, "peak": round(peak, 3), "low": round(low, 3),
            "eco": h.get("ECO"), "opening": (h.get("ECOUrl") or "").rsplit("/", 1)[-1] or None, "first": first}


# ---------- across games ----------

def _rate(found: int, n: int, prior: float) -> float:
    return (found + PRIOR * prior) / (n + PRIOR)


def _low_clock(row: dict, rec: dict) -> bool:
    tc = rec.get("time_control") or ""
    try:
        base = int(tc.split("+")[0])
    except ValueError:
        return False
    return row.get("clock") is not None and row["clock"] < time_trouble_threshold(base)


def infer(records: list[dict]) -> dict | None:
    """Strengths, weaknesses and the rest, from every analysed game that has chances in it."""
    recs = [r for r in records if r.get("tactics") is not None]
    if not recs:
        return None
    rows = {t: {"theme": t, "chances": 0, "found": 0, "allowed": 0, "punished": 0, "games": set()} for t in THEMES}
    total = {"attack": [0, 0], "defense": [0, 0]}
    by_phase = {"opening": [0, 0], "middlegame": [0, 0], "endgame": [0, 0]}
    clock = {"low": [0, 0], "ok": [0, 0]}
    allowed_n = 0
    for g, r in enumerate(recs):
        for c in r["tactics"]:
            if c["who"] == "me":
                total[c["kind"]][0] += c["found"]
                total[c["kind"]][1] += 1
                by_phase[c["phase"]][0] += c["found"]
                by_phase[c["phase"]][1] += 1
                k = "low" if _low_clock(c, r) else "ok"
                clock[k][0] += c["found"]
                clock[k][1] += 1
                for t in c["themes"]:
                    rows[t]["chances"] += 1
                    rows[t]["found"] += c["found"]
                    rows[t]["games"].add(g)
            elif c.get("allowed") and c["kind"] == "attack":
                allowed_n += 1
                for t in c["themes"]:
                    rows[t]["allowed"] += 1
                    rows[t]["punished"] += c["found"]
                    rows[t]["games"].add(g)
    overall = (total["attack"][0] + total["defense"][0]) / max(1, total["attack"][1] + total["defense"][1])
    table = []
    for t, row in rows.items():
        n = row["chances"]
        table.append({**row, "games": len(row["games"]), "rate": round(_rate(row["found"], n, overall), 3) if n else None})
    # defence has its own line, and an endgame is a setting: neither is a strength or a weakness by theme
    seen = [x for x in table if x["chances"] >= MIN_CHANCES and x["theme"] not in _BROAD]
    strengths = sorted([x for x in seen if x["rate"] >= overall + 0.1], key=lambda x: (-x["rate"], -x["chances"]))[:3]
    # a weakness: found less often than the player's own average, or handed to the opponent again and again
    weak = [x for x in table if x["theme"] not in _BROAD and
            ((x["chances"] >= MIN_CHANCES and (x["rate"] <= overall - 0.1 or x["rate"] < 0.35)) or x["allowed"] >= MIN_CHANCES)]
    weaknesses = sorted(weak, key=lambda x: -_cost(x))[:3]

    # converting and saving games
    won_pos = [r for r in recs if (r.get("facts") or {}).get("peak", 0) >= 0.9]
    lost_pos = [r for r in recs if (r.get("facts") or {}).get("low", 1) <= 0.1]
    conversion = {"games": len(won_pos), "won": sum(1 for r in won_pos if r.get("outcome") == "win")}
    saves = {"games": len(lost_pos), "saved": sum(1 for r in lost_pos if r.get("outcome") != "loss")}

    # which phase costs most (average win chance given away per move)
    phase_loss = {}
    for ph in ("opening", "middlegame", "endgame"):
        s = sum((r.get("facts") or {}).get("loss", {}).get(ph, [0, 0])[0] for r in recs)
        n = sum((r.get("facts") or {}).get("loss", {}).get(ph, [0, 0])[1] for r in recs)
        phase_loss[ph] = {"per_move": round(s / n, 4) if n else None, "moves": n}

    # openings: score by the opening's name (or its first moves), as white and as black
    openings: dict[tuple, dict] = {}
    for r in recs:
        f = r.get("facts") or {}
        name = f.get("opening") or " ".join((f.get("first") or [])[:4])
        if not name:
            continue
        o = openings.setdefault((r.get("color"), name), {"color": r.get("color"), "name": name, "games": 0, "points": 0.0})
        o["games"] += 1
        o["points"] += {"win": 1, "draw": 0.5}.get(r.get("outcome"), 0)
    ops = [{**o, "score": round(o["points"] / o["games"], 2)} for o in openings.values() if o["games"] >= 3]

    return {
        "games": len(recs),
        "overall": round(overall, 3),
        "attack": {"found": total["attack"][0], "chances": total["attack"][1]},
        "defense": {"found": total["defense"][0], "chances": total["defense"][1]},
        "allowed": allowed_n,
        "phase": {k: {"found": v[0], "chances": v[1]} for k, v in by_phase.items()},
        "clock": {k: {"found": v[0], "chances": v[1]} for k, v in clock.items()},
        "themes": table,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "conversion": conversion,
        "saves": saves,
        "phase_loss": phase_loss,
        "openings": sorted(ops, key=lambda o: (-o["games"], o["name"]))[:8],
    }


def practice(schedule: dict, puzzles: list[dict]) -> dict[str, dict]:
    """How each theme goes in practice: every try on a puzzle that shows it (the puzzles' logs)."""
    out: dict[str, dict] = {}
    for p in puzzles:
        log = (schedule.get(p["id"]) or {}).get("log") or []
        for t in p.get("themes") or []:
            row = out.setdefault(t, {"right": 0, "tries": 0})
            row["tries"] += len(log)
            row["right"] += sum(1 for _, ok in log if ok)
    return out


def _cost(x: dict) -> float:
    """What a theme cost: each chance missed, each chance handed over, and half again when it was punished."""
    return (x["chances"] - x["found"]) + x["allowed"] + 0.5 * x["punished"]


def priorities(inferred: dict | None) -> list[str]:
    """The themes to practise, most needed first: what was missed most, and what was handed over most."""
    if not inferred:
        return []
    rows = [x for x in inferred["themes"] if x["theme"] not in _BROAD and (x["chances"] or x["allowed"])]
    return [x["theme"] for x in sorted(rows, key=lambda x: -_cost(x)) if _cost(x) > 0]
