"""Ligne de commande de Trifold. `trifold tout` est le passage de fond."""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

from . import apprentissage, classement, db, edition, lecture, menage, projections, reglages
from .config import Config
from .referentiel import Referentiel
from .sources import papier

__version__ = "0.4.0"


def _verrou(cfg):
    f = open(cfg.data / ".verrou", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Un passage de Trifold tourne déjà.", file=sys.stderr)
        sys.exit(75)
    return f


def _sortie(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1, default=str))


def etat(cfg, cx) -> dict:
    q = lambda s, *a: cx.execute(s, a).fetchone()[0]
    return {
        "version": __version__,
        "documents": {r["source"]: r["n"] for r in cx.execute("SELECT source, COUNT(*) n FROM documents GROUP BY source")},
        "pages": {r["etat"]: r["n"] for r in cx.execute("SELECT etat, COUNT(*) n FROM pages GROUP BY etat")},
        "fragments": {r["etat"]: r["n"] for r in cx.execute("SELECT etat, COUNT(*) n FROM fragments GROUP BY etat")},
        "taches": {r["etat"]: r["n"] for r in cx.execute("SELECT etat, COUNT(*) n FROM taches GROUP BY etat")},
        "rdv": {r["etat"]: r["n"] for r in cx.execute("SELECT etat, COUNT(*) n FROM rdv GROUP BY etat")},
        "natures": {r["nature"]: r["n"] for r in cx.execute("SELECT nature, COUNT(*) n FROM fragments GROUP BY nature")},
        "precision": apprentissage.precision(cx),
        "dernier_passage": q("SELECT MAX(le) FROM journal WHERE quoi='tout'"),
        "textes_modifies": q("SELECT COUNT(*) FROM fragments WHERE texte_lu IS NOT NULL"),
        "textes_non_reportes": q("SELECT COUNT(*) FROM journal WHERE quoi='texte_non_reporte'"),
        "erreurs_24h": q("SELECT COUNT(*) FROM journal WHERE quoi LIKE 'erreur%' AND le > ?", time.time() - 86400),
        "moteur": cfg.moteur_lecture, "moteur_effectif": cfg.moteur, "ia_locale": cfg.ia_locale,
        "modele": cfg.modele, "seuil": cfg.seuil,
        "seuil_theme": cfg.seuil_theme, "seuil_aucun": cfg.seuil_aucun, "seuil_vision": cfg.seuil_vision,
    }


