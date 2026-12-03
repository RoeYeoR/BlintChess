"""The tactical themes of a winning line, by the names chess players use (chess.com's list of tactics).

`detect` reads a position and the engine's best line from it (the side to move is the one playing the
tactic) and says which themes the line shows. Every rule is read off the board along the line; nothing
is guessed and no engine is called. Two themes need an engine's eye and come in from outside
(`extra`): zugzwang and the in-between move (motifs.describe_move finds both).

The themes, and what makes the line show each one:

    mate_in_1 / mate_in_2 / mate_in_3_plus   the line mates, in that many moves
    smothered_mate     a knight mates a king walled in by its own pieces
    back_rank_mate     a rook or queen mates a king on its back rank, its pawns in front of it
    support_mate       the mating queen (or rook) stands next to the king, guarded by another piece
    basic_mate         the king that is mated has nothing else left
    mating_net         the mate takes a quiet move that closes the net, not checks alone
    attacking_f7f2     the line strikes f7 (f2) while the king is still at home on e8 (e1)
    castled_king       an attack on a castled king: checks or captures next to it, or mate
    vulnerable_king    a king without its pawn cover or out in the open, chased with checks
    fork               one piece attacks two worthwhile targets at once
    hanging_piece      a piece nobody defends is taken
    pin / skewer       a piece cannot move without exposing a more valuable one / the valuable one moves
                       and exposes the one behind it
    discovered         moving one piece uncovers an attack (or a check) by another
    double_check       two pieces give check at once
    windmill           discovered checks again and again, the same piece taking each time
    x_ray              a piece takes back through the square an enemy piece just left
    sacrifice          material is given and the line wins it back with more, or mates
    queen_sacrifice    the queen is given
    exchange_sacrifice a rook is given for a knight or bishop
    clearance          a piece moves away to open a square or a line for another
    decoy_deflection   a piece is lured to a square, or pulled away from one it guards
    overloading        one piece guards two things and cannot hold both
    removal_of_defender  the piece that guards another is taken, then the other falls
    interference       a piece steps between an enemy piece and what it guards
    desperado          a piece that is lost anyway takes something first
    trapped_piece      a piece is attacked and every square it can go to is lost too
    en_passant         the line takes en passant
    pawn_promotion     a pawn becomes a queen
    underpromotion     a pawn becomes something less than a queen, and that is the best
    perpetual_check    checks that never end: the line is a draw by checks
    stalemate          the line ends in stalemate (a way to save a lost game)
    simplification     ahead already, the line trades pieces into an easier win
    defense            the opponent threatens something and the move stops it
    endgame_tactic     any of these in an endgame
    zugzwang           the opponent would rather pass, but must move (from outside)
    zwischenzug        an in-between move before the expected recapture (from outside)
"""

from __future__ import annotations

import chess

from .tags import VALUES, game_phase, real_target

THEMES = (
    "mate_in_1", "mate_in_2", "mate_in_3_plus", "smothered_mate", "back_rank_mate", "support_mate",
    "basic_mate", "mating_net", "attacking_f7f2", "castled_king", "vulnerable_king",
    "fork", "hanging_piece", "pin", "skewer", "discovered", "double_check", "windmill", "x_ray",
    "sacrifice", "queen_sacrifice", "exchange_sacrifice", "clearance", "decoy_deflection", "overloading",
    "removal_of_defender", "interference", "desperado", "trapped_piece",
    "en_passant", "pawn_promotion", "underpromotion", "perpetual_check", "stalemate", "simplification",
    "defense", "endgame_tactic", "zugzwang", "zwischenzug",
)
# Themes that say how the game ends or where it is played, not a trick on the board.
_SETTING = {"endgame_tactic"}
PLIES = 12  # how far along the line to read
_SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)
_V = {**VALUES, chess.KING: 0}


def _material(board: chess.Board, color: chess.Color) -> int:
    return sum(_V[p.piece_type] for p in board.piece_map().values() if p.color == color)


def _non_pawn(board: chess.Board, color: chess.Color) -> int:
    return sum(_V[p.piece_type] for p in board.piece_map().values() if p.color == color and p.piece_type != chess.PAWN)


def _walk(board: chess.Board, line: list[str]) -> tuple[list[chess.Board], list[chess.Move]]:
    """The boards along the line (boards[i] is before moves[i]) up to the first move that is not legal."""
    boards, moves = [board.copy(stack=False)], []
    b = board.copy()
    for san in line[:PLIES]:
        try:
            mv = b.parse_san(san)
        except ValueError:
            break
        moves.append(mv)
        b.push(mv)
        boards.append(b.copy())
    return boards, moves


