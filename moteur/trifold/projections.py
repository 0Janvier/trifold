"""Projections hors de la base : Rappels, Calendrier et notes Markdown.

Rien ne part à un tiers. Un rappel ou un événement n'est créé que par le geste de l'utilisateur, après réglage.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from datetime import datetime
from urllib.parse import quote

from . import db
from .config import PRIORITES

log = logging.getLogger("trifold.projections")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _osa(script: str, *args: str, delai: int = 60) -> str:
    r = subprocess.run(["osascript", "-", *args], input=script, capture_output=True, text=True, timeout=delai)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


SCRIPT_RAPPEL = """
on run argv
  set nomListe to item 1 of argv
  set titre to item 2 of argv
  set corps to item 3 of argv
  set echeance to item 4 of argv
  set prio to (item 5 of argv) as integer
  tell application "Reminders"
    if not (exists list nomListe) then make new list with properties {name:nomListe}
    set r to make new reminder at end of list nomListe with properties {name:titre, body:corps, priority:prio}
    if echeance is not "" then
      set d to current date
      set day of d to 1
      set year of d to (text 1 thru 4 of echeance) as integer
      set month of d to (text 6 thru 7 of echeance) as integer
      set day of d to (text 9 thru 10 of echeance) as integer
      set hours of d to 9
      set minutes of d to 0
      set seconds of d to 0
      set due date of r to d
    end if
    return id of r
  end tell
end run
"""

SCRIPT_LISTES = """
tell application "Reminders"
  set AppleScript's text item delimiters to linefeed
  return (name of lists) as text
end tell
"""

# Une ligne par identifiant reçu : « 1 » coché, « 0 » ouvert, « absent » si le rappel n'existe plus.
SCRIPT_ETATS = """
on run argv
  set sortie to {}
  tell application "Reminders"
    repeat with ident in argv
      try
        if completed of (reminder id (ident as text)) then
          set end of sortie to "1"
        else
          set end of sortie to "0"
        end if
      on error
        set end of sortie to "absent"
      end try
    end repeat
  end tell
  set AppleScript's text item delimiters to linefeed
  return sortie as text
