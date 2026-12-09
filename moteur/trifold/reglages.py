"""Réglages modifiables : thèmes, dossiers, positions, racines, sources, lecture, passage de fond.

Chaque mutation écrit reglages.json puis l'appelant réimprime `etat_reglages(cfg)`. Aucune mutation n'efface
de fichier : un thème ou un dossier retiré renvoie ses fragments « à trier ».
"""

from __future__ import annotations

import json
import os
import plistlib
import subprocess
import time
from pathlib import Path

from . import aide
from .config import APPARENCES, MOTEURS, NATURES, PRIORITES, _position, liste_mots, slug
from .referentiel import Referentiel
from .sources import papier

LABEL = "fr.trifold.app"
CACHE_AI = 600  # secondes


class Refus(ValueError):
    """Demande impossible : message en français, code de sortie 2."""


# --- lecture ----------------------------------------------------------------

def apple_intelligence(cfg) -> str:
    """« disponible » ou la raison en français. Cache court, délai de 5 s, jamais bloquant."""
    cache = cfg.data / ".apple_intelligence.json"
    try:
        c = json.loads(cache.read_text())
        if time.time() - c["le"] < CACHE_AI:
            return c["etat"]
    except Exception:
        pass
    try:
        r = aide.appeler(cfg, "disponible", timeout=5)
        etat = "disponible" if r.get("disponible") else (r.get("raison") or "indisponible")
    except aide.AideIndisponible as e:
        return f"indéterminé ({e})"
    try:
        cache.write_text(json.dumps({"le": time.time(), "etat": etat}, ensure_ascii=False))
    except OSError:
        pass
    return etat


def _compte_racine(chemin: Path) -> int:
    if not chemin.is_dir():
        return 0
    return sum(1 for d in chemin.iterdir() if d.is_dir() and not d.name.startswith((".", "_")))


def etat_reglages(cfg) -> dict:
    ref = Referentiel(cfg)
    par_theme: dict[str, int] = {}
    for d in ref.dossiers.values():
        par_theme[d.theme] = par_theme.get(d.theme, 0) + 1
    dossiers = []
    for d in ref.dossiers.values():
        dossiers.append({"code": d.code, "nom": d.titre, "theme": d.theme, "mots": list(d.mots_cles),
                         "position": d.position, "origine": d.origine,
                         "chemin": d.chemin or None})
    return {
        "themes": [{**t, "dossiers": par_theme.get(t["cle"], 0)} for t in cfg.themes],
        "dossiers": dossiers,
        "racines": [{"chemin": r["chemin"], "theme": r.get("theme", cfg.theme_defaut), "prefixe": r.get("prefixe") or "f",
                     "existe": Path(r["chemin"]).expanduser().is_dir(),
                     "dossiers": _compte_racine(Path(r["chemin"]).expanduser())} for r in cfg.racines],
        "sources": [{"chemin": s["chemin"], "nature": s["nature"],
                     "existe": Path(s["chemin"]).expanduser().is_dir(),
                     "fichiers": papier.compter(Path(s["chemin"]).expanduser())
                     if Path(s["chemin"]).expanduser().is_dir() else 0} for s in cfg.sources],
        "connaissances": {"dossier": str(cfg.connaissances_dossier), "actif": cfg.connaissances_actives},
        "lecture": {"moteur": cfg.moteur_lecture, "moteur_effectif": cfg.moteur, "seuil": cfg.seuil,
                    "ia_locale": cfg.ia_locale, "claude": cfg.claude_permis, "claude_installe": Path(cfg.claude).exists(),
                    "modele": cfg.modele, "profil": cfg.profil, "apple_intelligence": apple_intelligence(cfg)},
        "rappels": {"liste_repli": cfg.liste_repli, "priorite": cfg.priorite},
        "calendrier": {"duree_min": cfg.duree_rdv},
        "apparence": cfg.apparence,
        "fond": {"actif": cfg.fond_actif, "minutes": cfg.fond_minutes},
        "donnees": str(cfg.data),
    }


# --- retours « à trier » -----------------------------------------------------

