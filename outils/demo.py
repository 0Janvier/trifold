"""Bâtit une base de démonstration : pages manuscrites inventées, thèmes, dossiers, réglages.

    uv run python outils/demo.py [dossier]        (par défaut ~/.cache/trifold-demo)

Rien ne sort du dossier de démonstration : aucun Rappel, aucun événement, Markdown dans data/coffre.
Les pages sont dessinées avec une police manuscrite du système. Tous les noms sont inventés.
"""
import datetime as dt
import json
import os
import stat
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DEPOT = Path(__file__).resolve().parent.parent
THEMES = [
    {"cle": "travail", "nom": "Travail", "description": "Réunions, collègues, projets professionnels",
     "mots": ["réunion", "client", "dossier", "bureau", "équipe", "contrat", "facture"]},
    {"cle": "projets", "nom": "Projets", "description": "Idées, chantiers personnels, apprentissages",
     "mots": ["projet", "idée", "plan", "étape", "maquette", "prototype"]},
    {"cle": "perso", "nom": "Personnel", "description": "Famille, santé, maison, loisirs",
     "mots": ["famille", "médecin", "maison", "vacances", "école", "anniversaire", "courses"]},
]
POLICES = ["/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf", "/System/Library/Fonts/Noteworthy.ttc"]


def dans(n: int) -> dt.date:
    """Date dans n jours, reportée au lundi si elle tombe un week-end."""
    jour = dt.date.today() + dt.timedelta(days=n)
    return jour + dt.timedelta(days=max(0, 7 - jour.weekday())) if jour.weekday() > 4 else jour


def jjmm(n: int) -> str:
    return dans(n).strftime("%d/%m")


def pages() -> dict[str, list[str]]:
    """Texte des pages. « [] » en tête de ligne dessine une case à cocher."""
    return {
        "cuisine.png": [
            "Cuisine — P-104", "",
            "Devis reçu : 4 200 € pour le carrelage",
            "Plan de travail en chêne, à confirmer",
            "[] Rappeler M. Durand pour le devis", f"   avant le {jjmm(9)}",
            "[] Choisir la couleur des façades", "",
            f"RDV sur place le {jjmm(3)} à 14h avec M. Durand",
        ],
        "reunion.png": [
            "Réunion d'équipe", "Présents : Camille, Léa, Hugo", "",
            "Site web : maquette validée",
            "Budget : à revoir en janvier",
            "Décision : lancement le 15 janvier", "",
            "[] Envoyer le compte rendu à l'équipe",
            f"[] Préparer le contrat Martin pour le {jjmm(5)}",
        ],
        "jardin.png": [
            "Jardin partagé", "",
            "Idée : bacs en bois de palette",
            "Tomates, courgettes, basilic",
            "Compost : demander un bac à la ville", "",
            "[] Appeler la mairie pour l'arrosage",
        ],
        "vacances.png": [
            "Vacances d'été", "",
            "Train pour Lisbonne : comparer les prix",
            f"[] Réserver l'hôtel avant le {jjmm(20)}", "",
            f"RDV médecin le {jjmm(6)} à 9h30",
        ],
    }


def dessiner(lignes: list[str]) -> Image.Image:
    police = next(p for p in POLICES if Path(p).exists())
    ecrit = ImageFont.truetype(police, 46)
    larg, haut, pas, marge = 1100, 1500, 92, 150
    img = Image.new("RGB", (larg, haut), (252, 250, 243))
    d = ImageDraw.Draw(img)
    for y in range(220, haut - 60, pas):
        d.line((0, y, larg, y), fill=(196, 208, 226), width=2)
    d.line((marge - 30, 0, marge - 30, haut), fill=(226, 168, 168), width=2)
    for i, ligne in enumerate(lignes):
        y = 220 + pas * i - 58
        x = marge
        if ligne.startswith("[]"):
            d.rectangle((x, y + 14, x + 34, y + 48), outline=(28, 38, 84), width=3)
            x, ligne = x + 56, ligne[2:].strip()
        d.text((x, y), ligne, font=ecrit, fill=(28, 38, 84))
    return img


def main(racine: Path) -> None:
    scans, projets, data = racine / "Scans", racine / "Projets", racine / "data"
    for d in (scans, projets / "Jardin partagé", projets / "Site web", racine / "Notes", data / "bin"):
        d.mkdir(parents=True, exist_ok=True)
    avant = time.time() - 60  # un fichier déposé à l'instant n'est pas lu, il pourrait être en cours d'écriture
    for nom, lignes in pages().items():
        dessiner(lignes).save(scans / nom)
        os.utime(scans / nom, (avant, avant))
    (data / "reglages.json").write_text(json.dumps({
        "themes": THEMES,
        "sources": [{"chemin": str(scans), "nature": "scans"}],
        "racines": [{"chemin": str(projets), "theme": "projets"}],
        "dossiers": [
            {"code": "P-104", "nom": "Rénovation cuisine", "theme": "perso", "mots": ["devis", "carrelage", "cuisine"]},
            {"code": "martin", "nom": "Contrat Martin", "theme": "travail", "mots": ["martin", "contrat"]},
        ],
        "connaissances": str(racine / "Notes"),
    }, ensure_ascii=False, indent=1))
    moteur = data / "bin/trifold"
    # L'app appelle le moteur plusieurs fois à la fois : l'exécutable de l'environnement, sans passer par « uv run ».
    direct = Path(sys.executable).parent / "trifold"
    commande = f'"{direct}"' if direct.exists() else f'uv run --quiet --project "{DEPOT}" trifold'
    moteur.write_text(f'#!/bin/bash\nexec {commande} "$@"\n')
    moteur.chmod(moteur.stat().st_mode | stat.S_IXUSR)
    print(f"""Base de démonstration prête dans {racine}

  export TRIFOLD_DATA="{data}" TRIFOLD_BIN="{moteur}" TRIFOLD_PROJECTIONS=0
  outils/build.sh          # aide native, copiée dans la base de démonstration
  uv run trifold tout      # lecture et rangement des quatre pages
  "dist-release/Trifold.app/Contents/MacOS/trifold-app"
""")


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else Path.home() / ".cache/trifold-demo")
