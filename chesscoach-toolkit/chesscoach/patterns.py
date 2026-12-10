"""Aus Rohanalyse (Stockfish-Bewertungen) Muster und Statistiken ableiten.

Aufruf:  python -m chesscoach.patterns fr13ndzz --out data/report.json
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import chess

from .motifs import LABELS, VALUE, classify, hung_pieces_after

# Schwellen in Gewinnwahrscheinlichkeits-Prozentpunkten (wie Lichess)
BLUNDER, MISTAKE, INACCURACY = 30, 20, 10
PHASES = ("opening", "middlegame", "endgame")
PHASE_DE = {"opening": "Eröffnung", "middlegame": "Mittelspiel", "endgame": "Endspiel"}


# ---------------------------------------------------------------- Grundfunktionen
def win_pct(cp: int) -> float:
    """Centipawns (Sicht des Spielers) -> Gewinnwahrscheinlichkeit 0..100 (Lichess-Formel)."""
    cp = max(-1500, min(1500, cp))
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def move_accuracy(wp_before: float, wp_after: float) -> float:
    loss = max(0.0, wp_before - wp_after)
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss) - 3.1669))


def game_phase(board: chess.Board) -> str:
    pieces = sum(len(board.pieces(pt, c)) for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
                 for c in chess.COLORS)
    if pieces <= 6:
        return "endgame"
    if board.fullmove_number <= 12:
        return "opening"
    return "middlegame"


def opening_family(game: dict) -> str:
    url = game.get("eco") or ""
    slug = url.rsplit("/", 1)[-1]
    slug = re.split(r"-\d", slug)[0]  # Zugfolgen abschneiden
    words = slug.split("-")
    for i, w in enumerate(words):
        if w in ("Opening", "Defense", "Game", "Attack", "Gambit", "System"):
            words = words[: i + 1]
            break
    return " ".join(words[:5]) or "Unbekannt"


def result_of(game: dict, color: str) -> str:
    r = game[color]["result"]
    if r == "win":
        return "win"
    if r in ("checkmated", "resigned", "timeout", "abandoned", "lose"):
        return "loss"
    return "draw"


# ---------------------------------------------------------------- Kernanalyse
def classify_moves(game: dict, analysis: dict, me: str) -> dict:
    """Alle eigenen Züge einer Partie bewerten und Fehler/verpasste Chancen sammeln."""
    color = me
    sign = 1 if color == "white" else -1
    base = int(str(game["time_control"]).split("+")[0])
    inc = int(str(game["time_control"]).split("+")[1]) if "+" in str(game["time_control"]) else 0
    plies = analysis["plies"]
    evals = [p["eval_before"] for p in plies] + [analysis["final_eval"]]

    moves, errors, missed = [], [], []
    prev_clock = {"white": float(base), "black": float(base)}
    for i, p in enumerate(plies):
        clock = p["clock"]
        spent = None
        if clock is not None:
            spent = max(0.0, prev_clock[p["mover"]] + inc - clock)
            prev_clock[p["mover"]] = clock
        if p["mover"] != color:
            continue
        board = chess.Board(p["fen_before"])
        wp_b = win_pct(sign * evals[i])
        wp_a = win_pct(sign * evals[i + 1])
        loss = max(0.0, wp_b - wp_a)
        cls = "blunder" if loss >= BLUNDER else "mistake" if loss >= MISTAKE else \
            "inaccuracy" if loss >= INACCURACY else "ok"
        # Zeitnot: < 10 % der Grundzeit (mind. 5 s)
        in_trouble = clock is not None and clock < max(5.0, 0.10 * base)
        phase = game_phase(board)
        rec = {
            "ply": p["ply"], "move_no": board.fullmove_number, "phase": phase, "cls": cls,
            "loss": round(loss, 1), "acc": move_accuracy(wp_b, wp_a), "clock": clock,
            "spent": spent, "time_trouble": in_trouble, "wp_before": round(wp_b, 1),
        }
        moves.append(rec)

        base_info = {
            "game_url": game["url"], "date": _date(game), "time_class": game["time_class"],
            "color": color, "opening": opening_family(game), "fen": p["fen_before"],
            "played": p["san"], "played_uci": p["uci"], "best": p["best_san"], "best_uci": p["best_uci"],
            "pv": p["pv"], "move_no": board.fullmove_number, "phase": phase, "clock": clock,
            "eval_before": sign * evals[i], "eval_after": sign * evals[i + 1], "loss": round(loss, 1),
            "opponent": game["black" if color == "white" else "white"]["username"],
        }

        # Verpasste Taktik: der beste Zug hätte klar Vorteil gebracht, gespielt wurde etwas viel Schwächeres
        if p["best_uci"] and loss >= MISTAKE and p["best_uci"] != p["uci"] and wp_b >= 60:
            best = chess.Move.from_uci(p["best_uci"])
            motif = classify(board, best, sign * evals[i])
            if motif != "positional":
                missed.append({**base_info, "motif": motif})

        if cls in ("blunder", "mistake"):
            # Was hätte der Gegner danach gespielt? -> Art des Fehlers
            nxt = plies[i + 1] if i + 1 < len(plies) else None
            why = "positional"
            if nxt and nxt["best_uci"]:
                b2 = chess.Board(nxt["fen_before"])
                why = classify(b2, chess.Move.from_uci(nxt["best_uci"]), -sign * evals[i + 1])
            hung = hung_pieces_after(board, chess.Move.from_uci(p["uci"]))
            errors.append({**base_info, "cls": cls, "punish_motif": why, "hung": hung,
                           "punish": nxt["pv"][:4] if nxt else [], "time_trouble": in_trouble})
    return {"moves": moves, "errors": errors, "missed": missed}


def _date(game: dict) -> str:
    return datetime.fromtimestamp(game["end_time"], tz=timezone.utc).strftime("%Y-%m-%d")


def build_report(user: str, games: list[dict], analysis_dir: Path) -> dict:
    user_l = user.lower()
    per_game, all_moves, all_errors, all_missed = [], [], [], []

    for g in games:
        f = analysis_dir / f"{g['uuid']}.json"
        if not f.exists():
            continue
        a = json.loads(f.read_text())
        me = "white" if g["white"]["username"].lower() == user_l else "black"
        opp = "black" if me == "white" else "white"
        res = classify_moves(g, a, me)
        sign = 1 if me == "white" else -1
        my_wps = [win_pct(sign * p["eval_before"]) for p in a["plies"]] + [win_pct(sign * a["final_eval"])]
        endgame_wps = [win_pct(sign * p["eval_before"]) for p in a["plies"]
                       if game_phase(chess.Board(p["fen_before"])) == "endgame"]
        ev_after_open = None
        if len(a["plies"]) > 20:
            ev_after_open = sign * a["plies"][20]["eval_before"]
        moves = res["moves"]
        my_clocks = [m["clock"] for m in moves if m["clock"] is not None]
        base = int(str(g["time_control"]).split("+")[0])
        first_moves = [p["san"] for p in a["plies"][:2]]
        per_game.append({
            "url": g["url"], "date": _date(g), "end_time": g["end_time"], "time_class": g["time_class"],
            "color": me, "result": result_of(g, me), "termination": g[me]["result"] if result_of(g, me) != "loss"
            else g[me]["result"], "opp_result": g[opp]["result"],
            "rating": g[me]["rating"], "opp_rating": g[opp]["rating"], "opponent": g[opp]["username"],
            "opening": opening_family(g), "first_moves": first_moves,
            "n_moves": len(moves),
            "accuracy": round(sum(m["acc"] for m in moves) / len(moves), 1) if moves else None,
            "blunders": sum(m["cls"] == "blunder" for m in moves),
            "mistakes": sum(m["cls"] == "mistake" for m in moves),
            "max_wp": round(max(my_wps), 1), "min_wp": round(min(my_wps), 1),
            "endgame_reached": bool(endgame_wps), "endgame_entry_wp": round(endgame_wps[0], 1) if endgame_wps else None,
            "eval_after_opening": ev_after_open,
            "clock_left": my_clocks[-1] if my_clocks else None, "base_time": base,
        })
        for m in moves:
            m["time_class"] = g["time_class"]
        all_moves += moves
        all_errors += res["errors"]
        all_missed += res["missed"]

    return {
        "user": user, "generated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "games": per_game,
        "summary": summarize(per_game, all_moves, all_errors, all_missed),
        "errors": sorted(all_errors, key=lambda e: -e["loss"]),
        "missed": sorted(all_missed, key=lambda e: -e["loss"]),
        "motif_labels": LABELS,
    }


# ---------------------------------------------------------------- Aggregation
def _score(games: list[dict]) -> dict:
    n = len(games)
    w = sum(g["result"] == "win" for g in games)
    d = sum(g["result"] == "draw" for g in games)
    return {"n": n, "w": w, "d": d, "l": n - w - d, "score": round(100 * (w + 0.5 * d) / n, 1) if n else None}


def summarize(games: list[dict], moves: list[dict], errors: list[dict], missed: list[dict]) -> dict:
    s: dict = {}
    s["overall"] = _score(games)
    s["by_time_class"] = {tc: {**_score([g for g in games if g["time_class"] == tc]),
                               "accuracy": _avg([g["accuracy"] for g in games if g["time_class"] == tc])}
                          for tc in sorted({g["time_class"] for g in games})}
    s["by_color"] = {c: _score([g for g in games if g["color"] == c]) for c in ("white", "black")}

    # Fehler pro Phase (pro 100 eigene Züge in der Phase)
    phase = {}
    for ph in PHASES:
        ms = [m for m in moves if m["phase"] == ph]
        phase[ph] = {
            "moves": len(ms),
            "blunders": sum(m["cls"] == "blunder" for m in ms),
            "mistakes": sum(m["cls"] == "mistake" for m in ms),
            "inaccuracies": sum(m["cls"] == "inaccuracy" for m in ms),
            "accuracy": _avg([m["acc"] for m in ms]),
            "blunders_per_100": round(100 * sum(m["cls"] == "blunder" for m in ms) / len(ms), 2) if ms else 0,
            "errors_per_100": round(100 * sum(m["cls"] in ("blunder", "mistake") for m in ms) / len(ms), 2) if ms else 0,
        }
    s["by_phase"] = phase

    # Fehlerkurve: Fehler pro 100 Züge nach Zugnummer (5er-Blöcke)
    buckets = defaultdict(list)
    for m in moves:
        buckets[min((m["move_no"] - 1) // 5, 11)].append(m)
    s["errors_by_move"] = [{
        "from": k * 5 + 1, "to": k * 5 + 5 if k < 11 else None, "moves": len(v),
        "blunders_per_100": round(100 * sum(m["cls"] == "blunder" for m in v) / len(v), 2),
        "mistakes_per_100": round(100 * sum(m["cls"] == "mistake" for m in v) / len(v), 2),
        "phase_mix": {ph: sum(m["phase"] == ph for m in v) for ph in PHASES},
    } for k, v in sorted(buckets.items())]

    # Zeitnot
    tt = [m for m in moves if m["time_trouble"]]
    nt = [m for m in moves if not m["time_trouble"] and m["clock"] is not None]
    s["time_trouble"] = {
        "moves_in_trouble": len(tt), "moves_normal": len(nt),
        "blunder_rate_trouble": _rate(tt, "blunder"), "blunder_rate_normal": _rate(nt, "blunder"),
        "acc_trouble": _avg([m["acc"] for m in tt]), "acc_normal": _avg([m["acc"] for m in nt]),
        "losses_on_time": sum(g["termination"] == "timeout" for g in games if g["result"] == "loss"),
        "games_reaching_trouble": None,
    }
    # Zeitverbrauch nach Zugnummer (Rapid), um zu sehen, ob früh zu viel/zu wenig Zeit investiert wird
    by_move = defaultdict(list)
    for m in moves:
        if m["time_class"] == "rapid" and m["spent"] is not None and m["move_no"] <= 40:
            by_move[(m["move_no"] - 1) // 5].append(m["spent"])
    s["rapid_time_per_move"] = [{"moves": f"{k*5+1}-{k*5+5}", "avg_sec": round(sum(v) / len(v), 1)}
                                for k, v in sorted(by_move.items())]
    # schnelle Patzer: Fehler mit < 5 s Bedenkzeit in Rapid bei genug Restzeit
    rapid_err = [m for m in moves if m["time_class"] == "rapid" and m["cls"] in ("blunder", "mistake")
                 and m["spent"] is not None]
    s["rapid_errors_fast"] = sum(m["spent"] < 5 and not m["time_trouble"] for m in rapid_err)
    s["rapid_errors_total"] = len(rapid_err)
    s["rapid_avg_spent_on_errors"] = _avg([m["spent"] for m in rapid_err])
    rg = [g for g in games if g["time_class"] == "rapid" and g["clock_left"] is not None]
    nw = [g for g in rg if g["result"] != "win"]
    s["rapid_clock_left_avg"] = _avg([g["clock_left"] for g in rg])
    s["rapid_clock_left_nonwins_avg"] = _avg([g["clock_left"] for g in nw])
    s["rapid_nonwins_half_time_left"] = sum(g["clock_left"] > g["base_time"] / 2 for g in nw)
    s["rapid_nonwins"] = len(nw)
    s["rapid_base_time"] = rg[0]["base_time"] if rg else None
    s["eval_move10_by_color"] = {c: _avg([g["eval_after_opening"] for g in games
                                          if g["color"] == c and g["eval_after_opening"] is not None
                                          and abs(g["eval_after_opening"]) < 9000]) for c in ("white", "black")}
    s["rapid_avg_spent_all"] = _avg([m["spent"] for m in moves if m["time_class"] == "rapid" and m["spent"] is not None])

    # Motive: verpasste Taktiken und wie Patzer bestraft wurden
    s["missed_motifs"] = Counter(m["motif"] for m in missed).most_common()
    s["punish_motifs"] = Counter(e["punish_motif"] for e in errors if e["cls"] == "blunder").most_common()
    s["hung_piece_blunders"] = sum(bool(e["hung"]) for e in errors if e["cls"] == "blunder")
    s["n_blunders"] = sum(e["cls"] == "blunder" for e in errors)
    s["n_missed"] = len(missed)

    # Eröffnungen
    op = defaultdict(list)
    for g in games:
        op[(g["color"], g["opening"])].append(g)
    s["openings"] = sorted(
        [{"color": c, "opening": o, **_score(gs), "avg_eval_move10": _avg([g["eval_after_opening"] for g in gs
                                                                        if g["eval_after_opening"] is not None])}
         for (c, o), gs in op.items()], key=lambda x: -x["n"])
    fm = defaultdict(list)
    for g in games:
        key = g["first_moves"][0] if g["color"] == "white" else f"1.{g['first_moves'][0]} {g['first_moves'][1]}" \
            if len(g["first_moves"]) > 1 else "?"
        fm[(g["color"], key)].append(g)
    s["first_moves"] = sorted([{"color": c, "line": k, **_score(gs)} for (c, k), gs in fm.items()],
                              key=lambda x: -x["n"])

    # Endspiele & Gewinnverwertung
    eg = [g for g in games if g["endgame_reached"]]
    s["endgames"] = {
        **_score(eg),
        "winning_entries": _score([g for g in eg if g["endgame_entry_wp"] >= 75]),
        "equal_entries": _score([g for g in eg if 25 < g["endgame_entry_wp"] < 75]),
        "losing_entries": _score([g for g in eg if g["endgame_entry_wp"] <= 25]),
    }
    thrown = [g for g in games if g["max_wp"] >= 85 and g["result"] != "win"]
    s["thrown_wins"] = {"count": len(thrown), "losses": sum(g["result"] == "loss" for g in thrown),
                        "of_games_with_winning_position": sum(g["max_wp"] >= 85 for g in games)}
    s["comebacks"] = sum(g["min_wp"] <= 15 and g["result"] == "win" for g in games)
    s["stalemates_given"] = sum(g["termination"] == "stalemate" and g["max_wp"] >= 85 for g in games)
    return s


def _avg(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def _rate(ms: list[dict], cls: str) -> float | None:
    return round(100 * sum(m["cls"] == cls for m in ms) / len(ms), 2) if ms else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("user")
    ap.add_argument("--games", default="data/games.json")
    ap.add_argument("--analysis", default="data/analysis")
    ap.add_argument("--out", default="data/report.json")
    args = ap.parse_args()
    games = json.loads(Path(args.games).read_text())
    rep = build_report(args.user, games, Path(args.analysis))
    Path(args.out).write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    print(f"Report für {len(rep['games'])} Partien -> {args.out}")


if __name__ == "__main__":
    main()
