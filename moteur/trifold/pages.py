"""Enregistrement d'une page, quelle que soit sa source. Empreinte et doublons."""

from __future__ import annotations

import time

from PIL import Image

SEUIL_DOUBLON = 6  # bits de différence sur 64


def empreinte(img: Image.Image) -> str:
    """dHash 64 bits sur l'image en niveaux de gris, 9 × 8."""
    g = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = g.tobytes()
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
    return f"{bits:016x}"


def distance(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def nettete(img: Image.Image) -> float:
    import numpy as np
    import cv2
    g = np.asarray(img.convert("L"))
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def chercher_doublon(cx, doc_id: str, emp: str) -> str | None:
    for r in cx.execute("SELECT id, empreinte FROM pages WHERE document_id != ? AND empreinte IS NOT NULL "
                        "AND doublon_de IS NULL", (doc_id,)):
        if distance(r["empreinte"], emp) <= SEUIL_DOUBLON:
            return r["id"]
    return None


def enregistrer_page(cfg, cx, doc_id: str, numero: int, image: Image.Image | None, *, ecrite_le=None,
                     heure_fiable=False, lat=None, lon=None, texte_tape="", controle_doublon=False) -> bool:
    """Crée ou met à jour une page. Rend True si elle est nouvelle ou a changé."""
    pid = f"{doc_id}:{numero}"
    emp = empreinte(image) if image is not None else None
    ancienne = cx.execute("SELECT empreinte FROM pages WHERE id=?", (pid,)).fetchone()
    if ancienne and ancienne["empreinte"] == emp:
        return False
    chemin = None
    if image is not None:
        nom = pid.replace(":", "_").replace("/", "_") + ".png"
        chemin = cfg.pages / nom
        image.save(chemin, optimize=True)
    doublon = chercher_doublon(cx, doc_id, emp) if (controle_doublon and emp) else None
    etat = "a_lire" if (image is not None or texte_tape) else "vide"
    if doublon:
        # La version la plus nette reste la page de référence.
        autre = cx.execute("SELECT image FROM pages WHERE id=?", (doublon,)).fetchone()
        try:
            plus_nette = nettete(image) > nettete(Image.open(autre["image"]))
        except Exception:
            plus_nette = False
        if plus_nette:
            cx.execute("UPDATE pages SET doublon_de=?, etat='doublon' WHERE id=?", (pid, doublon))
            doublon = None
        else:
            etat = "doublon"
    if ancienne and etat != "a_lire":
        # Page devenue vide ou doublon : ses fragments partent, les textes modifiés à la main vont au journal.
        # Une page à relire garde ses fragments jusqu'à la relecture, qui reporte les corrections.
        from . import edition
        releves = edition.relever(cx, pid)
        cx.execute("DELETE FROM fragments WHERE page_id=?", (pid,))
        edition.reporter(cx, pid, releves)
    cx.execute("""INSERT INTO pages(id, document_id, numero, image, ecrite_le, heure_fiable, lat, lon, empreinte,
                  doublon_de, texte_tape, etat, maj) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                  ON CONFLICT(id) DO UPDATE SET image=excluded.image, ecrite_le=excluded.ecrite_le,
                  heure_fiable=excluded.heure_fiable, lat=excluded.lat, lon=excluded.lon, empreinte=excluded.empreinte,
                  doublon_de=excluded.doublon_de, texte_tape=excluded.texte_tape, etat=excluded.etat,
                  erreur=NULL, maj=excluded.maj""",
               (pid, doc_id, numero, str(chemin) if chemin else None, ecrite_le, int(bool(heure_fiable)), lat, lon,
                emp, doublon, texte_tape, etat, time.time()))
    return True
