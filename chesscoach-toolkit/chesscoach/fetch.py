"""Partien eines Spielers über die öffentliche Chess.com-API laden.

Aufruf:  python -m chesscoach.fetch fr13ndzz --games 150 --out data/games.json
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

API = "https://api.chess.com/pub/player/{user}/games/archives"
HEADERS = {"User-Agent": "chesscoach/0.1 (personal analysis script)"}


def _get_json(url: str, retries: int = 3) -> dict:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except Exception:  # noqa: BLE001 – Netzwerkfehler: kurz warten, erneut versuchen
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def fetch_games(user: str, max_games: int = 150, rules: str = "chess") -> list[dict]:
    """Die neuesten `max_games` Partien (nur Standardschach) holen, neueste zuerst."""
    archives = _get_json(API.format(user=user.lower()))["archives"]
    games: list[dict] = []
    for url in reversed(archives):
        month = _get_json(url).get("games", [])
        month = [g for g in month if g.get("rules") == rules and g.get("pgn")]
        games.extend(sorted(month, key=lambda g: g.get("end_time", 0), reverse=True))
        if len(games) >= max_games:
            break
        time.sleep(0.3)  # höflich zur API
    return games[:max_games]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("user")
    ap.add_argument("--games", type=int, default=150)
    ap.add_argument("--out", default="data/games.json")
    args = ap.parse_args()
    games = fetch_games(args.user, args.games)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(games, indent=1))
    print(f"{len(games)} Partien gespeichert in {args.out}")


if __name__ == "__main__":
    main()
