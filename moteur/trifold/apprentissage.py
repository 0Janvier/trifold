"""Apprentissage par les validations et corrections de l'utilisateur.

Chaque geste (valider ou corriger) est consigné dans `corrections` (avant = proposition en tête,
après = choix de l'utilisateur). On en tire trois choses : des alias (mots → dossier ou thème), des lieux
(GPS → dossier) et le poids de chaque signal (part de bons classements où il a pesé).
"""

from __future__ import annotations

import json
import time
from collections import Counter

from . import db
from .db import POIDS_INITIAUX
from .referentiel import mots

MAX_ALIAS_PAR_GESTE = 4


def etiqueter(cfg, cx, ref, fragment_id: int, axe: str, valeur: str) -> None:
    """Pose l'étiquette de l'utilisateur, consigne le geste et apprend."""
    tete = cx.execute("SELECT valeur, explication FROM propositions WHERE fragment_id=? AND axe=? ORDER BY rang LIMIT 1",
                      (fragment_id, axe)).fetchone()
    avant = tete["valeur"] if tete else None
    from .classement import Classeur
    libelle = Classeur(cfg, cx, ref)._libelle(axe, valeur)
    cx.execute("""INSERT INTO etiquettes(fragment_id, axe, valeur, libelle, origine, le) VALUES (?,?,?,?, ?, ?)
                  ON CONFLICT(fragment_id, axe) DO UPDATE SET valeur=excluded.valeur, libelle=excluded.libelle,
                  origine=excluded.origine, le=excluded.le""", (fragment_id, axe, valeur, libelle, db.ORIGINE, time.time()))
    cx.execute("INSERT INTO corrections(fragment_id, axe, avant, apres, le) VALUES (?,?,?,?,?)",
               (fragment_id, axe, avant, valeur, time.time()))
    # Poids des signaux : ceux qui ont porté la proposition de tête sont jugés sur le résultat.
    if tete:
        juste = int(avant == valeur)
        for signal in json.loads(tete["explication"] or "{}"):
            cx.execute("UPDATE poids_signaux SET justes=justes+?, total=total+1 WHERE signal=?", (juste, signal))
    _apprendre_alias(cx, fragment_id, axe, valeur)
    _apprendre_lieu(cx, fragment_id, axe, valeur)
    # Les tâches suivent le dossier retenu ; le fragment passe en « valide » quand les deux axes sont posés.
    n = cx.execute("SELECT COUNT(*) FROM etiquettes WHERE fragment_id=? AND origine=?", (fragment_id, db.ORIGINE)).fetchone()[0]
    if n == 2:
        cx.execute("UPDATE fragments SET etat='valide', maj=? WHERE id=?", (time.time(), fragment_id))
    db.journal(cx, "etiquette", json.dumps({"fragment": fragment_id, "axe": axe, "avant": avant, "apres": valeur}))
    cx.commit()


def valider_tout(cfg, cx, ref, fragment_id: int) -> None:
    """Confirme les deux propositions de tête."""
    for axe in ("dossier", "theme"):
        r = cx.execute("SELECT valeur FROM propositions WHERE fragment_id=? AND axe=? ORDER BY rang LIMIT 1",
                       (fragment_id, axe)).fetchone()
        if r:
            etiqueter(cfg, cx, ref, fragment_id, axe, r["valeur"])


def _apprendre_alias(cx, fragment_id: int, axe: str, valeur: str) -> None:
    """Les mots rares du fragment deviennent des alias de la valeur choisie."""
    f = cx.execute("SELECT texte, sujet, personnes FROM fragments WHERE id=?", (fragment_id,)).fetchone()
    if not f or valeur == "aucun":
        return
    texte = f"{f['texte']} {f['sujet'] or ''} {' '.join(json.loads(f['personnes'] or '[]'))}"
    candidats = mots(texte)
    if not candidats:
        return
    # Rareté : un mot présent dans beaucoup de fragments n'aide pas à départager.
    freq = Counter()
    for terme in candidats:
        freq[terme] = cx.execute("SELECT COUNT(*) FROM fragments_fts WHERE fragments_fts MATCH ?",
                                 (f'"{terme}"',)).fetchone()[0]
    for terme, _ in sorted(freq.items(), key=lambda x: (x[1], -len(x[0])))[:MAX_ALIAS_PAR_GESTE]:
        cx.execute("""INSERT INTO alias(terme, axe, valeur, poids, vu) VALUES (?,?,?,1,1)
                      ON CONFLICT(terme, axe, valeur) DO UPDATE SET vu=vu+1, poids=MIN(3, poids+0.5)""",
                   (terme, axe, valeur))
        # Un alias contredit perd du poids.
        cx.execute("UPDATE alias SET poids=MAX(0.2, poids-0.5) WHERE terme=? AND axe=? AND valeur != ?",
                   (terme, axe, valeur))


def _apprendre_lieu(cx, fragment_id: int, axe: str, valeur: str) -> None:
    p = cx.execute("SELECT p.lat, p.lon FROM pages p JOIN fragments f ON f.page_id=p.id WHERE f.id=?",
                   (fragment_id,)).fetchone()
    if not p or p["lat"] is None or axe != "dossier" or valeur == "aucun":
        return
    nom = f"{round(p['lat'], 3)},{round(p['lon'], 3)}"
    cx.execute("""INSERT INTO lieux(nom, lat, lon, axe, valeur, vu) VALUES (?,?,?,?,?,1)
                  ON CONFLICT(nom) DO UPDATE SET vu=CASE WHEN valeur=excluded.valeur THEN vu+1 ELSE 1 END,
                  valeur=excluded.valeur, axe=excluded.axe""", (nom, p["lat"], p["lon"], axe, valeur))


def recalculer_poids(cx) -> dict[str, float]:
    """Poids = poids initial × (0,5 + précision lissée). Borné entre 0,3 et 2 fois l'initial."""
    sortie = {}
    for r in cx.execute("SELECT signal, justes, total FROM poids_signaux").fetchall():
        base = POIDS_INITIAUX.get(r["signal"], 1.0)
        precision = (r["justes"] + 2) / (r["total"] + 4)
        p = max(0.3 * base, min(2 * base, base * (0.5 + precision)))
        cx.execute("UPDATE poids_signaux SET poids=? WHERE signal=?", (round(p, 3), r["signal"]))
        sortie[r["signal"]] = round(p, 3)
    db.journal(cx, "poids", json.dumps(sortie))
    cx.commit()
    return sortie


def precision(cx, derniers: int = 50) -> dict:
    """Part des propositions de tête confirmées par l'utilisateur, sur ses derniers gestes."""
    sortie = {}
    for axe in ("dossier", "theme"):
        rows = cx.execute("SELECT COALESCE(avant = apres, 0) AS ok FROM corrections WHERE axe=? ORDER BY id DESC LIMIT ?",
                          (axe, derniers)).fetchall()
        sortie[axe] = {"gestes": len(rows), "precision": round(sum(r["ok"] for r in rows) / len(rows), 3) if rows else None}
    return sortie