end run
"""

# PRIORITES (config) : Rappels, 0 aucune, 9 basse, 5 moyenne, 1 haute.


class DejaCree(Exception):
    """Le rappel ou l'événement existe déjà : il n'est jamais créé deux fois."""


def _contexte(cx, fragment_id: int) -> dict:
    """Dossier, thème et date d'un fragment. L'étiquette prime, la proposition de tête sert de repli."""
    def axe(nom):
        r = cx.execute("SELECT valeur, libelle FROM etiquettes WHERE fragment_id=? AND axe=?", (fragment_id, nom)).fetchone()
        return r or cx.execute("SELECT valeur, libelle FROM propositions WHERE fragment_id=? AND axe=? ORDER BY rang LIMIT 1",
                               (fragment_id, nom)).fetchone()
    d, t = axe("dossier"), axe("theme")
    p = cx.execute("SELECT p.ecrite_le FROM pages p JOIN fragments f ON f.page_id=p.id WHERE f.id=?",
                   (fragment_id,)).fetchone()
    note = cx.execute("SELECT chemin FROM notes_coffre WHERE cle=?", (f"fragment:{fragment_id}",)).fetchone()
    return {"dossier": d["valeur"] if d and d["valeur"] != "aucun" else None,
            "dossier_libelle": d["libelle"] if d and d["valeur"] != "aucun" else None,
            "theme": t["valeur"] if t else None, "ecrite_le": p["ecrite_le"] if p else None,
            "note": note["chemin"] if note else None}


def _prefixe(ctx: dict) -> str:
    code = ctx["dossier"]
    if not code:
        return ""
    return f"[{code.split(':', 1)[1] if code[:2] == 'f:' else code}] "


def _corps(cfg, ctx: dict, fragment_id: int) -> str:
    quand = f" du {datetime.fromtimestamp(ctx['ecrite_le']):%d/%m/%Y}" if ctx["ecrite_le"] else ""
    lignes = [f"Note manuscrite{quand} (Trifold, fragment {fragment_id})."]
    if ctx["dossier_libelle"]:
        lignes.append(ctx["dossier_libelle"])
    if ctx["note"] and cfg.connaissances_actives:
        lignes.append("file://" + quote(str(cfg.coffre / ctx["note"])))
    return "\n".join(lignes)


def listes_rappels(cfg) -> list[str]:
    connues = list(dict.fromkeys([*cfg.listes_par_theme.values(), cfg.liste_repli]))
    if not cfg.projections_actives:
        return connues
    try:
        return [l for l in _osa(SCRIPT_LISTES).splitlines() if l.strip()] or connues
    except Exception as e:
        log.info("listes de Rappels illisibles : %s", e)
        return connues


def fiche_rappel(cfg, cx, tache_id: int) -> dict:
    """Fiche pré-remplie d'un rappel, que l'utilisateur règle dans l'app avant de créer."""
    t = cx.execute("SELECT * FROM taches WHERE id=?", (tache_id,)).fetchone()
    if t is None:
        raise KeyError(f"tâche inconnue : {tache_id}")
    ctx = _contexte(cx, t["fragment_id"])
    echeance = t["echeance"] if t["echeance"] and len(t["echeance"]) >= 10 else ""
    return {"id": t["id"], "fragment": t["fragment_id"], "action": t["action"],
            "titre": t["titre"] or _prefixe(ctx) + t["action"],
            "liste": t["liste"] or cfg.listes_par_theme.get(ctx["theme"] or "", cfg.liste_repli),
            "echeance": echeance[:10], "priorite": t["priorite"] or cfg.priorite, "listes": listes_rappels(cfg),
            "dossier": ctx["dossier_libelle"], "theme": ctx["theme"], "rappel": t["rappel_id"], "etat": t["etat"]}


def creer_rappel(cfg, cx, tache_id: int, titre=None, liste=None, echeance=None, priorite=None) -> dict:
    """Crée le rappel tout de suite, avec les réglages de l'utilisateur. Jamais deux fois pour la même tâche."""
    f = fiche_rappel(cfg, cx, tache_id)
    if f["rappel"]:
        raise DejaCree(f"la tâche {tache_id} a déjà son rappel")
    titre = (titre or f["titre"]).strip()
    liste = (liste or f["liste"]).strip()
    echeance = f["echeance"] if echeance is None else echeance.strip()
    priorite = f["priorite"] if priorite is None else int(priorite)
    if echeance and not _DATE.match(echeance):
        raise ValueError(f"échéance attendue en AAAA-MM-JJ : {echeance}")
    if priorite not in PRIORITES:
        raise ValueError("priorité attendue parmi 0, 1, 5, 9")
    if not titre:
        raise ValueError("titre vide")
    if cfg.projections_actives:
        rid = _osa(SCRIPT_RAPPEL, liste, titre, _corps(cfg, _contexte(cx, f["fragment"]), f["fragment"]),
                   echeance, str(priorite))
    else:
        rid = "essai"
    cx.execute("UPDATE taches SET rappel_id=?, titre=?, liste=?, echeance=?, priorite=?, etat='validee', maj=? WHERE id=?",
               (rid, titre, liste, echeance or None, priorite, time.time(), tache_id))
    db.journal(cx, "rappel", json.dumps({"tache": tache_id, "liste": liste, "titre": titre}, ensure_ascii=False))
    cx.commit()
    return {"id": tache_id, "rappel": rid, "liste": liste, "titre": titre}