def _parseur() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="trifold", description="Range les notes manuscrites par dossier, thème et tâche.")
    ap.add_argument("-v", "--verbeux", action="store_true")
    sp = ap.add_subparsers(dest="cmd", required=True)

    p = sp.add_parser("ajoute", help="ajoute des scans ou photos")
    p.add_argument("fichiers", nargs="+")
    sp.add_parser("surveille", help="un passage sur les dossiers de dépôt")
    p = sp.add_parser("lecture")
    p.add_argument("--limite", type=int, default=40)
    p = sp.add_parser("classement")
    p.add_argument("--tout", action="store_true", help="reclasse aussi les fragments déjà classés d'office")
    p.add_argument("--sans-arbitrage", action="store_true")
    sp.add_parser("projections")
    p = sp.add_parser("tout", help="dépôts, lecture, classement, projections")
    p.add_argument("--limite", type=int, default=40)
    sp.add_parser("etat")
    p = sp.add_parser("a-trier")
    p.add_argument("--n", type=int, default=20)
    p = sp.add_parser("etiquette", help="pose l'étiquette de l'utilisateur")
    p.add_argument("fragment", type=int)
    p.add_argument("axe", choices=["dossier", "theme"])
    p.add_argument("valeur")
    p = sp.add_parser("valide", help="confirme les propositions de tête")
    p.add_argument("fragments", type=int, nargs="+")
    p = sp.add_parser("texte", help="texte ID [TEXTE | -] : fiche du texte, ou nouveau texte (- lit l'entrée standard)")
    p.add_argument("fragment", type=int)
    p.add_argument("texte", nargs="?")
    p.add_argument("--retablit", action="store_true", help="rend la lecture d'origine")
    p = sp.add_parser("tache", help="tache ID ETAT [ID…] : change l'état d'une ou plusieurs tâches")
    p.add_argument("id", type=int)
    p.add_argument("etat", choices=["validee", "rejetee", "faite"])
    p.add_argument("autres", type=int, nargs="*")
    p = sp.add_parser("rappel", help="fiche de rappel d'une tâche ; --cree l'inscrit dans Rappels")
    p.add_argument("id", type=int)
    p.add_argument("--titre")
    p.add_argument("--liste")
    p.add_argument("--echeance", help="AAAA-MM-JJ, vide pour aucune")
    p.add_argument("--priorite", type=int, choices=[0, 1, 5, 9])
    p.add_argument("--cree", action="store_true")
    p = sp.add_parser("rdv", help="fiche d'un rendez-vous ; --cree l'enregistre au Calendrier")
    p.add_argument("id", type=int)
    p.add_argument("--titre")
    p.add_argument("--date", help="AAAA-MM-JJ")
    p.add_argument("--heure", help="HH:MM, vide pour la journée entière")
    p.add_argument("--duree", type=int)
    p.add_argument("--calendrier")
    p.add_argument("--lieu")
    p.add_argument("--cree", action="store_true")
    p.add_argument("--rejette", action="store_true")
    sp.add_parser("poids", help="recalcule le poids des signaux")
    p = sp.add_parser("chercher")
    p.add_argument("mots", nargs="+")
    sp.add_parser("referentiel", help="dossiers et thèmes en JSON (app)")
    sp.add_parser("bruit", help="écarte les restes de découpage (fragments sans texte lisible)")
    sp.add_parser("natures", help="retrouve tâches et rendez-vous dans les fragments déjà lus, sans relecture")
    sp.add_parser("seuils", help="repose les étiquettes d'office selon les seuils de reglages.json")
    sp.add_parser("version")

    # --- réglages ---
    sp.add_parser("reglages", help="tous les réglages en JSON")
    sp.add_parser("listes", help="listes de Rappels et calendriers disponibles")
    p = sp.add_parser("themes", help="ajoute, modifie ou retire un thème")
    ss = p.add_subparsers(dest="geste", required=True)
    q = ss.add_parser("ajoute")
    q.add_argument("nom")
    for x in ("description", "mots", "liste", "calendrier"):
        q.add_argument(f"--{x}")
    q = ss.add_parser("modifie")
    q.add_argument("cle")
    for x in ("nom", "description", "mots", "liste", "calendrier"):
        q.add_argument(f"--{x}")
    q = ss.add_parser("retire")
    q.add_argument("cle")
    p = sp.add_parser("dossiers", help="ajoute, modifie ou retire un dossier")
    ss = p.add_subparsers(dest="geste", required=True)
    q = ss.add_parser("ajoute")
    q.add_argument("nom")
    q.add_argument("--theme", required=True)
    q.add_argument("--mots")
    q.add_argument("--code")
    q = ss.add_parser("modifie")
    q.add_argument("code")
    for x in ("nom", "theme", "mots"):
        q.add_argument(f"--{x}")
    q = ss.add_parser("retire")
    q.add_argument("code")
    p = sp.add_parser("position", help="position d'un thème ou d'un dossier")
    p.add_argument("cible", choices=["theme", "dossier"])
    p.add_argument("cle")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--adresse")
    g.add_argument("--ici", action="store_true")
    g.add_argument("--efface", action="store_true")
    p.add_argument("--rayon", type=float)
    p = sp.add_parser("racines", help="dossiers du Finder dont chaque sous-dossier est un dossier")
    p.add_argument("--ajoute")
    p.add_argument("--theme")
    p.add_argument("--retire")
    p = sp.add_parser("sources", help="dossiers scrutés pour les scans et photos")
    p.add_argument("--ajoute")
    p.add_argument("--nature", choices=["mixte", "scans", "photos"], default="mixte")
    p.add_argument("--retire")
    p = sp.add_parser("regle", help="change un réglage simple")
    p.add_argument("cle", choices=list(reglages.REGLES))
    p.add_argument("valeur")
    p = sp.add_parser("fond", help="passage de fond périodique")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--active", action="store_true")
    g.add_argument("--coupe", action="store_true")
    return ap


