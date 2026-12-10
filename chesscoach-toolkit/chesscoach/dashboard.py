"""Dashboard-HTML aus report.json + coach.json erzeugen (eine eigenständige Datei).

Aufruf:  python -m chesscoach.dashboard --out dist/index.html
Optional: --overrides data/coach_overrides.json  (handgeschriebene Texte, die coach.json überschreiben)
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "dashboard.html"


def render(report: dict, coach: dict) -> str:
    slim = {
        "user": report["user"], "generated": report["generated"], "summary": report["summary"],
        "motif_labels": report["motif_labels"],
        "games": [{k: g[k] for k in ("end_time", "date", "time_class", "rating", "result", "color")} for g in report["games"]],
        "coach": coach,
    }
    data = json.dumps(slim, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.read_text().replace("/*__DATA__*/null", data)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", default="data/report.json")
    ap.add_argument("--coach", default="data/coach.json")
    ap.add_argument("--overrides", default="data/coach_overrides.json")
    ap.add_argument("--out", default="dist/index.html")
    args = ap.parse_args()
    report = json.loads(Path(args.report).read_text())
    coach = json.loads(Path(args.coach).read_text())
    if Path(args.overrides).exists():
        coach.update(json.loads(Path(args.overrides).read_text()))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(render(report, coach))
    print(f"Dashboard -> {args.out}")


if __name__ == "__main__":
    main()