def retour_rappels(cfg, cx) -> int:
    """Une tâche cochée dans Rappels repasse à « faite ». Un rappel supprimé vaut coche."""
    ouvertes = cx.execute("SELECT id, rappel_id FROM taches WHERE etat='validee' AND rappel_id IS NOT NULL "
                          "AND rappel_id != 'essai'").fetchall()
    if not ouvertes or not cfg.projections_actives:
        return 0
    try:
        etats = _osa(SCRIPT_ETATS, *[t["rappel_id"] for t in ouvertes]).splitlines()
    except Exception as e:
        log.warning("retour des rappels : %s", e)
        return 0
    return appliquer_etats(cx, [(t["id"], e) for t, e in zip(ouvertes, etats)])


def appliquer_etats(cx, etats: list[tuple[int, str]]) -> int:
    n = 0
    for tid, e in etats:
        if e.strip() in ("1", "absent"):
            cx.execute("UPDATE taches SET etat='faite', maj=? WHERE id=?", (time.time(), tid))
            if e.strip() == "absent":
                db.journal(cx, "rappel_absent", str(tid))
            n += 1
    cx.commit()
    return n


# --- Rendez-vous : Calendrier d'Apple, par l'aide native (EventKit) -----------------------

def _outil(cfg, *args: str) -> dict | list:
    r = subprocess.run([str(cfg.outils), *args], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "aide native en échec")
    return json.loads(r.stdout or "null")


# Repli quand macOS refuse EventKit à l'aide native : l'app Calendrier, pilotée comme Rappels.
_OSA_CALENDRIERS = """
tell application "Calendar" to set noms to name of (calendars whose writable is true)
set AppleScript's text item delimiters to linefeed
return noms as text
"""

_OSA_EVENEMENT = """
on run {titre, an, mois, jour, h, mn, duree, nomCal, lieu, notes}
  set d to current date
  set year of d to (an as integer)
  set month of d to 1
  set day of d to 1
  set month of d to (mois as integer)
  set day of d to (jour as integer)
  set journee to (h is "-")
  if journee then
    set time of d to 0
    set f to d
  else
    set time of d to ((h as integer) * hours + (mn as integer) * minutes)
    set f to d + ((duree as integer) * minutes)
  end if
  tell application "Calendar"
    set c to first calendar whose name is nomCal and writable is true
    set e to make new event at end of events of c with properties {summary:titre, start date:d, end date:f, allday event:journee}
    if lieu is not "-" then set location of e to lieu
    if notes is not "" then set description of e to notes
    return uid of e
  end tell
end run
"""


CALENDRIER_FERME = ("Calendrier inaccessible. Autoriser Trifold dans Réglages Système, Confidentialité et sécurité, "
                    "Calendriers (accès complet), ou Automatisation pour l'app Calendrier.")


def _calendriers_osa() -> dict:
    subprocess.run(["open", "-gj", "-a", "Calendar"], capture_output=True, timeout=10)
    noms = [n for n in _osa(_OSA_CALENDRIERS, delai=12).splitlines() if n.strip()]
    return {"defaut": noms[0] if noms else "", "calendriers": sorted(noms)}


def calendriers(cfg) -> dict:
    if not cfg.projections_actives:
        return {"defaut": "Essai", "calendriers": ["Essai"]}
    try:
        return _outil(cfg, "calendriers")
    except Exception as e:
        log.info("EventKit indisponible (%s), repli sur l'app Calendrier", e)
    try:
        return _calendriers_osa()
    except Exception as e:
        log.info("calendriers illisibles : %s", e)
        return {"defaut": "", "calendriers": []}


def _evenement(cfg, titre, date, heure, duree, calendrier, lieu, notes) -> dict:
    try:
        return _outil(cfg, "evenement", titre, date, heure or "-", str(duree), calendrier or "-", lieu or "-", notes)
    except RuntimeError as e:
        if "refusé" not in str(e):
            raise
    try:
        calendrier = calendrier or _calendriers_osa()["defaut"]
        if not calendrier:
            raise RuntimeError("aucun calendrier modifiable")
        an, mois, jour = date.split("-")
        h, mn = heure.split(":") if heure else ("-", "0")
        uid = _osa(_OSA_EVENEMENT, titre, an, mois, jour, h, mn, str(duree), calendrier, lieu or "-", notes, delai=20)
    except subprocess.TimeoutExpired:
        raise RuntimeError(CALENDRIER_FERME) from None
    return {"id": uid, "calendrier": calendrier}


