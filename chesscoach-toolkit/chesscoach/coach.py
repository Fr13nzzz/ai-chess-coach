"""Aus dem Report die wichtigsten Schwächen, einen Wochenplan und Übungsstellungen ableiten.

Regelbasiert und transparent: jede Schwäche bekommt eine "Kosten"-Zahl (verlorene Punkte
oder Häufigkeit), danach wird sortiert. Texte sind deutsch.

Aufruf:  python -m chesscoach.coach --report data/report.json --out data/coach.json
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

LICHESS = "https://lichess.org/training/"
TACTIC_THEME = {  # Motiv -> Lichess-Puzzle-Thema
    "fork": ("fork", "Gabeln"), "pin": ("pin", "Fesselungen"), "skewer": ("skewer", "Spieße"),
    "discovered": ("discoveredAttack", "Abzugsangriffe"), "hanging": ("hangingPiece", "Hängende Figuren"),
    "mate": ("mateIn2", "Matt in 2"), "back_rank": ("backRankMate", "Grundreihenmatt"),
    "promotion": ("promotion", "Umwandlung"), "trapped_or_overloaded": ("overloading", "Überlastung"),
}
CAUSE_LABEL = {
    "time": "Zeitnot", "hung": "Figur eingestellt", "tactic": "Gegnerische Taktik übersehen",
    "endgame": "Endspielfehler", "other": "Positioneller Fehler",
}
TACTICAL = {"fork", "pin", "skewer", "discovered", "mate", "back_rank", "promotion", "trapped_or_overloaded"}


def n_de(x: float, d: int = 1) -> str:
    return f"{x:.{d}f}".replace(".", ",")


# ------------------------------------------------------------- Ursachen je Partie
def decisive_causes(rep: dict) -> dict:
    """Für jede nicht gewonnene Partie: Ursache des größten eigenen Fehlers."""
    err_by_game = defaultdict(list)
    for e in rep["errors"]:
        err_by_game[e["game_url"]].append(e)
    causes, examples = Counter(), defaultdict(list)
    for g in rep["games"]:
        if g["result"] == "win":
            continue
        lost = 1.0 if g["result"] == "loss" else 0.5
        errs = sorted(err_by_game.get(g["url"], []), key=lambda e: -e["loss"])
        if g["termination"] == "timeout" and (not errs or errs[0]["loss"] < 30):
            cause = "time"
        elif not errs:
            cause = "other"
        else:
            e = errs[0]
            if e["time_trouble"]:
                cause = "time"
            elif e["hung"] or e["punish_motif"] == "hanging":
                cause = "hung"
            elif e["punish_motif"] in TACTICAL:
                cause = "tactic"
            elif e["phase"] == "endgame":
                cause = "endgame"
            else:
                cause = "other"
            examples[cause].append(e)
        causes[cause] += lost
    return {"points": causes, "examples": examples}


# ------------------------------------------------------------- Schwächen
def weaknesses(rep: dict) -> list[dict]:
    S, games = rep["summary"], rep["games"]
    n = len(games)
    dc = decisive_causes(rep)
    pts = dc["points"]
    lost_total = sum(pts.values()) or 1
    out = []

    # 1) Eingestellte Figuren / gegnerische Taktik
    hung_pts = pts["hung"] + pts["tactic"]
    blunders = S["n_blunders"]
    pm = [(k, v) for k, v in S["punish_motifs"] if k != "positional"]
    top_pm = next((k for k, _ in pm if k != "hanging" and k in TACTIC_THEME), "fork")
    out.append({
        "key": "blunder_check", "cost": hung_pts,
        "title": "Figuren hängen lassen und gegnerische Drohungen übersehen",
        "why": (f"In {round(hung_pts * 2) / 2:g} von {lost_total:g} verlorenen Punkten war der entscheidende Fehler, "
                f"dass eine Figur ungedeckt stand oder du eine einfache Taktik des Gegners nicht gesehen hast. "
                f"Das ist die häufigste Ursache, und zugleich die am leichtesten abstellbare."),
        "evidence": [
            {"value": n_de(blunders / n, 1), "label": "Patzer pro Partie"},
            {"value": str(S["hung_piece_blunders"]), "label": "Patzer mit hängender Figur"},
            {"value": f"{round(100 * hung_pts / lost_total)} %", "label": "der verlorenen Punkte"},
        ],
        "fix": ("Vor jedem Zug drei Fragen (Blunder-Check): Was will der Gegner mit seinem letzten Zug? "
                "Welche meiner Figuren ist nach meinem Zug ungedeckt? Gibt es für ihn ein Schach, Schlagen oder eine Drohung? "
                f"Dazu täglich Puzzles zu „{TACTIC_THEME.get(top_pm, ('', 'Hängende Figuren'))[1]}“ und „Hängende Figuren“."),
        "example_from": sorted(dc["examples"]["hung"] + dc["examples"]["tactic"], key=lambda e: -e["loss"]),
    })

    # 2) Verpasste eigene Taktik
    mm = S["missed_motifs"]
    missed_games = len({m["game_url"] for m in rep["missed"]})
    if mm:
        top = mm[0][0]
        out.append({
            "key": "missed_tactics", "cost": S["n_missed"] / max(1, n) * 3,
            "title": "Eigene Taktiken nicht gesehen",
            "why": (f"In {missed_games} Partien hattest du einen klar gewinnenden oder stark verbessernden Zug, "
                    f"hast ihn aber nicht gespielt. Am häufigsten: {rep['motif_labels'][top]} ({mm[0][1]}×)."),
            "evidence": [
                {"value": str(S["n_missed"]), "label": "verpasste Chancen"},
                {"value": f"{missed_games}/{n}", "label": "Partien betroffen"},
                {"value": rep["motif_labels"][top], "label": "häufigstes Motiv"},
            ],
            "fix": ("Nach jedem gegnerischen Zug kurz nach Schachgeboten, Schlagzügen und Drohungen suchen (in dieser Reihenfolge). "
                    "Gezielte Puzzle-Themen: " + ", ".join(TACTIC_THEME[k][1] for k, _ in mm[:3] if k in TACTIC_THEME) + "."),
            "example_from": [m for m in rep["missed"] if m["motif"] == top] + rep["missed"],
        })

    # 3) Zeitmanagement: Rapid wie Blitz gespielt
    T = S["time_trouble"]
    base = S["rapid_base_time"] or 600
    left = S["rapid_clock_left_avg"] or 0
    nw_half, nw = S["rapid_nonwins_half_time_left"], S["rapid_nonwins"]
    fast = S["rapid_errors_fast"], S["rapid_errors_total"]
    out.append({
        "key": "time", "cost": nw_half * 0.5 + pts["time"],
        "title": "Rapid wie Blitz gespielt: die Bedenkzeit bleibt liegen",
        "why": (f"In deinen {base // 60}-Minuten-Partien hast du am Ende im Schnitt noch {_mmss(left)} auf der Uhr, "
                f"also über die Hälfte der Zeit nicht genutzt. Von {nw} nicht gewonnenen Rapid-Partien endeten {nw_half} "
                f"mit mehr als {base // 120} Minuten Restzeit. Im Schnitt nimmst du dir {n_de(S['rapid_avg_spent_all'] or 0)} s pro Zug, "
                f"{fast[0]} deiner {fast[1]} Rapid-Fehler kamen nach weniger als 5 Sekunden."),
        "evidence": [
            {"value": _mmss(left), "label": f"Restzeit von {base // 60}:00 am Partieende"},
            {"value": f"{nw_half}/{nw}", "label": "Rapid-Niederlagen/-Remis mit über halber Zeit übrig"},
            {"value": f"{n_de(S['rapid_avg_spent_all'] or 0)} s", "label": "Bedenkzeit pro Zug"},
        ],
        "fix": ("Ziel: mit 1 bis 2 Minuten Restzeit fertig werden. Die Eröffnung zügig, aber ab Zug 10 bei jedem Schlagabtausch, "
                "Schach oder angegriffener Figur bewusst 20 bis 40 Sekunden nehmen und den Blunder-Check machen. "
                "Bullet bringt dir für Rapid wenig, weil es genau das schnelle Ziehen trainiert."),
        "example_from": sorted([e for e in rep["errors"] if e["time_class"] == "rapid" and not e["time_trouble"]],
                               key=lambda e: -e["loss"]),
    })

    # 4) Endspiel / Verwertung
    E, TW = S["endgames"], S["thrown_wins"]
    out.append({
        "key": "endgame", "cost": pts["endgame"] + TW["count"] * 0.5 + TW["losses"] * 0.25,
        "title": "Gewonnene Stellungen wieder hergeben",
        "why": (f"In {TW['of_games_with_winning_position']} von {n} Partien standest du irgendwann klar auf Gewinn (über 85 % Gewinnchance), "
                f"{TW['count']} davon hast du trotzdem nicht gewonnen, {TW['losses']} sogar verloren. Nach 10 Zügen stehst du mit Weiß im Schnitt "
                f"{_pawns(S['eval_move10_by_color']['white'])} Bauern besser, holst mit Weiß aber nur {n_de(S['by_color']['white']['score'], 0)} % der Punkte. "
                f"Aus Endspielen mit Gewinnstellung holst du {n_de(E['winning_entries']['score'] or 0, 0)} % der Punkte."),
        "evidence": [
            {"value": f"{TW['count']}/{TW['of_games_with_winning_position']}", "label": "Gewinnstellungen verschenkt"},
            {"value": _pawns(S['eval_move10_by_color']['white']), "label": "Stellung nach Zug 10 mit Weiß"},
            {"value": f"{S['stalemates_given']}", "label": "Patt aus Gewinnstellung"},
        ],
        "fix": ("Wenn du klar besser stehst, umschalten auf Sicherheit: zuerst fragen, was der Gegner noch drohen kann, "
                "Figuren tauschen statt Bauern jagen, König in Sicherheit, im Endspiel König aktivieren und Freibauern laufen lassen. "
                "Die Grundmattführungen und Patt-Fallen einmal sauber lernen."),
        "example_from": sorted([e for e in rep["errors"] if e["eval_before"] >= 300], key=lambda e: -e["loss"]),
    })

    # 5) Eröffnung: schwache Zeile (erste Züge) oder Eröffnungsfamilie mit schlechter Stellung nach Zug 10
    lines = [l for l in S["first_moves"] if l["n"] >= 5]
    bad_lines = sorted([l for l in lines if l["score"] < 45], key=lambda l: l["score"])
    best_line = max(lines, key=lambda l: l["score"]) if lines else None
    fams = [o for o in S["openings"] if o["n"] >= 4 and o["avg_eval_move10"] is not None
            and o["avg_eval_move10"] < -50 and o["score"] < 55]
    if bad_lines:
        b = bad_lines[0]
        side = "Weiß" if b["color"] == "white" else "Schwarz"
        out.append({
            "key": "opening", "cost": (0.5 - b["score"] / 100) * b["n"] * 2 + 2,
            "title": f"Mit {side} gegen {b['line'].split(' ')[0]}: kein Plan aus der Eröffnung",
            "why": (f"Nach {b['line']} holst du nur {n_de(b['score'], 0)} % der Punkte ({b['n']} Partien)"
                    + (f", gegen {best_line['line']} dagegen {n_de(best_line['score'], 0)} %" if best_line and best_line is not b else "")
                    + ". " + (" ".join(f"{o['opening']}: nach 10 Zügen im Schnitt {_pawns(o['avg_eval_move10'])} Bauern, "
                                        f"{n_de(o['score'], 0)} % der Punkte." for o in fams[:2]))),
            "evidence": [{"value": f"{n_de(b['score'], 0)} %", "label": f"Punkte nach {b['line']} ({b['n']} Partien)"}]
                        + ([{"value": f"{n_de(best_line['score'], 0)} %", "label": f"zum Vergleich nach {best_line['line']}"}] if best_line else [])
                        + [{"value": _pawns(o["avg_eval_move10"]), "label": f"nach Zug 10 in {o['opening']}"} for o in fams[:1]],
            "fix": ("Gegen 1.d4 ein einfaches System lernen, das zu deiner Caro-Kann passt: die Slawische Verteidigung (1.d4 d5 2.c4 c6) "
                    "mit festen Ideen (Läufer nach f5 oder g4 vor e6, Bauernkette d5/c6, Durchbruch mit ...e5 oder ...c5). "
                    "Gegen London und Colle zuerst ...Lf5 und ...e6, dann ...c5."),
            "example_from": sorted([e for e in rep["errors"] if e["phase"] == "opening" and e["color"] == b["color"]],
                                   key=lambda e: -e["loss"]),
        })

    out.sort(key=lambda w: -w["cost"])
    out = out[:5]
    used = set()
    for w in out:
        ex = next((e for e in w.pop("example_from") if e["game_url"] not in used and e.get("best_uci")), None)
        if ex:
            used.add(ex["game_url"])
            w["example"] = {**{k: ex[k] for k in ("fen", "played_uci", "best_uci", "game_url", "color")},
                            "caption": f"Zug {ex['move_no']}: gespielt {ex['played']} (rot), besser {ex['best']} (grün)."}
        w["cost"] = round(w["cost"], 2)
    return out


# ------------------------------------------------------------- Übungsstellungen
def positions(rep: dict, limit: int = 18) -> list[dict]:
    picks, used = [], Counter()

    def add(e: dict, cat: str, q: str, note: str = "") -> None:
        if used[e["game_url"]] >= 1 or not e.get("best_uci") or len(picks) >= limit:
            return
        used[e["game_url"]] += 1
        picks.append({**{k: e[k] for k in ("fen", "played", "played_uci", "best", "best_uci", "pv", "game_url", "date",
                                            "time_class", "color", "opponent", "move_no", "phase", "eval_before",
                                            "eval_after")}, "category": cat, "question": q, "note": note})

    labels = rep["motif_labels"]
    # verpasste Taktik, nach Motiv gemischt
    by_motif = defaultdict(list)
    for m in rep["missed"]:
        by_motif[m["motif"]].append(m)
    for _ in range(3):
        for motif, lst in sorted(by_motif.items(), key=lambda kv: -len(kv[1])):
            while lst:
                m = lst.pop(0)
                if used[m["game_url"]] == 0:
                    add(m, "Taktik finden", "Hier gibt es einen starken Zug. Finde ihn.", f"Motiv: {labels[motif]}.")
                    break
            if len(picks) >= 8:
                break
    # eigene Patzer: was droht?
    for e in rep["errors"]:
        if e["cls"] == "blunder" and e["phase"] != "endgame" and not e["time_trouble"] and len(picks) < 14:
            add(e, "Blunder-Check", "Du hast hier gepatzt. Welcher Zug ist sicher, und was hätte dein Zug zugelassen?",
                f"Bestrafung: {' '.join(e['punish'])}." if e["punish"] else "")
    for e in rep["errors"]:
        if e["phase"] == "endgame":
            add(e, "Endspiel", "Endspiel: Finde den Plan, der die Stellung hält oder gewinnt.")
    return picks


# ------------------------------------------------------------- Wochenplan
def plan(weak: list[dict], rep: dict) -> list[dict]:
    S = rep["summary"]
    keys = [w["key"] for w in weak]
    mm = [k for k, _ in S["missed_motifs"] if k in TACTIC_THEME][:3] or ["fork", "pin", "hanging"]
    pm = [k for k, _ in S["punish_motifs"] if k in TACTIC_THEME][:2] or ["hanging"]
    t = lambda k: TACTIC_THEME[k]  # noqa: E731
    days = [
        {"day": "Montag", "focus": "Blunder-Check", "tasks": [
            {"text": f"Puzzles „{t('hanging')[1]}“ (langsam, jede Lösung zu Ende rechnen)", "min": 20, "link": LICHESS + t("hanging")[0]},
            {"text": "Die Übungsstellungen „Blunder-Check“ unten lösen, ohne Brett zu bewegen", "min": 15},
            {"text": "Eine Rapid-Partie 15+10, vor jedem Zug laut die drei Blunder-Fragen", "min": 30}]},
        {"day": "Dienstag", "focus": f"Taktik: {t(mm[0])[1]}", "tasks": [
            {"text": f"Puzzles „{t(mm[0])[1]}“", "min": 25, "link": LICHESS + t(mm[0])[0]},
            {"text": f"Puzzles „{t(mm[1] if len(mm) > 1 else 'pin')[1]}“", "min": 15, "link": LICHESS + t(mm[1] if len(mm) > 1 else 'pin')[0]},
            {"text": "Übungsstellungen „Taktik finden“ unten", "min": 10}]},
        {"day": "Mittwoch", "focus": "Endspiel-Grundlagen", "tasks": [
            {"text": "Lichess Practice: Mattführungen und Bauernendspiele (Opposition, Quadratregel)", "min": 25, "link": "https://lichess.org/practice"},
            {"text": "Puzzles „Endspiel“ (gewonnene Stellungen sauber verwerten)", "min": 15, "link": LICHESS + "endgame"},
            {"text": "Übungsstellungen „Endspiel“ unten, gegen den Computer ausspielen", "min": 10}]},
        {"day": "Donnerstag", "focus": "Eröffnung festigen", "tasks": [
            {"text": "Schwarz gegen 1.d4: Grundideen der Slawischen Verteidigung (Caro-Kann-Struktur mit c6/d5) in einer kostenlosen Lichess-Studie", "min": 25, "link": "https://lichess.org/study/search?q=slav+defense"},
            {"text": "Deine letzten 5 Partien nach 1.d4 bis Zug 12 nachspielen: wo war die Stellung schon schlechter, und warum?", "min": 20}]},
        {"day": "Freitag", "focus": f"Taktik: {t(pm[0])[1]} des Gegners erkennen", "tasks": [
            {"text": f"Puzzles „{t(pm[0])[1]}“", "min": 20, "link": LICHESS + t(pm[0])[0]},
            {"text": "Puzzles „Verteidigung“ (Drohungen des Gegners abwehren)", "min": 15, "link": LICHESS + "defensiveMove"},
            {"text": "Eine Rapid-Partie 15+10", "min": 30}]},
        {"day": "Samstag", "focus": "Spielen und analysieren", "tasks": [
            {"text": "Zwei Rapid-Partien 10+5 mit Zeitregel: bei Schach, Schlagen oder Angriff mindestens 20 Sekunden", "min": 40},
            {"text": "Beide Partien selbst analysieren, erst danach die Engine: wo war der Wendepunkt?", "min": 25}]},
        {"day": "Sonntag", "focus": "Wiederholung und Puzzle Rush", "tasks": [
            {"text": "Alle Übungsstellungen der Woche, die du falsch hattest, noch einmal", "min": 15},
            {"text": "Puzzle Storm/Rush als Spaßtest, danach ruhige Puzzles „Matt in 2“", "min": 20, "link": LICHESS + "mateIn2"}]},
    ]
    if "time" in keys[:3]:
        days[5]["tasks"].append({"text": "Bullet höchstens als 5-Minuten-Aufwärmen", "min": 0})
    return days


def build(rep: dict) -> dict:
    S, games = rep["summary"], rep["games"]
    weak = weaknesses(rep)
    n = len(games)
    rapid = S["by_time_class"].get("rapid", {})
    bullet = S["by_time_class"].get("bullet", {})
    last = {tc: next((g["rating"] for g in sorted(games, key=lambda g: -g["end_time"]) if g["time_class"] == tc), None)
            for tc in ("rapid", "bullet")}
    worst_phase = max(("opening", "middlegame", "endgame"), key=lambda p: S["by_phase"][p]["blunders_per_100"])
    phase_de = {"opening": "Eröffnung", "middlegame": "Mittelspiel", "endgame": "Endspiel"}
    dates = sorted(g["date"] for g in games)
    return {
        "headline": (f"{weak[0]['evidence'][2]['value']} deiner verlorenen Punkte kosten hängende Figuren und übersehene Drohungen"
                     if weak and weak[0]["key"] == "blunder_check" else (weak[0]["title"] if weak else "Deine Partien im Überblick")),
        "lede": (f"{n} Partien vom {_de_date(dates[0])} bis {_de_date(dates[-1])}, jeder Zug mit Stockfish 19 bewertet. "
                 f"In {S['thrown_wins']['of_games_with_winning_position']} Partien standest du klar auf Gewinn. Was fehlt, ist kein Eröffnungswissen, "
                 f"sondern ein Sicherheitscheck vor jedem Zug und die Ruhe, deine Bedenkzeit dafür zu nutzen."),
        "kpis": [
            {"value": f"{n_de(S['overall']['score'], 0)} %", "label": f"Punkte ({S['overall']['w']} S, {S['overall']['d']} R, {S['overall']['l']} N)"},
            {"value": n_de(S["n_blunders"] / n, 1), "label": "Patzer pro Partie"},
            {"value": f"{n_de(rapid.get('accuracy') or 0)} %", "label": f"Genauigkeit Rapid · Wertung {last['rapid']}"},
            {"value": f"{n_de(bullet.get('accuracy') or 0)} %", "label": f"Genauigkeit Bullet · Wertung {last['bullet']}"},
        ],
        "weaknesses": weak,
        "plan_intro": ("Etwa 45 bis 70 Minuten pro Tag, kostenlos mit Lichess-Puzzles und deinen eigenen Stellungen. "
                       "Die Reihenfolge folgt den Schwächen oben. Nach 2 bis 3 Wochen die Analyse neu laufen lassen und vergleichen."),
        "plan": plan(weak, rep),
        "positions": positions(rep),
        "phase_heading": f"Die meisten Patzer passieren im {phase_de[worst_phase]}",
        "motif_heading": "Welche Taktik dir entgeht",
        "time_heading": "Zeit",
        "time_text": (f"Echte Zeitnot ist selten ({S['time_trouble']['moves_in_trouble']} von "
                      f"{S['time_trouble']['moves_in_trouble'] + S['time_trouble']['moves_normal']} Zügen), dort patzt du aber fast doppelt so oft. "
                      f"Das größere Problem ist das Gegenteil: In Rapid bleiben im Schnitt {_mmss(S['rapid_clock_left_avg'] or 0)} Minuten ungenutzt. "
                      f"Bullet und Rapid spielst du gleich genau, Rapid ist bei dir also eher Blitz mit Puffer."),
        "opening_heading": "Eröffnungen",
        "endgame_heading": "Endspiel und Verwertung",
        "endgame_text": (f"Deine Endspieltechnik selbst ist ordentlich ({n_de(S['by_phase']['endgame']['accuracy'] or 0)} % Genauigkeit, "
                         f"{n_de(S['by_phase']['endgame']['blunders_per_100'])} Patzer pro 100 Züge). Verschenkt wird meist früher: "
                         f"{S['thrown_wins']['count']} Partien mit klarer Gewinnstellung endeten ohne Sieg. Umgekehrt hast du "
                         f"{S['comebacks']} Partien aus klar verlorener Stellung noch gewonnen, auf deinem Niveau kippen Partien oft mehrmals."),
        "rating_caption": _rating_caption(games),
        "method": (f"Partien über die öffentliche Chess.com-API geladen, jede Stellung mit Stockfish 19 (150.000 Knoten, etwa Tiefe 16 bis 18) bewertet "
                   f"und mit den Skripten aus dem Paket chesscoach ausgewertet. Stand: {_de_date(rep['generated'][:10])}."),
    }


def _mmss(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def _pawns(cp: float | None) -> str:
    if cp is None:
        return "–"
    return ("+" if cp >= 0 else "−") + n_de(abs(cp) / 100)


def _rating_caption(games: list[dict]) -> str:
    parts = []
    for tc, name in (("rapid", "Rapid"), ("bullet", "Bullet")):
        g = sorted((x for x in games if x["time_class"] == tc), key=lambda x: x["end_time"])
        if len(g) >= 2:
            d = g[-1]["rating"] - g[0]["rating"]
            parts.append(f"{name} {g[0]['rating']} → {g[-1]['rating']} ({'+' if d >= 0 else '−'}{abs(d)})")
    return "Chess.com-Wertung nach jeder Partie: " + ", ".join(parts) + "."


def _de_date(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{int(d)}.{int(m)}.{y}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", default="data/report.json")
    ap.add_argument("--out", default="data/coach.json")
    args = ap.parse_args()
    rep = json.loads(Path(args.report).read_text())
    coach = build(rep)
    Path(args.out).write_text(json.dumps(coach, indent=1, ensure_ascii=False))
    print(f"{len(coach['weaknesses'])} Schwächen, {len(coach['positions'])} Stellungen -> {args.out}")


if __name__ == "__main__":
    main()
