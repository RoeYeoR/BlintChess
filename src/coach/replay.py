"""The post-game replay, built entirely from engine facts and templates.

No language model: every sentence is a template filled with facts that were
computed (the move, the pieces it attacks, the win chance), so it costs
nothing, is ready as soon as Stockfish finishes, and cannot say something
the board does not show.

The replay tells one story: the moment that decided the game, what the
opponent could do right after it (the "X-ray"), whether that stayed on the
board for several moves, a chance to find the punishing move yourself, the
better move, and one thing that went well.
"""

from __future__ import annotations

import chess

from . import i18n
from .clock import move_line
from .analysis import Engine
from .lessons import _losing, _newly_hanging, _targets, mated_after, pattern_of, trapped_after
from .models import GameReview, Highlight, Ply
from .hints import fact_hint
from .motifs import MoveIdea, _Probe, describe_move, moment_kind
from .why import explain
from .strategy import big_picture

REPLAY_VERSION = 8  # bump when the replay's shape changes; older saved reviews are rebuilt
OPEN_AGAIN_LOOKAHEAD = 3  # player moves after the mistake to check whether the refutation stayed open


def _pct(p: float) -> str:
    return f"{round(p * 100)}%"


def _move_ref(board: chess.Board, san: str) -> dict:
    move = board.parse_san(san)
    return {"san": san, "from": chess.square_name(move.from_square), "to": chess.square_name(move.to_square)}


def _label(index: int, color: chess.Color) -> str:
    number = (index + 1) // 2
    return f"{number}." if color == chess.WHITE else f"{number}..."


def _end_text(review: GameReview, termination: str, L: i18n.Lang) -> str:
    you_won = review.result in ("1-0", "0-1") and (review.result == "1-0") == (review.player_color == "white")
    t = termination.lower()
    if review.result == "1/2-1/2":
        return L.t("end.draw")
    how = next((L.t(f"how.{k}") for k in ("checkmate", "time", "resignation", "abandon") if k in t), "")
    return L.t("end.won" if you_won else "end.lost", how=how).strip()


def _forcing(board: chess.Board) -> list[dict]:
    """Every capture and check for the side to move: the "X-ray"."""
    out = []
    for m in board.legal_moves:
        if board.is_capture(m) or board.gives_check(m):
            out.append({"san": board.san(m), "from": chess.square_name(m.from_square), "to": chess.square_name(m.to_square)})
    return out


def _open_again(plies: list[Ply], index: int, killer_uci: str, color: chess.Color) -> list[int]:
    """Later player moves after which the same punishing move was still the engine's choice."""
    found, seen = [], 0
    for p in plies[index + 1 :]:
        if p.color != color:
            continue
        seen += 1
        if seen > OPEN_AGAIN_LOOKAHEAD or not p.after.best_line:
            break
        board = chess.Board(p.fen_before)
        board.push_san(p.san)
        try:
            reply = board.parse_san(p.after.best_line[0])
        except ValueError:
            break
        if reply.uci() != killer_uci:
            break
        found.append(p.index)
    return found