def fiche_rdv(cfg, cx, rdv_id: int) -> dict:
    r = cx.execute("SELECT * FROM rdv WHERE id=?", (rdv_id,)).fetchone()
    if r is None:
        raise KeyError(f"rendez-vous inconnu : {rdv_id}")
    ctx = _contexte(cx, r["fragment_id"])
    cal = calendriers(cfg)
    return {"id": r["id"], "fragment": r["fragment_id"], "titre": _prefixe(ctx) + r["objet"] if not r["evenement_id"] else r["objet"],
            "date": r["date"] or "", "heure": r["heure"] or "", "duree": r["duree_min"] or cfg.duree_rdv, "lieu": r["lieu"] or "",
            "calendrier": r["calendrier"] or cfg.calendriers_par_theme.get(ctx["theme"] or "", cal["defaut"]),
            "calendriers": cal["calendriers"], "dossier": ctx["dossier_libelle"], "theme": ctx["theme"],
            "evenement": r["evenement_id"], "etat": r["etat"]}


def creer_rdv(cfg, cx, rdv_id: int, titre=None, date=None, heure=None, duree=None, calendrier=None, lieu=None) -> dict:
    """Enregistre le rendez-vous au Calendrier, avec les réglages de l'utilisateur. Jamais deux fois."""
    f = fiche_rdv(cfg, cx, rdv_id)
    if f["evenement"]:
        raise DejaCree(f"le rendez-vous {rdv_id} est déjà au calendrier")
    titre = (titre or f["titre"]).strip()
    date = (date or f["date"]).strip()
    heure = f["heure"] if heure is None else heure.strip()
    duree = int(duree or f["duree"])
    calendrier = (calendrier or f["calendrier"]).strip()
    lieu = f["lieu"] if lieu is None else lieu.strip()
    if not _DATE.match(date):
        raise ValueError(f"date attendue en AAAA-MM-JJ : {date}")
    if heure and not re.match(r"^\d{1,2}:\d{2}$", heure):
        raise ValueError(f"heure attendue en HH:MM : {heure}")
    if not titre:
        raise ValueError("titre vide")
    if cfg.projections_actives:
        notes = _corps(cfg, _contexte(cx, f["fragment"]), f["fragment"])
        rep = _evenement(cfg, titre, date, heure, duree, calendrier, lieu, notes)
        eid, calendrier = rep["id"], rep["calendrier"]
    else:
        eid = "essai"
    cx.execute("UPDATE rdv SET evenement_id=?, objet=?, date=?, heure=?, duree_min=?, lieu=?, calendrier=?, "
               "etat='valide', maj=? WHERE id=?",
               (eid, titre, date, heure or None, duree, lieu or None, calendrier, time.time(), rdv_id))
    db.journal(cx, "rdv", json.dumps({"rdv": rdv_id, "calendrier": calendrier, "titre": titre, "date": date},
                                     ensure_ascii=False))
    cx.commit()
    return {"id": rdv_id, "evenement": eid, "calendrier": calendrier, "titre": titre, "date": date, "heure": heure}


def listes(cfg) -> dict:
    """Listes de Rappels et calendriers proposés dans les réglages."""
    return {"listes": listes_rappels(cfg), "calendriers": calendriers(cfg).get("calendriers", [])}


def projeter(cfg, cx, ref=None) -> dict:
    from . import connaissances
    stats = {"rappels_coches": retour_rappels(cfg, cx)}
    if cfg.connaissances_actives:
        stats["coffre"] = connaissances.ecrire(cfg, cx, ref)
    db.journal(cx, "projections", json.dumps(stats, ensure_ascii=False))
    cx.commit()
    return stats
