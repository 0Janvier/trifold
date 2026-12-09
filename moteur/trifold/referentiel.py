"""Référentiel des dossiers et de l'agenda. Un dossier est un thème plus un nom.

Trois origines, toutes lues sans jamais y écrire : les dossiers créés dans l'app (réglages, origine
« manuel »), les sous-dossiers des racines choisies dans le Finder (origine « finder ») et les connecteurs,
petits modules Python désignés dans les réglages qui lisent un logiciel tiers (origine « connecteur »).

Un connecteur expose `charger(cfg)`, qui rend une liste de dossiers (dictionnaires : code, titre, theme,
et en option libelle, nom, noms, mots, archive, actif_le), et en option `agenda(cfg, debut, fin)`,
qui rend des événements (titre, debut, fin, lieu, dossier).
"""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import subprocess
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger("trifold.referentiel")

MOTS_VIDES = set("""
dossier dossiers projet projets suite affaire note notes divers general général question questions
pour avec dans entre contre chez sans plus moins faire voir monsieur madame
""".split())


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9-]+", " ", t).strip()


def mots(texte: str) -> set[str]:
    return {m for m in normaliser(texte).split() if len(m) >= 4 and m not in MOTS_VIDES and not m.isdigit()}


@dataclass
class Dossier:
    code: str
    titre: str
    theme: str | None = None
    origine: str = "manuel"          # manuel | finder | connecteur
    chemin: str = ""
    mots_cles: list[str] = field(default_factory=list)
    position: dict | None = None
    actif_le: float = 0.0
    archive: bool = False
    nom_theme: str = ""
    libelle_fixe: str = ""           # libellé donné par un connecteur
    nom_fixe: str = ""
    alias: list[str] = field(default_factory=list)  # noms propres liés (client, parties)

    @property
    def libelle(self) -> str:
        if self.libelle_fixe:
            return self.libelle_fixe
        return f"{self.nom_theme} · {self.titre}" if self.nom_theme else self.titre

    @property
    def nom(self) -> str:
        """Nom court, pour les fichiers Markdown."""
        return self.nom_fixe or self.titre

    @property
    def mots(self) -> set[str]:
        return mots(" ".join([self.titre, *self.mots_cles]))

    @property
    def noms(self) -> list[str]:
        sortie = [self.titre] if 3 <= len(self.titre) <= 40 and not self.alias else []
        for n in self.alias:
            n = re.split(r"[,(/]", n or "")[0].strip()
            n = re.sub(r"^(Monsieur|Madame|M\.|Mme|Me)\s+", "", n)
            if 3 <= len(n) <= 40:
                sortie.append(n)
        return sortie


@dataclass
class Evenement:
    titre: str
    debut: float
    fin: float
    lieu: str = ""
    notes: str = ""
    dossier: str | None = None