def _shield(board: chess.Board, color: chess.Color) -> int:
    """Own pawns on the three files around the king, one or two ranks in front of it."""
    k = board.king(color)
    if k is None:
        return 0
    step = 1 if color == chess.WHITE else -1
    f, r = chess.square_file(k), chess.square_rank(k)
    n = 0
    for df in (-1, 0, 1):
        for dr in (1, 2):
            ff, rr = f + df, r + dr * step
            if 0 <= ff < 8 and 0 <= rr < 8 and board.piece_at(chess.square(ff, rr)) == chess.Piece(chess.PAWN, color):
                n += 1
    return n


def _castled(board: chess.Board, color: chess.Color) -> bool:
    k = board.king(color)
    home = 0 if color == chess.WHITE else 7
    return k is not None and chess.square_rank(k) == home and chess.square_file(k) in (0, 1, 2, 6, 7) and _shield(board, color) >= 2


def _uncovered(before: chess.Board, after: chess.Board, move: chess.Move, me: chess.Color) -> bool:
    """Moving this piece opened a line for another: a check, or a real attack on a piece worth a minor."""
    for s in after.checkers():
        if s != move.to_square:
            return True
    for s, p in after.piece_map().items():
        if p.color != me or s == move.to_square or p.piece_type not in _SLIDERS or before.piece_at(s) != p:
            continue
        new = set(after.attacks(s)) - set(before.attacks(s))
        for t in new:
            q = after.piece_at(t)
            if q and q.color != me and _V[q.piece_type] >= 3 and real_target(after, s, t):
                return True
    return False