def _reglages(cfg, cx, a) -> None:
    """Gestes de réglage. Lève reglages.Refus si la demande est impossible."""
    R = reglages
    if a.cmd == "themes":
        if a.geste == "ajoute":
            R.theme_ajoute(cfg, a.nom, a.description, a.mots, a.liste, a.calendrier)
        elif a.geste == "modifie":
            R.theme_modifie(cfg, a.cle, a.nom, a.description, a.mots, a.liste, a.calendrier)
        else:
            R.theme_retire(cfg, cx, a.cle)
    elif a.cmd == "dossiers":
        if a.geste == "ajoute":
            R.dossier_ajoute(cfg, a.nom, a.theme, a.mots, a.code)
        elif a.geste == "modifie":
            R.dossier_modifie(cfg, a.code, a.nom, a.theme, a.mots)
        else:
            R.dossier_retire(cfg, cx, a.code)
    elif a.cmd == "position":
        R.position(cfg, a.cible, a.cle, a.adresse, a.ici, a.efface, a.rayon)
    elif a.cmd == "racines":
        if a.ajoute:
            if not a.theme:
                raise R.Refus("thème manquant (--theme)")
            R.racine_ajoute(cfg, a.ajoute, a.theme)
        elif a.retire:
            R.racine_retire(cfg, a.retire)
    elif a.cmd == "sources":
        if a.ajoute:
            R.source_ajoute(cfg, a.ajoute, a.nature)
        elif a.retire:
            R.source_retire(cfg, a.retire)
    elif a.cmd == "regle":
        R.regle(cfg, a.cle, a.valeur)
    elif a.cmd == "fond":
        R.fond(cfg, bool(a.active))


GESTES_REGLAGES = ("reglages", "themes", "dossiers", "position", "racines", "sources", "regle", "fond")