def _remettre_a_trier(cx, axe: str, valeur: str) -> int:
    ids = [r[0] for r in cx.execute("SELECT fragment_id FROM etiquettes WHERE axe=? AND valeur=?", (axe, valeur))]
    ids += [r[0] for r in cx.execute("SELECT fragment_id FROM propositions WHERE axe=? AND valeur=? AND rang=0",
                                     (axe, valeur))]
    ids = sorted(set(ids))
    cx.execute("DELETE FROM etiquettes WHERE axe=? AND valeur=?", (axe, valeur))
    cx.execute("DELETE FROM propositions WHERE axe=? AND valeur=?", (axe, valeur))
    for fid in ids:
        cx.execute("UPDATE fragments SET etat='a_trier', maj=? WHERE id=?", (time.time(), fid))
    cx.commit()
    return len(ids)


# --- thèmes -----------------------------------------------------------------

def _cle_libre(cles: set[str], base: str) -> str:
    cle, n = base, 2
    while cle in cles:
        cle, n = f"{base}-{n}", n + 1
    return cle


def theme_ajoute(cfg, nom: str, description=None, mots=None, liste=None, calendrier=None) -> str:
    if not (nom or "").strip():
        raise Refus("nom de thème vide")
    cle = _cle_libre({t["cle"] for t in cfg.themes}, slug(nom))
    cfg.themes.append({"cle": cle, "nom": nom.strip(), "description": description or "",
                       "mots": liste_mots(mots), "liste": liste or "", "calendrier": calendrier or "",
                       "position": None})
    cfg.enregistrer()
    return cle


def _theme_ou_refus(cfg, cle: str) -> dict:
    t = cfg.theme(cle)
    if t is None:
        raise Refus(f"thème inconnu : {cle} (choisir parmi {', '.join(x['cle'] for x in cfg.themes)})")
    return t


def theme_modifie(cfg, cle: str, nom=None, description=None, mots=None, liste=None, calendrier=None) -> None:
    t = _theme_ou_refus(cfg, cle)
    if nom is not None:
        t["nom"] = nom.strip() or cle
    if description is not None:
        t["description"] = description
    if mots is not None:
        t["mots"] = liste_mots(mots)
    if liste is not None:
        t["liste"] = liste
    if calendrier is not None:
        t["calendrier"] = calendrier
    cfg.enregistrer()


def theme_retire(cfg, cx, cle: str) -> int:
    _theme_ou_refus(cfg, cle)
    if len(cfg.themes) == 1:
        raise Refus("impossible de retirer le dernier thème")
    cfg.themes = [t for t in cfg.themes if t["cle"] != cle]
    repli = cfg.theme_defaut
    for d in cfg.dossiers:
        if d["theme"] == cle:
            d["theme"] = repli
    for r in cfg.racines:
        if r.get("theme") == cle:
            r["theme"] = repli
    for s in cfg.surcharges.values():
        if s.get("theme") == cle:
            s["theme"] = repli
    cfg.enregistrer()
    return _remettre_a_trier(cx, "theme", cle)


# --- dossiers ---------------------------------------------------------------

def dossier_ajoute(cfg, nom: str, theme: str, mots=None, code=None) -> str:
    if not (nom or "").strip():
        raise Refus("nom de dossier vide")
    _theme_ou_refus(cfg, theme)
    code = (code or "").strip() or slug(nom)
    if code.startswith("f:"):
        raise Refus("le préfixe « f: » est réservé aux dossiers du Finder")
    if any(d["code"] == code for d in cfg.dossiers):
        raise Refus(f"code déjà pris : {code}")
    cfg.dossiers.append({"code": code, "nom": nom.strip(), "theme": theme, "mots": liste_mots(mots), "position": None})
    cfg.enregistrer()
    return code


def _dossier_manuel(cfg, code: str) -> dict | None:
    return next((d for d in cfg.dossiers if d["code"] == code), None)


def _dossier_finder(cfg, code: str) -> bool:
    return code in Referentiel(cfg).dossiers and code.startswith("f:")