def _decisive(review: GameReview, plies: list[Ply], probe: _Probe | None = None, L: i18n.Lang = i18n.DEFAULT,
              think: dict[int, float] | None = None) -> dict | None:
    if not review.moments:
        return None
    color = chess.WHITE if review.player_color == "white" else chess.BLACK
    m = max(review.moments, key=lambda m: m.drop)
    ply = next(p for p in plies if p.index == m.ply)
    before = chess.Board(m.fen_before)
    played = before.parse_san(m.played)
    after = before.copy(stack=False)
    after.push(played)
    if not m.refutation:
        return None
    killer = after.parse_san(m.refutation[0])
    targets = _targets(after, killer)
    captured = after.piece_at(killer.to_square) if after.is_capture(killer) else None
    killer_board = after.copy(stack=False)
    killer_board.push(killer)
    pattern = pattern_of(after, killer, mated_after(ply, color))

    n = (m.ply + 1) // 2
    k_san, p_san = m.refutation[0], m.played
    moved_hit = played.to_square in targets or killer.to_square == played.to_square
    kind_of = lambda sq: killer_board.piece_at(sq).piece_type  # noqa: E731

    if pattern == "mate":
        title = L.t("x.mate.title", k=k_san)
        text = L.t("x.mate.text", p=p_san)
    elif pattern == "fork":
        title = L.t("x.fork.title", k=k_san, n=len(targets))
        lead = L.t("x.fork.lead", captured=L.piece(captured.piece_type), captured_the=L.the(captured.piece_type)) if captured else ""
        attacker = kind_of(killer.to_square)
        text = L.t("x.fork.text", attacker=L.piece(attacker), attacker_the=L.the(attacker), lead=lead,
                   names=L.join([L.piece(kind_of(s)) for s in targets]), names_the=L.join([L.the(kind_of(s)) for s in targets]))
    elif pattern == "hanging":
        pt = captured.piece_type
        title = L.t("x.hanging.title", k=k_san, captured=L.piece(pt), captured_the=L.the(pt))
        text = L.t("x.hanging.text", fem=L.is_fem(pt), captured=L.piece(pt), captured_the=L.the(pt), sq=chess.square_name(killer.to_square))
    elif pattern == "check":
        title = L.t("x.check.title", k=k_san)
        text = L.t("x.check.text")
    elif pattern == "quiet":
        exposed = _newly_hanging(after, killer)
        # A quiet move: what matters is what it leaves attacked and undefended.
        names = [L.t("your_on", the=L.the(kind_of(s)), piece=L.piece(kind_of(s)), sq=chess.square_name(s)) for s in exposed]
        title = L.t("x.quiet.title", k=k_san)
        if len(exposed) > 1:
            state = L.t("x.quiet.state.many")
        elif kind_of(exposed[0]) == chess.QUEEN:
            state = L.t("x.quiet.state.queen")
        else:
            state = L.t("x.quiet.state.one")
        text = L.t("x.quiet.text", k=k_san, names=L.join(names), state=state)
    elif pattern == "trapped":
        sq = trapped_after(after, killer)[0]
        title = L.t("x.trapped.title", k=k_san)
        text = L.t("x.trapped.text", fem=L.is_fem(kind_of(sq)), k=k_san,
                   piece=L.t("your_on", the=L.the(kind_of(sq)), piece=L.piece(kind_of(sq)), sq=chess.square_name(sq)))
    elif pattern == "threat":
        sq = next(s for s in targets if kind_of(s) != chess.KING and _losing(killer_board, s))
        title = L.t("x.threat.title", k=k_san, target=L.piece(kind_of(sq)), target_the=L.the(kind_of(sq)))
        text = L.t("x.threat.text", fem=L.is_fem(kind_of(sq)), k=k_san,
                   piece=L.t("your_on", the=L.the(kind_of(sq)), piece=L.piece(kind_of(sq)), sq=chess.square_name(sq)))
    elif pattern == "pawn":
        title = L.t("x.pawn.title", k=k_san)
        text = L.t("x.pawn.text", sq=chess.square_name(killer.to_square))
    else:
        title = L.t("x.other.title", k=k_san)
        text = L.t("x.other.text")
    if pattern in ("fork", "hanging"):
        if moved_hit:
            moved = before.piece_at(played.from_square).piece_type
            text += L.t("x.moved_hit", moved=L.piece(moved), moved_the=L.the(moved))
        text += "."
    text += L.t("x.drop", a=_pct(m.win_prob_before), b=_pct(m.win_prob_after))

    balance = L.t("balance.equal" if 0.35 <= m.win_prob_before <= 0.65 else (
        "balance.better" if m.win_prob_before > 0.65 else "balance.worse"))
    clock = L.t("clock", s=int(m.clock_left_s)) if m.clock_left_s is not None else ""
    again = _open_again(plies, plies.index(ply), killer.uci(), color)

    known = ("fork", "hanging", "check", "mate", "quiet", "trapped", "threat", "pawn")
    takeaway = L.t(f"take.{pattern if pattern in known else 'other'}")

    best = m.best

    # Named ideas and the kind of moment, when an engine is available.
    kind, best_idea, killer_idea, played_idea = "allowed", None, None, None
    if probe is not None:
        kind = moment_kind(m.fen_before, p_san, probe)
        prev = plies[plies.index(ply) - 1] if plies.index(ply) > 0 else None
        prev_capture = None
        if prev is not None:
            pb = chess.Board(prev.fen_before)
            pm = pb.parse_san(prev.san)
            prev_capture = pm.to_square if pb.is_capture(pm) else None
        if best:
            best_idea = describe_move(before, best, probe, pv=m.best_line, last_capture_square=prev_capture, lang=L)
        killer_idea = describe_move(
            after, k_san, probe, pv=m.refutation,
            last_capture_square=played.to_square if before.is_capture(played) else None, lang=L,
        )
        played_idea = describe_move(before, p_san, probe, last_capture_square=prev_capture, lang=L)
    if best_idea is None:
        kind = "allowed"  # without the better move there is nothing to find on our side
    # Where the better move pays off, a few moves into the engine's line.
    best_later = explain(m.fen_before, best, probe, L)["later"] if probe is not None and best else None
    later = f" {best_later}" if best_later else ""

    if kind == "missed":
        best_board = before.copy(stack=False)
        best_board.push_san(best)
        best_targets = sorted(_targets(before, before.parse_san(best)))
        exercise = {
            "ply": m.ply - 1,
            "answer": _move_ref(before, best),
            "answer_placement": best_board.board_fen(),
            "targets": [chess.square_name(s) for s in best_targets],
            "motifs": best_idea.names,
            "prompt": L.t("ex.missed"),
            "hint": fact_hint(before, best, L),
            "solved": L.t("ex.solved", text=best_idea.text) + later,
        }
        takeaway = _mine_takeaway(best_idea, L)
    else:
        exercise = {
            "ply": m.ply,
            "answer": {"san": k_san, "from": chess.square_name(killer.from_square), "to": chess.square_name(killer.to_square)},
            "answer_placement": killer_board.board_fen(),
            "targets": [chess.square_name(s) for s in targets],
            "motifs": killer_idea.names if killer_idea else [],
            "prompt": L.t("ex.try", p=p_san),
            "hint": fact_hint(after, k_san, L),
            "solved": L.t("ex.solved", text=killer_idea.text if killer_idea else f"{k_san}."),
        }

    return {
        "kind": kind,
        "big_picture": big_picture(m.fen_before, color, m.best_line, m.phase, lang=L),
        "exercise": exercise,
        "best_idea": best_idea.to_dict() if best_idea else None,
        "killer_idea": killer_idea.to_dict() if killer_idea else None,
        "played_idea": played_idea.to_dict() if played_idea else None,
        "ply": m.ply,
        "move_number": n,
        "move_label": m.move_label,
        "show_ply": m.ply - 1,
        "fen_before": m.fen_before,  # the full position, to play the moment again (rematch.py)
        "played": _move_ref(before, p_san),
        "killer": {"san": k_san, "from": chess.square_name(killer.from_square), "to": chess.square_name(killer.to_square)},
        "killer_placement": killer_board.board_fen(),
        "targets": [chess.square_name(s) for s in targets],
        "forcing": [f for f in _forcing(after) if f["san"] != k_san],
        "best": _move_ref(before, best) if best else None,
        "wp_before": m.win_prob_before,
        "wp_after": m.win_prob_after,
        "clock_s": m.clock_left_s,
        "open_again": again,
        "pattern": pattern,
        "texts": {
            "headline": L.t("t.headline", n=n),
            "freeze": L.t("t.freeze", n=n, balance=balance, pct=_pct(m.win_prob_before), clock=clock),
            "about_to": L.t("t.about_to", label=m.move_label, p=p_san),
            "xray_intro": L.t("t.xray_intro" if pattern != "quiet" else "t.xray_intro_quiet", p=p_san),
            "xray_title": title,
            "xray": text,
            "again": L.n("t.again", len(again), k=k_san) if again else "",
            "try": L.t("ex.try", p=p_san),
            "hint": exercise["hint"],
            "solved": L.t("t.solved", k=k_san, p=p_san),
            "better": (
                (best_idea.text + later + " " if best_idea else L.t("t.engine_move", best=best))
                + L.t("t.better_after", pct=_pct(m.win_prob_before))
                if best else ""
            ),
            "played": L.t("t.played", text=played_idea.text if played_idea else p_san + ".",
                          a=_pct(m.win_prob_before), b=_pct(m.win_prob_after)),
            "takeaway": takeaway,
            "clock": move_line((think or {}).get(m.ply), review.clock, L),
        },
        "think_s": (think or {}).get(m.ply),
    }


