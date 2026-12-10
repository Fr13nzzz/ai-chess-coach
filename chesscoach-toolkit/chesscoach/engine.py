"""Stockfish-Anbindung.

Standard: Stockfish 19 (WASM) aus dem npm-Paket `stockfish`, gestartet über Node.
Ein natives Binary geht genauso: STOCKFISH_CMD="/usr/bin/stockfish" setzen.
"""
from __future__ import annotations

import os
import shlex
from pathlib import Path

import chess.engine

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CMD = ["node", str(ROOT / "node_modules/stockfish/bin/stockfish-19-single.js")]


def engine_command() -> list[str]:
    cmd = os.environ.get("STOCKFISH_CMD")
    return shlex.split(cmd) if cmd else DEFAULT_CMD


def open_engine(hash_mb: int = 64) -> chess.engine.SimpleEngine:
    eng = chess.engine.SimpleEngine.popen_uci(engine_command())
    try:
        eng.configure({"Hash": hash_mb})
    except chess.engine.EngineError:
        pass
    return eng