def dossier_modifie(cfg, code: str, nom=None, theme=None, mots=None) -> None:
    if theme is not None and theme != "":
        _theme_ou_refus(cfg, theme)
    d = _dossier_manuel(cfg, code)
    if d is not None:
        if nom is not None:
            d["nom"] = nom.strip() or code
        if theme is not None:
            d["theme"] = theme or cfg.theme_defaut
        if mots is not None:
            d["mots"] = liste_mots(mots)
    elif _dossier_finder(cfg, code):
        if nom is not None:
            raise Refus("le nom d'un dossier du Finder se change dans le Finder")
        s = cfg.surcharges.setdefault(code, {})
        if theme is not None:
            if theme:
                s["theme"] = theme
            else:
                s.pop("theme", None)
        if mots is not None:
            s["mots"] = liste_mots(mots)
    else:
        raise Refus(f"dossier inconnu : {code}")
    cfg.enregistrer()


def dossier_retire(cfg, cx, code: str) -> int:
    if _dossier_manuel(cfg, code) is None:
        if _dossier_finder(cfg, code):
            raise Refus("un dossier du Finder se retire en retirant sa racine")
        raise Refus(f"dossier inconnu : {code}")
    cfg.dossiers = [d for d in cfg.dossiers if d["code"] != code]
    cfg.enregistrer()
    return _remettre_a_trier(cx, "dossier", code)


# --- positions --------------------------------------------------------------

def _geo(cfg, *args: str, timeout: float) -> dict:
    try:
        r = aide.appeler(cfg, *args, timeout=timeout)
    except aide.AideIndisponible as e:
        raise Refus(str(e))
    p = _position(r if isinstance(r, dict) else None)
    if p is None:
        raise Refus("position introuvable")
    return p


def position(cfg, cible: str, cle: str, adresse=None, ici=False, efface=False, rayon=None) -> None:
    if cible == "theme":
        porteur = _theme_ou_refus(cfg, cle)
    else:
        porteur = _dossier_manuel(cfg, cle)
        if porteur is None:
            if not _dossier_finder(cfg, cle):
                raise Refus(f"dossier inconnu : {cle}")
            porteur = cfg.surcharges.setdefault(cle, {})
    if efface:
        porteur["position"] = None
    else:
        if adresse:
            p = _geo(cfg, "geocode", adresse, timeout=20)
            p["adresse"] = p["adresse"] or adresse
        elif ici:
            p = _geo(cfg, "ici", timeout=20)
        elif porteur.get("position") and rayon is not None:
            p = dict(porteur["position"])
        else:
            raise Refus("préciser --adresse, --ici ou --efface")
        p["rayon_km"] = float(rayon) if rayon is not None else (p.get("rayon_km") or 1.0)
        if p["rayon_km"] <= 0:
            raise Refus("le rayon doit être positif")
        porteur["position"] = p
    cfg.enregistrer()


# --- racines et sources -----------------------------------------------------

def _dossier_existant(chemin: str) -> Path:
    p = Path(chemin).expanduser().resolve()
    if not p.is_dir():
        raise Refus(f"dossier introuvable : {p}")
    return p


def racine_ajoute(cfg, chemin: str, theme: str) -> None:
    _theme_ou_refus(cfg, theme)
    p = str(_dossier_existant(chemin))
    cfg.racines = [r for r in cfg.racines if r["chemin"] != p] + [{"chemin": p, "theme": theme}]
    cfg.enregistrer()


def racine_retire(cfg, chemin: str) -> None:
    cibles = {chemin, str(Path(chemin).expanduser().resolve())}
    avant = len(cfg.racines)
    cfg.racines = [r for r in cfg.racines if r["chemin"] not in cibles]
    if len(cfg.racines) == avant:
        raise Refus(f"racine inconnue : {chemin}")
    cfg.enregistrer()


def source_ajoute(cfg, chemin: str, nature: str) -> None:
    if nature not in NATURES:
        raise Refus(f"nature attendue parmi {', '.join(NATURES)}")
    p = str(_dossier_existant(chemin))
    cfg.sources = [s for s in cfg.sources if s["chemin"] != p] + [{"chemin": p, "nature": nature}]
    cfg.enregistrer()


def source_retire(cfg, chemin: str) -> None:
    cibles = {chemin, str(Path(chemin).expanduser().resolve())}
    avant = len(cfg.sources)
    cfg.sources = [s for s in cfg.sources if s["chemin"] not in cibles]
    if len(cfg.sources) == avant:
        raise Refus(f"source inconnue : {chemin}")
    cfg.enregistrer()


