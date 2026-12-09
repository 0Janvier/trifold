"""Banc de lecture : deux moteurs (Vision seul, Vision + Apple Intelligence) sur les mêmes pages.

Chaque image `<nom>.png|jpg` d'un dossier peut avoir sa transcription de référence `<nom>.txt`.
Le banc mesure le taux d'erreur par caractère (CER) et compte les tâches et rendez-vous trouvés.

    uv run python outils/banc.py <dossier> [--rapport banc.md]
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
from datetime import date
from pathlib import Path

from trifold import aide, lecture
from trifold.config import Config

IMAGES = {".png", ".jpg", ".jpeg", ".heic"}


def distance(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prec = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cour = [i]
        for j, cb in enumerate(b, 1):
            cour.append(min(prec[j] + 1, cour[j - 1] + 1, prec[j - 1] + (ca != cb)))
        prec = cour
    return prec[-1]


def _plat(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip().lower()


def cer(ref: str, lu: str) -> float:
    r = _plat(ref)
    return distance(r, _plat(lu)) / max(1, len(r))


def mesurer(cfg, image: Path) -> dict:
    brut = lecture.ocr(cfg, image)
    texte = brut.get("texte", "")
    res = {"texte": texte, "taches": 0, "rdv": 0}
    try:
        lu = lecture.structurer(cfg, texte, [], date.today().isoformat())
        for f in lu.get("fragments", []):
            res["taches"] += len(f.get("taches") or [])
            res["rdv"] += len(f.get("rdv") or [])
    except aide.AideIndisponible as e:
        res["erreur"] = str(e)
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dossier")
    ap.add_argument("--rapport")
    a = ap.parse_args(argv)
    cfg = Config().preparer()
    images = sorted(p for p in Path(a.dossier).expanduser().iterdir() if p.suffix.lower() in IMAGES)
    if not images:
        print("aucune image", file=sys.stderr)
        return 2
    lignes, cers = ["| Page | CER | Tâches | Rendez-vous |", "|---|---|---|---|"], []
    for img in images:
        m = mesurer(cfg, img)
        ref = img.with_suffix(".txt")
        c = cer(ref.read_text(), m["texte"]) if ref.exists() else None
        if c is not None:
            cers.append(c)
        lignes.append(f"| {img.name} | {'' if c is None else f'{c:.1%}'} | {m['taches']} | {m['rdv']} |"
                      + (f" {m['erreur']}" if "erreur" in m else ""))
    if cers:
        lignes.append(f"\nCER moyen : {statistics.mean(cers):.1%} sur {len(cers)} pages.")
    rapport = "\n".join(lignes)
    print(rapport)
    if a.rapport:
        Path(a.rapport).write_text(f"# Banc de lecture · {date.today():%d/%m/%Y}\n\n{rapport}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
