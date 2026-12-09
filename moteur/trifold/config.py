"""Chemins et réglages. Les réglages vivent dans reglages.json, modifiables dans l'app ou en ligne de commande.

TRIFOLD_DATA redirige la base (tests sur base jetable). TRIFOLD_PROJECTIONS=0 garde tout dans la base
(aucun Rappel, aucun événement, Markdown dans data/coffre).
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home()
ICLOUD = HOME / "Library/Mobile Documents/com~apple~CloudDocs/Trifold"


def _var(nom: str) -> str | None:
    return os.environ.get(f"TRIFOLD_{nom}")


def _env(nom: str, defaut: Path) -> Path:
    v = _var(nom)
    return Path(v).expanduser() if v else defaut


# Aucun thème déclaré d'office : l'utilisateur crée les siens (Réglages, ou `trifold themes ajoute`).
THEMES_DEFAUT: list[dict] = []
LISTE_REPLI = "Rappels"
NATURES = ("scans", "photos", "mixte")
# mixte : Vision d'abord, puis Claude si la page reste douteuse (Apple Intelligence si l'IA locale est imposée).
# claude : tout par Claude. apple : Vision puis Apple Intelligence. vision : Vision seul, découpage heuristique.
MOTEURS = ("mixte", "claude", "apple", "vision")
APPARENCES = ("auto", "clair", "sombre")
PRIORITES = (0, 1, 5, 9)


def slug(texte: str) -> str:
    """Clé ASCII stable : « Projets à venir » → projets-a-venir."""
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "sans-nom"


def liste_mots(v) -> list[str]:
    """« a, b ,c » ou ["a","b"] → ["a","b","c"], sans vide."""
    if v is None:
        return []
    if isinstance(v, str):
        v = v.split(",")
    return [m.strip() for m in v if str(m).strip()]


def _position(p) -> dict | None:
    if not isinstance(p, dict) or p.get("lat") is None or p.get("lon") is None:
        return None
    return {"adresse": p.get("adresse") or "", "lat": float(p["lat"]), "lon": float(p["lon"]),
            "rayon_km": float(p.get("rayon_km") or 1.0)}


def _theme(t: dict) -> dict:
    return {"cle": t["cle"], "nom": t.get("nom") or t["cle"], "description": t.get("description") or "",
            "mots": liste_mots(t.get("mots")), "liste": t.get("liste") or "",
            "calendrier": t.get("calendrier") or "", "position": _position(t.get("position"))}


@dataclass
class Config:
    data: Path = field(default_factory=lambda: _env("DATA", HOME / "Library/Application Support/Trifold"))
    themes: list = field(default_factory=lambda: [_theme(t) for t in THEMES_DEFAUT])
    dossiers: list = field(default_factory=list)          # dossiers créés dans l'app
    surcharges: dict = field(default_factory=dict)        # code d'un dossier du Finder → {theme, mots, position}
    racines: list = field(default_factory=list)           # [{chemin, theme, prefixe}] : chaque sous-dossier est un dossier
    connecteurs: list = field(default_factory=list)       # modules Python qui fournissent des dossiers (lecture seule)
    sources: list = field(default_factory=lambda: [{"chemin": str(ICLOUD / "Dépôt"), "nature": "mixte"}])
    connaissances_dossier: Path = field(default_factory=lambda: ICLOUD / "Notes")
    connaissances_actives: bool = True
    # Qui écrit ces notes, en une ou deux phrases (métier, sigles usuels). Ajouté aux consignes de lecture.
    profil: str = ""
    moteur_lecture: str = "mixte"
    # IA locales uniquement : aucune page, aucun texte ne quitte le Mac (Vision et Apple Intelligence seules).
    ia_locale: bool = field(default_factory=lambda: (_var("IA_LOCALE") or "0") == "1")
    claude: str = field(default_factory=lambda: _var("CLAUDE") or str(HOME / ".local/bin/claude"))
    modele: str = field(default_factory=lambda: _var("MODELE") or "sonnet")
    seuil: float = 0.85         # dossier réel posé d'office
    seuil_theme: float = 0.5    # thème posé d'office
    seuil_aucun: float = 0.5    # « aucun dossier » posé d'office
    seuil_vision: float = 0.9   # confiance Vision au-dessus de laquelle la page ne part pas chez Claude
    liste_repli: str = LISTE_REPLI
    priorite: int = 0
    duree_rdv: int = 60
    apparence: str = "auto"
    fond_actif: bool = False
    fond_minutes: int = 30
    projections_actives: bool = field(default_factory=lambda: (_var("PROJECTIONS") or "1") == "1")

    @property
    def base(self) -> Path:
        return self.data / "trifold.db"

    @property
    def pages(self) -> Path:
        return self.data / "pages"

    @property
    def originaux(self) -> Path:
        return self.data / "originaux"

    @property
    def outils(self) -> Path:
        return self.data / "bin/trifold-outils"

    @property
    def reglages(self) -> Path:
        return self.data / "reglages.json"

    @property
    def coffre(self) -> Path:
        """Racine des fichiers Markdown. En essai, rien ne sort de la base jetable."""
        return self.connaissances_dossier if self.projections_actives else self.data / "coffre"

    # --- lecture et écriture de reglages.json ---

    def _brut(self) -> dict:
        return json.loads(self.reglages.read_text()) if self.reglages.exists() else {}

    def preparer(self) -> "Config":
        for d in (self.data, self.pages, self.originaux):
            d.mkdir(parents=True, exist_ok=True)
        r = migrer(self._brut())
        if isinstance(r.get("themes"), list) and r["themes"]:
            self.themes = [_theme(t) for t in r["themes"] if t.get("cle")]
        if isinstance(r.get("dossiers"), list):
            self.dossiers = [{"code": d["code"], "nom": d.get("nom") or d["code"],
                              "theme": d.get("theme") or self.theme_defaut,
                              "mots": liste_mots(d.get("mots")), "position": _position(d.get("position"))}
                             for d in r["dossiers"] if d.get("code")]
        self.surcharges = dict(r.get("surcharges") or {})
        if isinstance(r.get("racines"), list):
            self.racines = [x for x in r["racines"] if x.get("chemin")]
        if isinstance(r.get("sources"), list):
            self.sources = [{"chemin": s["chemin"], "nature": s.get("nature") if s.get("nature") in NATURES
                             else "mixte"} for s in r["sources"] if s.get("chemin")]
        if r.get("connaissances"):
            self.connaissances_dossier = Path(r["connaissances"]).expanduser()
        self.connaissances_actives = bool(r.get("connaissances_actives", self.connaissances_actives))
        self.moteur_lecture = _var("MOTEUR") or (r.get("moteur") if r.get("moteur") in MOTEURS else self.moteur_lecture)
        self.seuil = float(r.get("seuil", self.seuil))
        self.seuil_theme = float(r.get("seuil_theme", self.seuil_theme))
        self.seuil_aucun = float(r.get("seuil_aucun", self.seuil_aucun))
        self.seuil_vision = float(r.get("seuil_vision", self.seuil_vision))
        if not _var("IA_LOCALE") and "ia_locale" in r:
            self.ia_locale = bool(r["ia_locale"])
        self.modele = _var("MODELE") or r.get("modele") or self.modele
        if r.get("claude") and not _var("CLAUDE"):
            self.claude = str(Path(r["claude"]).expanduser())
        self.profil = str(r.get("profil") or self.profil)
        if isinstance(r.get("connecteurs"), list):
            self.connecteurs = [str(c) for c in r["connecteurs"] if c]
        self.liste_repli = r.get("liste_repli") or self.liste_repli
        self.priorite = int(r.get("priorite", self.priorite))
        self.duree_rdv = int(r.get("duree_rdv", self.duree_rdv))
        self.apparence = r.get("apparence") if r.get("apparence") in APPARENCES else self.apparence
        self.fond_actif = bool(r.get("fond_actif", self.fond_actif))
        self.fond_minutes = int(r.get("fond_minutes", self.fond_minutes))
        return self

    def enregistrer(self) -> None:
        """Écrit l'état courant dans reglages.json, de façon atomique, sans perdre les clés inconnues."""
        r = self._brut()
        r.update({
            "themes": self.themes, "dossiers": self.dossiers, "surcharges": self.surcharges,
            "racines": self.racines, "sources": self.sources,
            "connaissances": str(self.connaissances_dossier), "connaissances_actives": self.connaissances_actives,
            "moteur": self.moteur_lecture, "ia_locale": self.ia_locale, "modele": self.modele,
            "seuil": self.seuil, "seuil_theme": self.seuil_theme, "seuil_aucun": self.seuil_aucun,
            "seuil_vision": self.seuil_vision, "connecteurs": self.connecteurs, "profil": self.profil,
            "liste_repli": self.liste_repli,
            "priorite": self.priorite, "duree_rdv": self.duree_rdv, "apparence": self.apparence,
            "fond_actif": self.fond_actif, "fond_minutes": self.fond_minutes,
        })
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.reglages.with_suffix(".tmp")
        tmp.write_text(json.dumps(r, ensure_ascii=False, indent=1))
        tmp.replace(self.reglages)

    def regler(self, cle: str, valeur) -> None:
        """Écrit une clé brute dans reglages.json sans perdre les autres."""
        r = self._brut()
        r[cle] = valeur
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.reglages.with_suffix(".tmp")
        tmp.write_text(json.dumps(r, ensure_ascii=False, indent=1))
        tmp.replace(self.reglages)

    # --- moteur de lecture effectif ---

    @property
    def moteur(self) -> str:
        """Moteur réellement employé. L'IA locale imposée ramène mixte et claude sur apple."""
        if self.ia_locale and self.moteur_lecture in ("mixte", "claude"):
            return "apple"
        return self.moteur_lecture

    @property
    def claude_permis(self) -> bool:
        return not self.ia_locale and self.moteur_lecture in ("mixte", "claude") and Path(self.claude).exists()

    # --- thèmes ---

    @property
    def theme_defaut(self) -> str:
        return self.themes[0]["cle"] if self.themes else ""

    def theme(self, cle: str | None) -> dict | None:
        return next((t for t in self.themes if t["cle"] == cle), None)

    def nom_theme(self, cle: str | None) -> str:
        t = self.theme(cle)
        return t["nom"] if t else (cle or "")

    @property
    def listes_par_theme(self) -> dict:
        return {t["cle"]: t["liste"] for t in self.themes if t["liste"]}

    @property
    def calendriers_par_theme(self) -> dict:
        return {t["cle"]: t["calendrier"] for t in self.themes if t["calendrier"]}


def migrer(r: dict) -> dict:
    """Lit les réglages des versions 0.1 à 0.3 (clés à plat) dans le format commun. Rien n'est perdu."""
    if not r or "sources" in r or not any(k in r for k in ("depot_scans", "depot_photos", "racines_dossiers",
                                                            "moteur_lecture", "listes_par_theme")):
        return r
    r = dict(r)
    sources = []
    if r.get("depot_scans"):
        sources.append({"chemin": r["depot_scans"], "nature": "scans"})
    if r.get("depot_photos"):
        sources.append({"chemin": r["depot_photos"], "nature": "photos"})
    if sources:
        r["sources"] = sources
    if isinstance(r.get("racines_dossiers"), list) and "racines" not in r:
        r["racines"] = r["racines_dossiers"]
    if r.get("moteur_lecture") and "moteur" not in r:
        r["moteur"] = r["moteur_lecture"]
    listes, cals = r.get("listes_par_theme") or {}, r.get("calendriers_par_theme") or {}
    if isinstance(r.get("themes"), list):
        for t in r["themes"]:
            t.setdefault("liste", listes.get(t.get("cle"), ""))
            t.setdefault("calendrier", cals.get(t.get("cle"), ""))
    return r
