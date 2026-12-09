"""Texte d'un fragment modifié à la main.

La lecture d'origine reste dans `texte_lu`. Elle se rétablit d'un geste. Quand la page est relue,
la correction suit le nouveau fragment qui ressemble le plus à l'ancienne lecture.
"""

from __future__ import annotations

import json
import time
import unicodedata
from difflib import SequenceMatcher

from . import db

SEUIL_REPORT = 0.75  # ressemblance minimale entre l'ancienne lecture et la nouvelle


def _propre(texte: str) -> str:
    lignes = unicodedata.normalize("NFC", texte or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(ligne.rstrip() for ligne in lignes).strip()


def fiche(cx, fragment_id: int) -> dict:
    f = cx.execute("SELECT id, texte, texte_lu FROM fragments WHERE id=?", (fragment_id,)).fetchone()
    if not f:
        raise KeyError(f"fragment inconnu : {fragment_id}")
    return {"id": f["id"], "texte": f["texte"], "texte_lu": f["texte_lu"], "modifie": f["texte_lu"] is not None}


def modifier(cx, fragment_id: int, texte: str) -> dict:
    """Remplace le texte du fragment. La première modification garde la lecture d'origine."""
    texte = _propre(texte)
    if not texte:
        raise ValueError("texte vide, le fragment garde son texte")
    f = cx.execute("SELECT texte, texte_lu FROM fragments WHERE id=?", (fragment_id,)).fetchone()
    if not f:
        raise KeyError(f"fragment inconnu : {fragment_id}")
    if texte == f["texte"]:
        return {**fiche(cx, fragment_id), "change": False}
    if texte == f["texte_lu"]:  # le texte retapé est la lecture d'origine
        return retablir(cx, fragment_id)
    maintenant = time.time()
    cx.execute("""UPDATE fragments SET texte_lu=COALESCE(texte_lu, texte),
                  confiance_lue=CASE WHEN texte_lu IS NULL THEN confiance_lecture ELSE confiance_lue END,
                  texte=?, confiance_lecture=1, maj=? WHERE id=?""", (texte, maintenant, fragment_id))
    cx.execute("INSERT INTO corrections(fragment_id, axe, avant, apres, le) VALUES (?, 'texte', ?, ?, ?)",
               (fragment_id, f["texte"], texte, maintenant))
    db.journal(cx, "texte", json.dumps({"fragment": fragment_id}))
    cx.commit()
    return {**fiche(cx, fragment_id), "change": True}


def retablir(cx, fragment_id: int) -> dict:
    """Rend la lecture d'origine au fragment."""
    f = cx.execute("SELECT texte, texte_lu FROM fragments WHERE id=?", (fragment_id,)).fetchone()
    if not f:
        raise KeyError(f"fragment inconnu : {fragment_id}")
    if f["texte_lu"] is None:
        return {**fiche(cx, fragment_id), "change": False}
    maintenant = time.time()
    cx.execute("""UPDATE fragments SET texte=texte_lu, confiance_lecture=COALESCE(confiance_lue, confiance_lecture),
                  texte_lu=NULL, confiance_lue=NULL, maj=? WHERE id=?""", (maintenant, fragment_id))
    cx.execute("INSERT INTO corrections(fragment_id, axe, avant, apres, le) VALUES (?, 'texte', ?, ?, ?)",
               (fragment_id, f["texte"], f["texte_lu"], maintenant))
    db.journal(cx, "texte_retabli", json.dumps({"fragment": fragment_id}))
    cx.commit()
    return {**fiche(cx, fragment_id), "change": True}


# --- Relecture d'une page ---------------------------------------------------------------

def relever(cx, page_id: str) -> list[dict]:
    """Ce que l'utilisateur a posé sur les fragments d'une page (texte modifié, étiquettes), avant leur remplacement."""
    sortie = []
    for f in cx.execute("SELECT id, texte, texte_lu FROM fragments WHERE page_id=? ORDER BY ordre", (page_id,)).fetchall():
        etiquettes = [dict(e) for e in cx.execute(
            "SELECT axe, valeur, libelle, le FROM etiquettes WHERE fragment_id=? AND origine=?", (f["id"], db.ORIGINE))]
        if f["texte_lu"] is not None or etiquettes:
            sortie.append({"id": f["id"], "texte": f["texte"], "texte_lu": f["texte_lu"], "etiquettes": etiquettes})
    return sortie


def _cle(texte: str) -> str:
    return " ".join(_propre(texte).lower().split())


def reporter(cx, page_id: str, releves: list[dict]) -> dict:
    """Rattache chaque relevé au nouveau fragment le plus proche de l'ancienne lecture.

    Une correction de texte sans fragment proche part au journal avec son texte. Elle n'est pas perdue.
    """
    stats = {"reportes": 0, "non_reportes": 0}
    if not releves:
        return stats
    nouveaux = cx.execute("SELECT id, texte, confiance_lecture FROM fragments WHERE page_id=? ORDER BY ordre",
                          (page_id,)).fetchall()
    paires = []
    for i, r in enumerate(releves):
        ancienne = _cle(r["texte_lu"] if r["texte_lu"] is not None else r["texte"])
        for n in nouveaux:
            score = SequenceMatcher(None, ancienne, _cle(n["texte"])).ratio()
            if score >= SEUIL_REPORT:
                paires.append((score, i, n["id"]))
    pris, places = set(), {}
    for score, i, nid in sorted(paires, key=lambda p: -p[0]):
        if i not in places and nid not in pris:
            places[i] = nid
            pris.add(nid)
    lus = {n["id"]: n for n in nouveaux}
    maintenant = time.time()
    for i, r in enumerate(releves):
        nid = places.get(i)
        if nid is None:
            if r["texte_lu"] is not None:
                stats["non_reportes"] += 1
                db.journal(cx, "texte_non_reporte", json.dumps(
                    {"page": page_id, "ancien_fragment": r["id"], "texte": r["texte"], "lecture": r["texte_lu"]},
                    ensure_ascii=False))
            continue
        if r["texte_lu"] is not None and r["texte"] != lus[nid]["texte"]:
            cx.execute("""UPDATE fragments SET texte_lu=texte, confiance_lue=confiance_lecture, texte=?,
                          confiance_lecture=1, maj=? WHERE id=?""", (r["texte"], maintenant, nid))
            cx.execute("UPDATE corrections SET fragment_id=? WHERE fragment_id=? AND axe='texte'", (nid, r["id"]))
        for e in r["etiquettes"]:
            cx.execute("""INSERT OR REPLACE INTO etiquettes(fragment_id, axe, valeur, libelle, origine, le)
                          VALUES (?,?,?,?,?,?)""", (nid, e["axe"], e["valeur"], e["libelle"], db.ORIGINE, e["le"]))
        if len(r["etiquettes"]) == 2:
            cx.execute("UPDATE fragments SET etat='valide', maj=? WHERE id=?", (maintenant, nid))
        stats["reportes"] += 1
    if stats["reportes"] or stats["non_reportes"]:
        db.journal(cx, "texte_report", json.dumps({"page": page_id, **stats}))
    return stats