# --- réglages simples -------------------------------------------------------

REGLES = ("seuil", "moteur", "ia_locale", "profil", "liste_repli", "priorite", "duree_rdv", "apparence",
          "connaissances", "connaissances_actives", "fond_minutes")


def _oui_non(v: str) -> bool:
    if v.lower() not in ("oui", "non", "1", "0"):
        raise Refus("valeur attendue : oui ou non")
    return v.lower() in ("oui", "1")


def regle(cfg, cle: str, valeur: str) -> None:
    v = (valeur or "").strip()
    try:
        if cle == "seuil":
            x = float(v.replace(",", "."))
            if not 0.5 <= x <= 0.99:
                raise Refus("seuil attendu entre 0,5 et 0,99")
            cfg.seuil = x
        elif cle == "moteur":
            if v not in MOTEURS:
                raise Refus(f"moteur attendu parmi {', '.join(MOTEURS)}")
            cfg.moteur_lecture = v
        elif cle == "ia_locale":
            cfg.ia_locale = _oui_non(v)
        elif cle == "profil":
            cfg.profil = v[:400]
        elif cle == "liste_repli":
            cfg.liste_repli = v or "Rappels"
        elif cle == "priorite":
            x = int(v)
            if x not in PRIORITES:
                raise Refus(f"priorité attendue parmi {', '.join(map(str, PRIORITES))}")
            cfg.priorite = x
        elif cle == "duree_rdv":
            x = int(v)
            if not 5 <= x <= 720:
                raise Refus("durée attendue entre 5 et 720 minutes")
            cfg.duree_rdv = x
        elif cle == "apparence":
            if v not in APPARENCES:
                raise Refus(f"apparence attendue parmi {', '.join(APPARENCES)}")
            cfg.apparence = v
        elif cle == "connaissances":
            cfg.connaissances_dossier = _dossier_existant(v)
        elif cle == "connaissances_actives":
            cfg.connaissances_actives = _oui_non(v)
        elif cle == "fond_minutes":
            x = int(v)
            if not 5 <= x <= 1440:
                raise Refus("intervalle attendu entre 5 et 1440 minutes")
            cfg.fond_minutes = x
        else:
            raise Refus(f"réglage inconnu : {cle} (parmi {', '.join(REGLES)})")
    except ValueError as e:
        if isinstance(e, Refus):
            raise
        raise Refus(f"valeur illisible pour {cle} : {valeur}")
    cfg.enregistrer()
    if cle == "fond_minutes" and cfg.fond_actif:
        fond(cfg, True)


# --- passage de fond (LaunchAgent) ------------------------------------------

def dossier_agents() -> Path:
    v = os.environ.get("TRIFOLD_LAUNCHAGENTS")
    return Path(v).expanduser() if v else Path.home() / "Library/LaunchAgents"


def plist(cfg) -> dict:
    journaux = cfg.data / "journaux"
    return {
        "Label": LABEL,
        "ProgramArguments": [str(cfg.data / "bin/trifold"), "tout"],
        "StartInterval": cfg.fond_minutes * 60,
        "RunAtLoad": False,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "StandardOutPath": str(journaux / "fond.log"),
        "StandardErrorPath": str(journaux / "fond.err"),
    }


def _launchctl(*args: str) -> None:
    subprocess.run(["launchctl", *args], capture_output=True, timeout=15)


def fond(cfg, actif: bool) -> Path:
    """Écrit et charge le LaunchAgent, ou le décharge. Avec TRIFOLD_LAUNCHAGENTS, rien n'est chargé."""
    chemin = dossier_agents() / f"{LABEL}.plist"
    charger = "TRIFOLD_LAUNCHAGENTS" not in os.environ
    domaine = f"gui/{os.getuid()}"
    if charger and chemin.exists():
        _launchctl("bootout", f"{domaine}/{LABEL}")
    if actif:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        (cfg.data / "journaux").mkdir(parents=True, exist_ok=True)
        chemin.write_bytes(plistlib.dumps(plist(cfg)))
        if charger:
            _launchctl("bootstrap", domaine, str(chemin))
    elif chemin.exists():
        chemin.unlink()
    cfg.fond_actif = actif
    cfg.enregistrer()
    return chemin