def _pin_skewer(after: chess.Board, sq: chess.Square) -> tuple[bool, bool]:
    """Whether the slider on `sq` pins (front piece worth less than the one behind, or the king behind)
    or skewers (front piece worth more, or the king in front) something it is worth doing to."""
    p = after.piece_at(sq)
    if p is None or p.piece_type not in _SLIDERS:
        return False, False
    pin = skewer = False
    dirs = []
    if p.piece_type in (chess.ROOK, chess.QUEEN):
        dirs += [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if p.piece_type in (chess.BISHOP, chess.QUEEN):
        dirs += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    for df, dr in dirs:
        f, r = chess.square_file(sq), chess.square_rank(sq)
        seen = []
        while len(seen) < 2:
            f, r = f + df, r + dr
            if not (0 <= f < 8 and 0 <= r < 8):
                break
            s = chess.square(f, r)
            if after.piece_at(s):
                seen.append(s)
        if len(seen) < 2:
            continue
        a, b = (after.piece_at(s) for s in seen)
        if a.color == p.color or b.color == p.color:
            continue
        va = 100 if a.piece_type == chess.KING else _V[a.piece_type]
        vb = 100 if b.piece_type == chess.KING else _V[b.piece_type]
        if not real_target(after, sq, seen[0]) and a.piece_type != chess.KING:
            # the front piece is defended and worth no more than the attacker: what is behind must be worth it
            if vb <= _V[p.piece_type] and b.piece_type != chess.KING:
                continue
        if va < vb and (b.piece_type == chess.KING or vb > _V[p.piece_type] or not after.is_attacked_by(b.color, seen[1])):
            if not (a.piece_type == chess.PAWN and b.piece_type != chess.KING and df == 0):
                pin = True
        elif va > vb and (a.piece_type == chess.KING or va >= 5):
            skewer = True
    return pin, skewer


def _defended_by(board: chess.Board, defender: chess.Square) -> set[chess.Square]:
    """The squares holding a piece of the defender's own side that the piece on `defender` guards."""
    p = board.piece_at(defender)
    if p is None:
        return set()
    return {s for s in board.attacks(defender) if board.piece_at(s) and board.piece_at(s).color == p.color}


def _trapped(board: chess.Board, sq: chess.Square) -> bool:
    """The piece on `sq` (its side to move) is really attacked and has no square to go where it is not."""
    p = board.piece_at(sq)
    if p is None or p.piece_type in (chess.KING, chess.PAWN) or _V[p.piece_type] < 3 or p.color != board.turn:
        return False
    them = not p.color
    if not any(real_target(board, a, sq) for a in board.attackers(them, sq)):
        return False
    for mv in board.legal_moves:
        if mv.from_square != sq:
            continue
        if board.is_capture(mv) and _V[board.piece_type_at(mv.to_square) or chess.PAWN] >= _V[p.piece_type]:
            return False  # it can sell itself for as much
        b = board.copy(stack=False)
        b.push(mv)
        if not any(real_target(b, a, mv.to_square) for a in b.attackers(them, mv.to_square)):
            return False
    return True


def _threat(board: chess.Board) -> bool:
    """With the side to move passing, the other side would mate at once or take a piece for free."""
    if board.is_check():
        return True
    b = board.copy(stack=False)
    b.push(chess.Move.null())
    for mv in b.legal_moves:
        b.push(mv)
        mate = b.is_checkmate()
        b.pop()
        if mate:
            return True
        if b.is_capture(mv) and b.piece_at(mv.to_square) and _V[b.piece_type_at(mv.to_square)] >= 3 \
                and real_target(b, mv.from_square, mv.to_square):
            return True
    return False


def detect(board: chess.Board, line: list[str], *, mate: int | None = None, cp: int | None = None,
           extra: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The themes the line shows, in THEMES order. `mate` and `cp` are the engine's score for the side to
    move (mate: moves to mate, > 0 when it mates); `extra` are motif names found with an engine
    ("zugzwang", "intermezzo")."""
    me, them = board.turn, not board.turn
    boards, moves = _walk(board, line)
    if not moves:
        return []
    found: set[str] = set()
    mine = list(range(0, len(moves), 2))  # indices of the side's own moves
    end = boards[-1]
    start_balance = _material(board, me) - _material(board, them)

    # ---------- mate ----------
    mates = end.is_checkmate() and end.turn == them
    n_mate = (len(mine) if mates else None) or (mate if mate and mate > 0 else None)
    if n_mate:
        found.add("mate_in_1" if n_mate == 1 else "mate_in_2" if n_mate == 2 else "mate_in_3_plus")
    if mates:
        last = moves[-1]
        k = end.king(them)
        mover = end.piece_at(last.to_square)
        around = [s for s in chess.SQUARES if chess.square_distance(s, k) == 1]
        if mover.piece_type == chess.KNIGHT and all(end.color_at(s) == them for s in around if s not in end.checkers()):
            found.add("smothered_mate")
        home = 0 if them == chess.WHITE else 7
        if mover.piece_type in (chess.ROOK, chess.QUEEN) and chess.square_rank(k) == home \
                and chess.square_rank(last.to_square) == home:
            front = [s for s in around if chess.square_rank(s) != home]
            if front and all(end.piece_at(s) and end.color_at(s) == them for s in front):
                found.add("back_rank_mate")
        if mover.piece_type in (chess.QUEEN, chess.ROOK) and chess.square_distance(last.to_square, k) == 1 \
                and any(s != last.to_square for s in end.attackers(me, last.to_square)):
            found.add("support_mate")
        if len([p for p in end.piece_map().values() if p.color == them]) == 1:
            found.add("basic_mate")
        if any(not boards[i + 1].is_check() for i in mine[:-1]):
            found.add("mating_net")

    # ---------- where the attack goes ----------
    f7 = chess.F7 if me == chess.WHITE else chess.F2
    home_king = chess.E8 if me == chess.WHITE else chess.E1
    if board.king(them) == home_king and any(moves[i].to_square == f7 for i in mine[:2]):
        found.add("attacking_f7f2")
    k0 = board.king(them)
    near = lambda s: k0 is not None and chess.square_distance(s, k0) <= 2  # noqa: E731
    strikes = [i for i in mine[:3] if boards[i + 1].is_check() or (boards[i].is_capture(moves[i]) and near(moves[i].to_square))]
    if _castled(board, them) and (mates or strikes):
        found.add("castled_king")
    elif k0 is not None and game_phase(board) != "endgame" and (_shield(board, them) <= 1 or chess.square_rank(k0) not in (0, 7)):
        checks = sum(1 for i in mine if boards[i + 1].is_check())
        if checks >= 2 or (mates and checks >= 1):
            found.add("vulnerable_king")

    # ---------- what each of the side's moves does ----------
    disc_checks, disc_movers = 0, set()
    for i in mine[:3]:
        b, mv, a = boards[i], moves[i], boards[i + 1]
        piece = b.piece_at(mv.from_square)
        hits = [s for s in a.attacks(mv.to_square) if a.piece_at(s) and a.color_at(s) == them
                and (a.piece_type_at(s) == chess.KING or (_V[a.piece_type_at(s)] >= 3 and real_target(a, mv.to_square, s)))]
        if len(hits) >= 2:
            found.add("fork")
        if i == 0 and b.is_capture(mv) and not b.is_en_passant(mv):
            victim = b.piece_at(mv.to_square)
            if _V[victim.piece_type] >= 3 and not b.is_attacked_by(them, mv.to_square):
                found.add("hanging_piece")
        if i <= 2:
            pin, skewer = _pin_skewer(a, mv.to_square)
            if pin:
                found.add("pin")
            if skewer:
                found.add("skewer")
        if len(a.checkers()) >= 2:
            found.add("double_check")
        if _uncovered(b, a, mv, me):
            found.add("discovered")
            if a.is_check() and mv.to_square not in a.checkers():
                disc_checks += 1
                if b.is_capture(mv):
                    disc_movers.add(piece.piece_type)
        if b.is_en_passant(mv):
            found.add("en_passant")
    for i in mine:
        mv = moves[i]
        if mv.promotion == chess.QUEEN:
            found.add("pawn_promotion")
        elif mv.promotion and i == 0:
            found.add("underpromotion")
        elif mv.promotion:
            found.add("pawn_promotion")
    if disc_checks >= 2 and disc_movers:
        found.add("windmill")

    # x-ray: the side takes back on a square through the one the enemy piece came from
    for i in mine[1:]:
        prev, mv = moves[i - 1], moves[i]
        b = boards[i]
        if b.is_capture(mv) and prev.to_square == mv.to_square and b.piece_type_at(mv.from_square) in _SLIDERS \
                and prev.from_square in chess.SquareSet(chess.between(mv.from_square, mv.to_square)):
            found.add("x_ray")

    # ---------- material given ----------
    bal = [_material(bd, me) - _material(bd, them) - start_balance for bd in boards]
    low, low_at = 0, None
    for j in range(2, len(boards), 2):  # after the opponent's reply
        # given, and not simply taken back on the side's next move (a trade is not a sacrifice)
        kept = j + 1 >= len(boards) and (mates or j == len(boards) - 1) or (j + 1 < len(boards) and bal[j + 1] <= -1)
        if bal[j] < low and kept:
            low, low_at = bal[j], j
    final = _material(end, me) - _material(end, them) - start_balance
    winning = mates or (mate is not None and mate > 0) or (cp is not None and cp >= 150) or final > low
    # an exchange given for a lasting edge need not win at once: it is enough that the position holds
    holds = winning or (cp is not None and cp >= -50)
    if low <= -2 and holds:
        if winning:
            found.add("sacrifice")
        for j in range(2, (low_at or 0) + 1, 2):
            took = moves[j - 1]
            b = boards[j - 1]
            if winning and b.is_capture(took) and b.piece_type_at(took.to_square) == chess.QUEEN and b.color_at(took.to_square) == me:
                found.add("queen_sacrifice")
            if b.is_capture(took) and b.piece_type_at(took.to_square) == chess.ROOK and b.color_at(took.to_square) == me \
                    and b.piece_type_at(took.from_square) in (chess.KNIGHT, chess.BISHOP, chess.PAWN):
                found.add("exchange_sacrifice")
            # a rook taking a defended minor piece and taken back is the same trade
            mine_mv = moves[j - 2]
            bb = boards[j - 2]
            if bb.piece_type_at(mine_mv.from_square) == chess.ROOK and bb.is_capture(mine_mv) \
                    and bb.piece_type_at(mine_mv.to_square) in (chess.KNIGHT, chess.BISHOP) and took.to_square == mine_mv.to_square:
                found.add("exchange_sacrifice")

    # ---------- moves that work through another piece ----------
    payoff = lambda j, sq: j < len(moves) and (moves[j].to_square == sq and (boards[j].is_capture(moves[j]) or boards[j + 1].is_checkmate()))  # noqa: E731
    if len(moves) >= 3:
        first = moves[0]
        # clearance: the first move empties a square (or a line) a later move of another piece uses
        if not board.is_castling(first):
            for i in mine[1:3]:
                mv = moves[i]
                path = set(chess.SquareSet(chess.between(mv.from_square, mv.to_square))) | {mv.to_square}
                if mv.from_square != first.to_square and first.from_square in path and \
                        (boards[i].is_capture(mv) or boards[i + 1].is_check()):
                    found.add("clearance")
        for i in mine:
            if i + 1 >= len(moves):
                break
            mv, reply = moves[i], moves[i + 1]
            b, after_reply = boards[i], boards[i + 2]
            d_from = reply.from_square
            guarded_before = _defended_by(boards[i + 1], d_from)  # what the replying piece guarded
            # decoy: the reply takes on the square the side just moved to, and the next move hits it there
            if reply.to_square == mv.to_square and i + 2 < len(moves):
                nxt = moves[i + 2]
                hit = after_reply.copy(stack=False)
                hit.push(nxt)
                if (low <= -2 or "sacrifice" in found) and (hit.is_check() and hit.king(them) == mv.to_square
                                                           or mv.to_square in hit.attacks(nxt.to_square)):
                    found.add("decoy_deflection")
            # deflection / overloading: the reply leaves a square it guarded, and the side takes or mates there
            if i + 2 < len(moves):
                nxt = moves[i + 2]
                left = guarded_before - _defended_by(after_reply, reply.to_square)
                if nxt.to_square in left and payoff(i + 2, nxt.to_square):
                    start_guard = _defended_by(b, d_from)
                    attacked = {s for s in start_guard if b.is_attacked_by(me, s)}
                    if b.piece_at(d_from) and {mv.to_square, nxt.to_square} <= attacked:
                        found.add("overloading")
                    else:
                        found.add("decoy_deflection")
            # removal of the defender: the side takes a piece that guarded another, and then takes that one
            if b.is_capture(mv) and i + 2 < len(moves):
                guarded = _defended_by(b, mv.to_square)
                nxt = moves[i + 2]
                if nxt.to_square in guarded and nxt.to_square != reply.to_square and payoff(i + 2, nxt.to_square):
                    found.add("removal_of_defender")
            # interference: the side steps between an enemy piece and what it guards
            for s, p in b.piece_map().items():
                if p.color != them or p.piece_type not in _SLIDERS:
                    continue
                for t in _defended_by(b, s):
                    if mv.to_square in chess.SquareSet(chess.between(s, t)) and not b.is_capture(mv):
                        later = [moves[j] for j in mine if j > i]
                        if any(m2.to_square == t and (boards[moves.index(m2)].is_capture(m2)) for m2 in later):
                            found.add("interference")

    # desperado: a piece that was lost anyway takes something and is taken
    if len(moves) >= 2 and board.is_capture(moves[0]) and "sacrifice" not in found and not mates:
        frm, to = moves[0].from_square, moves[0].to_square
        attackers = [a for a in board.attackers(them, frm) if real_target(board, a, frm)]
        worth = _V[board.piece_type_at(to) or chess.PAWN] <= _V[board.piece_type_at(frm)]
        if attackers and to not in attackers and worth and moves[1].to_square == to and board.piece_type_at(frm) != chess.PAWN:
            found.add("desperado")

    # trapped: after the first move an enemy piece has nowhere to go, and the line takes it
    after1 = boards[1]
    if not after1.is_check():
        for s, p in after1.piece_map().items():
            if p.color == them and _trapped(after1, s):
                if any(boards[j].is_capture(moves[j]) and boards[j].piece_type_at(moves[j].to_square) == p.piece_type for j in mine[1:]):
                    found.add("trapped_piece")
                    break

    # ---------- how it ends ----------
    if any(bd.is_stalemate() for bd in boards[1:]):
        found.add("stalemate")
    checks_all = len(mine) >= 3 and all(boards[i + 1].is_check() for i in mine)
    repeat = len({bd.board_fen() + str(bd.turn) for bd in boards}) < len(boards)
    if checks_all and not mates and ((cp is not None and abs(cp) <= 60 and not mate) or repeat):
        found.add("perpetual_check")
    if start_balance >= 2 and not mates:
        traded = (_non_pawn(board, me) - _non_pawn(end, me) >= 3) and (_non_pawn(board, them) - _non_pawn(end, them) >= 3)
        if traded and final >= 0:
            found.add("simplification")
    if _threat(board) and not mates and not (cp is not None and cp >= 300):
        if not _threat_after(board, moves[0]):
            found.add("defense")

    found |= {"zugzwang"} & set(extra)
    if "intermezzo" in extra:
        found.add("zwischenzug")
    if game_phase(board) == "endgame" and found - _SETTING - {"defense"}:
        found.add("endgame_tactic")
    return [t for t in THEMES if t in found]


def _threat_after(board: chess.Board, move: chess.Move) -> bool:
    """After the side's move, would the opponent, moving now, still mate at once or win a piece for free?
    (It is the opponent's turn then, so their threat is simply what they can do.)"""
    b = board.copy(stack=False)
    b.push(move)
    for mv in b.legal_moves:
        b.push(mv)
        mate = b.is_checkmate()
        b.pop()
        if mate:
            return True
        if b.is_capture(mv) and b.piece_at(mv.to_square) and _V[b.piece_type_at(mv.to_square)] >= 3 \
                and real_target(b, mv.from_square, mv.to_square):
            return True
    return False