class Referentiel:
    def __init__(self, cfg):
        self.cfg = cfg
        self.dossiers: dict[str, Dossier] = {}
        self.agenda_disponible = False
        self._connecteurs = []
        self._charger()

    def _charger(self) -> None:
        cles = {t["cle"] for t in self.cfg.themes}
        for chemin in self.cfg.connecteurs:
            self._charger_connecteur(Path(chemin).expanduser(), cles)
        for d in self.cfg.dossiers:
            th = d["theme"] if d["theme"] in cles else self.cfg.theme_defaut
            self.dossiers[d["code"]] = Dossier(d["code"], d["nom"], th, "manuel", mots_cles=list(d["mots"]),
                                               position=d.get("position"), nom_theme=self.cfg.nom_theme(th))
        for r in self.cfg.racines:
            # Racine sans thème : chaque dossier prend le thème écrit dans le frontmatter de sa fiche Markdown.
            th = r.get("theme") if r.get("theme") in cles else (None if r.get("theme") == "" else self.cfg.theme_defaut)
            prefixe = re.sub(r"[^a-z]", "", str(r.get("prefixe") or "f").lower())[:3] or "f"
            self._charger_racine(Path(r["chemin"]).expanduser(), th, prefixe, r.get("alias") or {})

    def _charger_connecteur(self, chemin: Path, cles: set[str]) -> None:
        """Module Python tiers, en lecture seule. Une erreur l'écarte sans arrêter le passage."""
        try:
            spec = importlib.util.spec_from_file_location(f"trifold_connecteur_{chemin.stem}", chemin)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for d in module.charger(self.cfg) or []:
                if not d.get("code"):
                    continue
                th = d.get("theme") if d.get("theme") in cles else self.cfg.theme_defaut
                self.dossiers[d["code"]] = Dossier(
                    d["code"], d.get("titre") or d["code"], th, "connecteur", mots_cles=list(d.get("mots") or []),
                    actif_le=float(d.get("actif_le") or 0), archive=bool(d.get("archive")),
                    nom_theme=self.cfg.nom_theme(th), libelle_fixe=d.get("libelle") or "",
                    nom_fixe=d.get("nom") or "", alias=[n for n in d.get("noms") or [] if n])
            self._connecteurs.append(module)
        except Exception as e:
            log.warning("connecteur écarté (%s) : %s", chemin, e)

    def _charger_racine(self, racine: Path, theme: str | None, prefixe: str = "f", alias: dict | None = None) -> None:
        """Chaque sous-dossier direct de la racine est un dossier. Rien n'y est écrit."""
        if not racine.is_dir():
            return
        cles = {t["cle"] for t in self.cfg.themes}
        for d in sorted(racine.iterdir()):
            if not d.is_dir() or d.name.startswith((".", "_")):
                continue
            nom = unicodedata.normalize("NFC", d.name)
            code = f"{prefixe}:{nom}"
            s = self.cfg.surcharges.get(code) or {}
            lu = theme or _theme_de_la_fiche(d, cles, alias or {}, self.cfg.themes)
            th = s.get("theme") if s.get("theme") in cles else (lu or self.cfg.theme_defaut)
            self.dossiers[code] = Dossier(code, nom, th, "finder", str(d), mots_cles=list(s.get("mots") or []),
                                          position=s.get("position"), actif_le=d.stat().st_mtime,
                                          nom_theme=self.cfg.nom_theme(th))

    def noms_propres(self) -> list[str]:
        noms = []
        for d in sorted(self.dossiers.values(), key=lambda d: -d.actif_le):
            noms += d.noms
        return noms

    # --- Agenda ---------------------------------------------------------------

    def agenda(self, debut: float, fin: float) -> list[Evenement]:
        """Événements du Calendrier d'Apple entre deux instants (EventKit, par l'aide Swift)."""
        evts: list[Evenement] = []
        if self.cfg.projections_actives and self.cfg.outils.exists():
            try:
                r = subprocess.run([str(self.cfg.outils), "agenda", _iso(debut), _iso(fin)],
                                   capture_output=True, text=True, timeout=60)
                if r.returncode == 0:
                    for e in json.loads(r.stdout or "[]"):
                        if e.get("journee"):
                            continue
                        evts.append(Evenement(e.get("titre") or "", _horodatage(e["debut"]), _horodatage(e["fin"]),
                                              e.get("lieu") or "", e.get("notes") or ""))
                    self.agenda_disponible = True
            except Exception as err:
                log.info("agenda indisponible : %s", err)
        for module in self._connecteurs:
            if not hasattr(module, "agenda"):
                continue
            try:
                for e in module.agenda(self.cfg, debut, fin) or []:
                    evts.append(Evenement(e.get("titre") or "", float(e["debut"]), float(e.get("fin") or e["debut"] + 3600),
                                          e.get("lieu") or "", e.get("notes") or "", e.get("dossier")))
            except Exception as err:
                log.info("agenda du connecteur indisponible : %s", err)
        for e in evts:
            if e.dossier is None:
                e.dossier = self.dossier_dans(f"{e.titre} {e.notes} {e.lieu}")
        return evts

    def dossier_dans(self, texte: str) -> str | None:
        """Dossier cité dans un texte : son code écrit tel quel, sinon ses mots."""
        brut = normaliser(re.sub(r"[‐‑–—]", "-", texte or ""))
        for d in self.dossiers.values():
            if d.origine in ("manuel", "connecteur") and len(d.code) >= 3 and re.search(rf"(?<![a-z0-9]){re.escape(normaliser(d.code))}(?![a-z0-9])", brut):
                return d.code
        t = mots(texte)
        meilleur, score = None, 0
        for d in self.dossiers.values():
            titre = mots(d.alias[0] if d.alias else d.titre)
            s = len(titre & t) * 2 + len(d.mots & t)
            if titre and titre <= t:
                s += 2
            if s > score or (s == score and s and d.actif_le > self.dossiers[meilleur].actif_le):
                meilleur, score = d.code, s
        return meilleur if score >= 3 else None


def _theme_de_la_fiche(dossier: Path, cles: set[str], alias: dict, themes: list) -> str | None:
    """Thème lu dans le frontmatter (`theme` ou `perimetre`) de la fiche Markdown du dossier.
    La valeur peut être la clé du thème, son nom, ou un alias donné dans les réglages de la racine."""
    noms = {normaliser(t["nom"]): t["cle"] for t in themes}
    alias = {normaliser(k): v for k, v in alias.items()}
    for fiche in sorted(dossier.glob("*.md"))[:3]:
        try:
            tete = fiche.read_text(errors="ignore")[:1500]
        except OSError:
            continue
        m = re.search(r"^(?:perimetre|theme)\s*:\s*\"?([\w -]+)", tete, re.M)
        if m:
            v = normaliser(m.group(1))
            v = alias.get(v, v)
            if v in cles:
                return v
            if v in noms:
                return noms[v]
    return None


def _horodatage(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v) / 1000 if v > 1e11 else float(v)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds")
