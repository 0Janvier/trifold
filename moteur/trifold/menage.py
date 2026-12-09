"""Ménage local sur les fragments déjà lus : bruit de découpage et nature (tâche, rendez-vous).

Règles sur le texte seul. Aucune image n'est relue, rien ne quitte le Mac, rien n'est supprimé.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime

from . import db

_MOT = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿŒœ]{3,}")
_DOUTE = re.compile(r"\S*\[\?\]\S*")
MOIS = {"janv": 1, "fev": 2, "févr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "aout": 8,
        "août": 8, "sept": 9, "oct": 10, "nov": 11, "dec": 12, "déc": 12}
_DATE_NUM = re.compile(r"\b(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?\b")
_DATE_MOIS = re.compile(r"\b(\d{1,2})(?:er)?\s+(" + "|".join(MOIS) + r")[a-zéû]*\.?(?:\s+(\d{4}))?\b", re.I)
_HEURE = re.compile(r"\b(\d{1,2})\s*(?:h|H|:)\s*(\d{2})?\b")
_MOT_RDV = re.compile(r"\b(rdv|rendez-vous|r\.d\.v|réunion|reunion|rencontre|audience|déjeuner|dejeuner|dîner|diner)\b", re.I)


def est_bruit(texte: str) -> bool:
    """Moins de deux mots lisibles de trois lettres : reste du découpage (« A », « ↳ », « 12 h 10 »)."""
    propre = _DOUTE.sub(" ", texte or "")
    return len(_MOT.findall(propre)) < 2


def marquer_bruit(cx) -> int:
    """Fragments sans tâche ni rendez-vous et sans texte lisible, état « bruit ». Ils restent cherchables."""
    n = 0
    for f in cx.execute("""SELECT id, texte FROM fragments f WHERE etat IN ('a_classer', 'a_trier', 'auto')
                           AND NOT EXISTS (SELECT 1 FROM taches t WHERE t.fragment_id=f.id)
                           AND NOT EXISTS (SELECT 1 FROM rdv r WHERE r.fragment_id=f.id)
                           AND NOT EXISTS (SELECT 1 FROM etiquettes e WHERE e.fragment_id=f.id AND e.origine=?)""", (db.ORIGINE,)
                        ).fetchall():
        if est_bruit(f["texte"]):
            cx.execute("UPDATE fragments SET etat='bruit', maj=? WHERE id=?", (time.time(), f["id"]))
            n += 1
    cx.commit()
    return n


def _annee(jour: int, mois: int, annee: str | None, ecrite: date) -> date | None:
    """Sans année écrite, l'année qui place la date au plus près de la page."""
    try:
        if annee:
            a = int(annee)
            return date(a + 2000 if a < 100 else a, mois, jour)
        return min((date(ecrite.year + k, mois, jour) for k in (-1, 0, 1)), key=lambda d: abs((d - ecrite).days))
    except ValueError:
        return None


def _objet(reste: str, texte: str, ligne: str, sujet: str) -> str:
    def lisible(s: str) -> str:
        s = re.sub(r"[\s|/·•—–→:,.\-]+", " ", _DOUTE.sub(" ", s)).strip()
        return s if _MOT.findall(_MOT_RDV.sub(" ", s)) else ""

    if lisible(reste):
        return lisible(reste)
    for autre in texte.splitlines():  # première autre ligne lisible du fragment
        if autre.strip() != ligne.strip() and lisible(autre):
            return lisible(autre)
    return sujet.strip() or "Rendez-vous"


def trouver_rdv(texte: str, ecrite: date, sujet: str = "") -> dict | None:
    """Une date à venir (après le jour de la page) avec une heure sur la même ligne, ou avec un mot de
    rendez-vous. Une date égale ou antérieure au jour de la page est celle d'une réunion déjà tenue."""
    for ligne in texte.splitlines():
        quand = None
        m = _DATE_NUM.search(ligne)
        if m and 1 <= int(m.group(2)) <= 12:
            quand = _annee(int(m.group(1)), int(m.group(2)), m.group(3), ecrite)
        else:
            m = _DATE_MOIS.search(ligne)
            if m:
                cle = next((k for k in MOIS if m.group(2).lower().startswith(k)), None)
                quand = _annee(int(m.group(1)), MOIS[cle], m.group(3), ecrite) if cle else None
        if not quand or quand <= ecrite:
            continue
        reste = ligne[:m.start()] + ligne[m.end():]
        h = _HEURE.search(reste)
        heure = None
        if h and int(h.group(1)) < 24 and (h.group(2) is None or int(h.group(2)) < 60):
            heure = f"{int(h.group(1)):02d}:{int(h.group(2) or 0):02d}"
        if not heure and not _MOT_RDV.search(texte):
            continue
        objet = _objet(reste.replace(h.group(0), " ") if h else reste, texte, ligne, sujet)
        return {"date": quand.isoformat(), "heure": heure, "objet": objet[:80]}
    return None


def natures(cx) -> dict:
    """Retrouve la nature des fragments lus avant la 0.2 ou par Vision. Ne touche pas à une nature déjà posée
    autrement qu'« information », ni aux fragments écartés comme bruit."""
    stats = {"taches": 0, "rdv": 0}
    maintenant = time.time()
    cur = cx.execute("""UPDATE fragments SET nature='tache', maj=? WHERE nature='information' AND etat != 'bruit'
                        AND EXISTS (SELECT 1 FROM taches t WHERE t.fragment_id=fragments.id)""", (maintenant,))
    stats["taches"] = cur.rowcount
    for f in cx.execute("""SELECT f.id, f.texte, f.sujet, p.ecrite_le FROM fragments f JOIN pages p ON p.id=f.page_id
                           WHERE f.nature='information' AND f.etat != 'bruit'
                           AND NOT EXISTS (SELECT 1 FROM rdv r WHERE r.fragment_id=f.id)""").fetchall():
        ecrite = datetime.fromtimestamp(f["ecrite_le"]).date() if f["ecrite_le"] else date.today()
        r = trouver_rdv(f["texte"], ecrite, f["sujet"] or "")
        if not r:
            continue
        cx.execute("INSERT INTO rdv(fragment_id, objet, date, heure, duree_min, etat, maj) VALUES (?,?,?,?,60,'propose',?)",
                   (f["id"], r["objet"], r["date"], r["heure"], maintenant))
        cx.execute("UPDATE fragments SET nature='rdv', maj=? WHERE id=?", (maintenant, f["id"]))
        stats["rdv"] += 1
    db.journal(cx, "natures", str(stats))
    cx.commit()
    return stats
