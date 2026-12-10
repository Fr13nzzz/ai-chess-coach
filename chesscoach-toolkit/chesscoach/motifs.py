"""Heuristische Erkennung taktischer Motive für einen Zug in einer Stellung.

Keine perfekte Taktik-Erkennung, aber gut genug, um Muster über viele Partien
zu zählen. Jede Funktion bekommt das Brett *vor* dem Zug und den Zug.
"""
from __future__ import annotations

import chess

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}

# Anzeigenamen (deutsch) – Schlüssel bleiben englisch für den Code
LABELS = {
    "mate": "Matt / Mattangriff",
    "back_rank": "Grundreihenmatt",
    "fork": "Gabel / Doppelangriff",
    "pin": "Fesselung",
    "skewer": "Spieß",
    "discovered": "Abzugsangriff",
    "hanging": "Hängende Figur schlagen",
    "trapped_or_overloaded": "Materialgewinn durch Abtausch/Überlastung",
    "promotion": "Umwandlung",
    "positional": "Kein klares Motiv (positionell)",
}


def is_hanging(board: chess.Board, square: chess.Square) -> bool:
    """Figur auf `square` kann mit Gewinn geschlagen werden (ungedeckt oder von Billigerem angegriffen)."""
    piece = board.piece_at(square)
    if piece is None or piece.piece_type == chess.KING:
        return False
    attackers = board.attackers(not piece.color, square)
    if not attackers:
        return False
    defenders = board.attackers(piece.color, square)
    if not defenders:
        return True
    cheapest = min(VALUE[board.piece_type_at(a)] for a in attackers)
    return cheapest < VALUE[piece.piece_type]


def _valuable_targets(board: chess.Board, from_sq: chess.Square, color: chess.Color) -> list[chess.Square]:
    """Gegnerische Figuren (inkl. König), die die Figur auf from_sq sinnvoll angreift."""
    pt = board.piece_type_at(from_sq)
    if pt is None or board.color_at(from_sq) != color:
        return []
    attacker_val = VALUE[pt]
    out = []
    for sq in board.attacks(from_sq):
        p = board.piece_at(sq)
        if p is None or p.color == color:
            continue
        if p.piece_type == chess.KING or VALUE[p.piece_type] > attacker_val or not board.attackers(p.color, sq):
            if p.piece_type != chess.PAWN:
                out.append(sq)
    return out


def _line_behind(board: chess.Board, slider_sq: chess.Square, target_sq: chess.Square) -> chess.Square | None:
    """Erste Figur hinter target_sq auf der Linie slider->target (für Fesselung/Spieß)."""
    ray = chess.ray(slider_sq, target_sq)
    if not ray:
        return None
    df = chess.square_file(target_sq) - chess.square_file(slider_sq)
    dr = chess.square_rank(target_sq) - chess.square_rank(slider_sq)
    step_f = (df > 0) - (df < 0)
    step_r = (dr > 0) - (dr < 0)
    f, r = chess.square_file(target_sq) + step_f, chess.square_rank(target_sq) + step_r
    while 0 <= f < 8 and 0 <= r < 8:
        sq = chess.square(f, r)
        if board.piece_at(sq):
            return sq
        f += step_f
        r += step_r
    return None


def classify(board: chess.Board, move: chess.Move, eval_after_cp: int | None = None) -> str:
    """Motiv des (besten) Zuges `move` in `board` bestimmen. eval_after_cp: Bewertung aus Sicht des Ziehenden."""
    color = board.turn
    after = board.copy()
    after.push(move)

    if after.is_checkmate() or (eval_after_cp is not None and abs(eval_after_cp) >= 9000 and eval_after_cp > 0):
        king = after.king(not color)
        mover = after.piece_at(move.to_square)
        back = chess.BB_RANK_1 if not color == chess.WHITE else chess.BB_RANK_8
        if after.is_checkmate() and mover and mover.piece_type in (chess.ROOK, chess.QUEEN) \
                and king is not None and chess.BB_SQUARES[king] & back and chess.BB_SQUARES[move.to_square] & back:
            return "back_rank"
        return "mate"

    if move.promotion:
        return "promotion"

    moved = after.piece_at(move.to_square)
    # Doppelangriff durch die gezogene Figur
    targets = _valuable_targets(after, move.to_square, color)
    if len(targets) >= 2:
        return "fork"

    # Abzug: eine *andere* eigene Figur greift jetzt Wertvolles an / gibt Schach
    for sq in after.pieces(chess.BISHOP, color) | after.pieces(chess.ROOK, color) | after.pieces(chess.QUEEN, color):
        if sq == move.to_square:
            continue
        new = set(_valuable_targets(after, sq, color)) - set(_valuable_targets(board, sq, color))
        if new and any(after.piece_type_at(t) in (chess.KING, chess.QUEEN, chess.ROOK) for t in new):
            return "discovered"

    # Fesselung / Spieß durch eine Langschrittfigur
    if moved and moved.piece_type in (chess.BISHOP, chess.ROOK, chess.QUEEN):
        for t in after.attacks(move.to_square):
            tp = after.piece_at(t)
            if tp is None or tp.color == color:
                continue
            behind = _line_behind(after, move.to_square, t)
            if behind is None:
                continue
            bp = after.piece_at(behind)
            if bp is None or bp.color == color:
                continue
            if VALUE[bp.piece_type] > VALUE[tp.piece_type] and tp.piece_type != chess.PAWN:
                return "pin"
            if VALUE[tp.piece_type] > VALUE[bp.piece_type] and bp.piece_type != chess.PAWN:
                return "skewer"

    if board.is_capture(move):
        captured = board.piece_at(move.to_square)
        if captured is None or is_hanging(board, move.to_square) or \
                VALUE[captured.piece_type] > VALUE[board.piece_type_at(move.from_square)]:
            return "hanging"
        return "trapped_or_overloaded"

    if after.is_check():
        return "mate" if eval_after_cp is not None and eval_after_cp >= 9000 else "positional"
    return "positional"


def hung_pieces_after(board: chess.Board, move: chess.Move) -> list[str]:
    """Welche eigenen Figuren stehen nach `move` ungeschützt/hängend? (für Patzer-Diagnose)"""
    color = board.turn
    after = board.copy()
    after.push(move)
    return [chess.piece_name(after.piece_type_at(sq)) for sq in chess.SquareSet(after.occupied_co[color])
            if after.piece_type_at(sq) != chess.PAWN and is_hanging(after, sq)]
