# chesscoach

Kleines Python-Toolkit: Chess.com-Partien laden, jeden Zug mit Stockfish bewerten,
Muster erkennen (Patzer pro Phase, Taktikmotive, Zeitnot, Eröffnungen, Endspiele)
und daraus einen Trainingsplan samt Dashboard erzeugen.

## Einrichtung

```bash
pip install chess          # python-chess 1.x/2.x
npm install                # Stockfish 19 als WASM (npm-Paket "stockfish"), läuft über Node
# oder ein natives Stockfish nutzen (deutlich schneller):
export STOCKFISH_CMD=/usr/bin/stockfish
```

## Pipeline

| Schritt | Modul | Ergebnis |
|---|---|---|
| 1. Partien laden | `python -m chesscoach.fetch fr13ndzz --games 150` | `data/games.json` |
| 2. Engine-Analyse | `python -m chesscoach.analyze --nodes 150000 --workers 4` | `data/analysis/<uuid>.json` (Cache) |
| 3. Muster | `python -m chesscoach.patterns fr13ndzz` | `data/report.json` |
| 4. Coaching | `python -m chesscoach.coach` | `data/coach.json` |
| 5. Dashboard | `python -m chesscoach.dashboard` | `dist/index.html` |

Schritt 2 überspringt bereits analysierte Partien, ein erneuter Lauf analysiert also nur neue Partien.

## Module

- `engine.py` – startet Stockfish (WASM über Node oder natives Binary via `STOCKFISH_CMD`).
- `analyze.py` – pro Halbzug: Stellung, gespielter Zug, Restzeit, Bewertung vor dem Zug, bester Zug, Hauptvariante.
- `motifs.py` – heuristische Taktikmotive (Gabel, Fesselung, Spieß, Abzug, hängende Figur, Matt, Grundreihe, Umwandlung).
- `patterns.py` – Gewinnwahrscheinlichkeit (Lichess-Formel), Klassifikation (Ungenauigkeit/Fehler/Patzer ab 10/20/30 %-Punkten),
  Phasen, Zeitnot, Eröffnungs-, Endspiel- und Verwertungsstatistik.
- `coach.py` – regelbasierte Schwächen-Rangliste (nach verlorenen Punkten), Wochenplan, Übungsstellungen.
- `dashboard.py` + `templates/dashboard.html` – eigenständige HTML-Seite; Texte lassen sich über
  `data/coach_overrides.json` überschreiben.

## Veröffentlichung auf GitHub Pages

Der Workflow `.github/workflows/dashboard.yml` führt die komplette Pipeline auf GitHub aus
(mit dem nativen Linux-Build von Stockfish 19 aus dem offiziellen Release) und veröffentlicht `chesscoach-toolkit/dist/` auf GitHub Pages.

Er startet

- **per Knopfdruck:** *Actions → Dashboard aktualisieren → Run workflow* (optional mit anderer Partienzahl),
- **automatisch jeden Montag** um 05:00 UTC,
- bei einem Push, der Code, Template oder `data/coach_overrides.json` ändert.

Der Analyse-Cache (`data/analysis/`) und die erzeugten Dateien werden vom Workflow zurück ins Repository
committet, sodass jeder Lauf nur neue Partien analysiert. Vor lokalen Läufen deshalb erst `git pull`.

Einmalig einrichten: im Repository unter *Settings → Pages → Build and deployment* als *Source*
„GitHub Actions" wählen. Der Spielername steht als `CHESS_USER` im Workflow.

Die Seite ist danach unter `https://<github-user>.github.io/<repo>/` öffentlich erreichbar.

## Ideen für den Ausbau

- Lichess-API als zweite Quelle, Vergleich über Zeit (Snapshots je Monat)
- MultiPV 2 für "einziger Zug"-Erkennung und bessere Taktikerkennung
- Eröffnungsbaum aus eigenen Partien (Zugfolgen statt ECO-Familien)
- Spaced Repetition für die eigenen Fehlerstellungen