def main(argv=None) -> int:
    a = _parseur().parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbeux else logging.WARNING, format="%(name)s %(message)s")
    if a.cmd == "version":
        print(__version__)
        return 0
    cfg = Config().preparer()
    cx = db.ouvrir(cfg.base)

    if a.cmd in GESTES_REGLAGES:
        if a.cmd != "reglages":
            try:
                _reglages(cfg, cx, a)
            except reglages.Refus as e:
                print(str(e), file=sys.stderr)
                return 2
            cfg = Config().preparer()
        _sortie(reglages.etat_reglages(cfg))
        return 0
    if a.cmd == "listes":
        _sortie(projections.listes(cfg))
        return 0
    if a.cmd == "etat":
        _sortie(etat(cfg, cx))
        return 0
    if a.cmd == "referentiel":
        r = Referentiel(cfg)
        actifs = sorted(r.dossiers.values(), key=lambda d: (d.archive, -d.actif_le))
        _sortie({"dossiers": [{"code": d.code, "libelle": d.libelle, "theme": d.theme, "origine": d.origine}
                              for d in actifs],
                 "themes": [{"cle": t["cle"], "libelle": t["nom"]} for t in cfg.themes]})
        return 0
    if a.cmd == "a-trier":
        for f in cx.execute("SELECT id, texte FROM fragments WHERE etat='a_trier' ORDER BY maj DESC LIMIT ?", (a.n,)):
            props = cx.execute("SELECT axe, valeur, score FROM propositions WHERE fragment_id=? AND rang=0",
                               (f["id"],)).fetchall()
            print(f"#{f['id']} " + " · ".join(f"{p['axe']}={p['valeur']} ({p['score']:.2f})" for p in props))
            print("   " + f["texte"][:160].replace("\n", " "))
        return 0
    if a.cmd == "chercher":
        req = " ".join(f'"{m}"' for m in a.mots)
        for f in cx.execute("""SELECT f.id, snippet(fragments_fts, 0, '«', '»', '…', 12) s FROM fragments_fts
                               JOIN fragments f ON f.id=fragments_fts.rowid WHERE fragments_fts MATCH ? LIMIT 30""",
                            (req,)):
            print(f"#{f['id']} {f['s']}")
        return 0
    if a.cmd == "texte":
        try:
            if a.retablit:
                rep = edition.retablir(cx, a.fragment)
            elif a.texte is None:
                rep = edition.fiche(cx, a.fragment)
            else:
                rep = edition.modifier(cx, a.fragment, sys.stdin.read() if a.texte == "-" else a.texte)
        except (KeyError, ValueError) as e:
            print(str(e).strip("'"), file=sys.stderr)
            return 2
        _sortie(rep)
        return 0
    if a.cmd == "tache":
        cx.executemany("UPDATE taches SET etat=?, maj=? WHERE id=?",
                       [(a.etat, time.time(), i) for i in [a.id, *a.autres]])
        cx.commit()
        return 0
    if a.cmd in ("rappel", "rdv"):
        try:
            if a.cmd == "rappel":
                rep = (projections.creer_rappel(cfg, cx, a.id, a.titre, a.liste, a.echeance, a.priorite) if a.cree
                       else projections.fiche_rappel(cfg, cx, a.id))
            elif a.rejette:
                cx.execute("UPDATE rdv SET etat='rejete', maj=? WHERE id=? AND evenement_id IS NULL", (time.time(), a.id))
                cx.commit()
                rep = {"id": a.id, "etat": "rejete"}
            else:
                rep = (projections.creer_rdv(cfg, cx, a.id, a.titre, a.date, a.heure, a.duree, a.calendrier, a.lieu)
                       if a.cree else projections.fiche_rdv(cfg, cx, a.id))
        except projections.DejaCree as e:
            print(str(e), file=sys.stderr)
            return 3
        except (KeyError, ValueError, RuntimeError) as e:
            print(str(e).strip("'"), file=sys.stderr)
            return 2
        _sortie(rep)
        return 0
    if a.cmd == "poids":
        _sortie(apprentissage.recalculer_poids(cx))
        return 0

    # Gestes de l'utilisateur : hors du verrou du passage, l'app doit répondre même pendant une lecture.
    if a.cmd in ("etiquette", "valide"):
        ref = Referentiel(cfg)
        if a.cmd == "etiquette":
            if a.axe == "theme" and cfg.theme(a.valeur) is None:
                print(f"thème inconnu, choisir parmi {', '.join(t['cle'] for t in cfg.themes)}", file=sys.stderr)
                return 2
            if a.axe == "dossier" and a.valeur != classement.AUCUN and a.valeur not in ref.dossiers:
                print(f"dossier inconnu : {a.valeur}", file=sys.stderr)
                return 2
            apprentissage.etiqueter(cfg, cx, ref, a.fragment, a.axe, a.valeur)
        else:
            for fid in a.fragments:
                apprentissage.valider_tout(cfg, cx, ref, fid)
        return 0

    verrou = _verrou(cfg)
    ref = Referentiel(cfg)
    if a.cmd == "bruit":
        _sortie({"bruit": menage.marquer_bruit(cx)})
    elif a.cmd == "natures":
        _sortie(menage.natures(cx))
    elif a.cmd == "seuils":
        _sortie({"changes": classement.appliquer_seuils(cfg, cx)})
    elif a.cmd == "ajoute":
        _sortie([papier.ajouter(cfg, cx, Path(f)) for f in a.fichiers])
    elif a.cmd == "surveille":
        _sortie(papier.surveiller(cfg, cx))
    elif a.cmd == "lecture":
        _sortie(lecture.lire(cfg, cx, ref, a.limite))
    elif a.cmd == "classement":
        _sortie(classement.classer(cfg, cx, ref, tout=a.tout, arbitrage=not a.sans_arbitrage))
    elif a.cmd == "projections":
        _sortie(projections.projeter(cfg, cx, ref))
    elif a.cmd == "tout":
        res = {}
        res["depots"] = papier.surveiller(cfg, cx)
        res["lecture"] = lecture.lire(cfg, cx, ref, a.limite)
        res["menage"] = {"bruit": menage.marquer_bruit(cx), **menage.natures(cx)}
        res["classement"] = classement.classer(cfg, cx, ref)
        if datetime.now().hour < 7:
            res["poids"] = apprentissage.recalculer_poids(cx)
        res["projections"] = projections.projeter(cfg, cx, ref)
        db.journal(cx, "tout", json.dumps(res, ensure_ascii=False, default=str)[:4000])
        cx.commit()
        _sortie(res)
    verrou.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