def _mine_takeaway(idea: MoveIdea, L: i18n.Lang = i18n.DEFAULT) -> str:
    forcing = set(idea.motifs) & {"check", "capture", "fork", "mate"}
    return L.t("take.mine_forcing" if forcing else "take.mine_quiet")


def _praise(h: Highlight, L: i18n.Lang = i18n.DEFAULT) -> dict:
    board = chess.Board(h.fen_before)
    move = f"{h.move_label}{h.played}"
    if h.kind == "punished":
        text = L.t("praise.punished.text", move=move, pct=_pct(h.win_prob_after))
        title = L.t("praise.punished.title")
    else:
        alt = L.t("praise.only.alt", alt=h.alternative) if h.alternative else ""
        text = L.t("praise.only.text", move=move, alt=alt)
        title = L.t("praise.only.title")
    return {"ply": h.ply, "show_ply": h.ply, "played": _move_ref(board, h.played), "title": title, "text": text}


def build_replay(review: GameReview, plies: list[Ply], termination: str = "", engine: Engine | None = None,
                 lang: i18n.Lang = i18n.DEFAULT, think: dict[int, float] | None = None) -> dict:
    L = lang
    you_won = review.result in ("1-0", "0-1") and (review.result == "1-0") == (review.player_color == "white")
    decisive = _decisive(review, plies, _Probe(engine, depth=14) if engine is not None else None, L, think)
    praise = [_praise(h, L) for h in review.highlights[:1]]
    if decisive is None:
        intro = L.t("intro.clean")
    elif you_won:
        intro = L.t("intro.won")
    else:
        intro = L.t("intro.lost")
    return {
        "version": REPLAY_VERSION,
        "lang": L.code,
        "rtl": L.rtl,
        "outcome": "draw" if review.result == "1/2-1/2" else "win" if you_won else "loss",
        "end_text": _end_text(review, termination, L),
        "intro": intro,
        "final_ply": len(review.sans),
        "decisive": decisive,
        "praise": praise,
    }
