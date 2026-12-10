"""Jede Partie Zug für Zug mit Stockfish bewerten.

Ergebnis pro Partie: data/analysis/<uuid>.json mit einer Liste von Halbzügen:
  ply, san, uci, fen_before, mover, clock (Sekunden nach dem Zug),
  eval_before (Weiß-Perspektive, cp; Matt als ±(10000-n)), best_uci, best_san, pv (SAN)
Bereits analysierte Partien werden übersprungen (Cache).

Aufruf:  python -m chesscoach.analyze --games data/games.json --nodes 150000 --workers 4
"""
from __future__ import annotations

import argparse
import io
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import chess
import chess.engine
import chess.pgn

from .engine import open_engine

MATE = 10000

def score_to_cp(score: chess.engine.PovScore) -> int:
    """Bewertung aus Sicht von Weiß als Centipawns; Matt in n -> ±(10000 - n)."""
    w = score.white()
    if w.is_mate():
        m = w.mate()
        return MATE - abs(m) if m > 0 else -(MATE - abs(m))
    return int(w.score())


def analyse_game(engine: chess.engine.SimpleEngine, game_json: dict, nodes: int) -> dict:
    pgn = chess.pgn.read_game(io.StringIO(game_json["pgn"]))
    board = pgn.board()
    plies = []
    node = pgn
    while node.variations:
        nxt = node.variation(0)
        move = nxt.move
        info = engine.analyse(board, chess.engine.Limit(nodes=nodes))
        pv = info.get("pv", [])
        pv_san, b2 = [], board.copy()
        for mv in pv[:6]:
            pv_san.append(b2.san(mv))
            b2.push(mv)
        plies.append({
            "ply": board.ply(),
            "mover": "white" if board.turn == chess.WHITE else "black",
            "fen_before": board.fen(),
            "san": board.san(move),
            "uci": move.uci(),
            "clock": nxt.clock(),  # Restzeit aus [%clk ...]
            "eval_before": score_to_cp(info["score"]),
            "best_uci": pv[0].uci() if pv else None,
            "best_san": pv_san[0] if pv_san else None,
            "pv": pv_san,
        })
        board.push(move)
        node = nxt
    # Bewertung der Schlussstellung
    if board.is_checkmate():
        final = -MATE if board.turn == chess.WHITE else MATE
    elif board.is_game_over():
        final = 0
    else:
        final = score_to_cp(engine.analyse(board, chess.engine.Limit(nodes=nodes))["score"])
    return {"uuid": game_json["uuid"], "plies": plies, "final_eval": final, "final_fen": board.fen()}


def _job(game_json: dict, nodes: int, out_dir: str) -> str:
    # Engine je Partie öffnen und schließen: eine offen gelassene Engine hält den Worker-Prozess am Leben,
    # und der Pool wartet beim Beenden dann endlos.
    with open_engine() as engine:
        res = analyse_game(engine, game_json, nodes)
    Path(out_dir, f"{game_json['uuid']}.json").write_text(json.dumps(res))
    return game_json["uuid"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--games", default="data/games.json")
    ap.add_argument("--out", default="data/analysis")
    ap.add_argument("--nodes", type=int, default=150_000, help="Knoten pro Stellung")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    Path(args.out).mkdir(parents=True, exist_ok=True)
    games = json.loads(Path(args.games).read_text())
    todo = [g for g in games
            if g.get("time_class") != "daily" and not Path(args.out, f"{g['uuid']}.json").exists()]
    print(f"{len(todo)} Partien zu analysieren", flush=True)
    with ProcessPoolExecutor(args.workers) as pool:
        futs = [pool.submit(_job, g, args.nodes, args.out) for g in todo]
        for i, f in enumerate(as_completed(futs), 1):
            f.result()
            print(f"{i}/{len(todo)}", flush=True)


if __name__ == "__main__":
    main()
