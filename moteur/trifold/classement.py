"""Classement des fragments sur deux axes, dossier et thème.

Chaque candidat reçoit des signaux entre 0 et 1, pondérés par `poids_signaux`.
Somme pondérée S, confiance = (1 - e^(-S/1,2)) × S1 / (S1 + S2), S2 étant le second candidat.
Au-dessus du seuil, l'étiquette est posée d'office (origine auto). Sinon, le fragment va « à trier ».
Une étiquette posée par l'utilisateur n'est jamais remplacée.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
from collections import defaultdict

from . import db
from .aide import AideIndisponible, appeler, modele_texte
from .referentiel import Referentiel, mots, normaliser

log = logging.getLogger("trifold.classement")

AUCUN = "aucun"
MARQUE_SURE = 0.92

def seuil_pour(cfg, axe: str, valeur: str) -> float:
    """Seuil d'office par axe. Un vrai dossier reste exigeant, un thème ou « aucun dossier » l'est moins."""
    if axe == "theme":
        return cfg.seuil_theme
    return cfg.seuil_aucun if valeur == AUCUN else cfg.seuil


def confiance(s1: float, s2: float) -> float:
    if s1 <= 0:
        return 0.0
    return (1 - math.exp(-s1 / 1.2)) * (s1 / (s1 + s2))


def _poids(cx) -> dict[str, float]:
    return {r["signal"]: r["poids"] for r in cx.execute("SELECT signal, poids FROM poids_signaux")}


def _distance_km(a, b, c, d) -> float:
    r = 6371
    p1, p2 = math.radians(a), math.radians(c)
    dp, dl = p2 - p1, math.radians(d - b)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _proximite(page, position) -> float:
    """1 si la page a été prise dans le rayon du lieu, décroît jusqu'à deux rayons, 0 au-delà."""
    if page is None or not position or page["lat"] is None or page["lon"] is None:
        return 0.0
    rayon = max(0.05, float(position.get("rayon_km") or 1.0))
    d = _distance_km(page["lat"], page["lon"], position["lat"], position["lon"])
    if d <= rayon:
        return 1.0
    return max(0.0, 1.0 - (d - rayon) / rayon)


class Classeur:
    def __init__(self, cfg, cx, ref: Referentiel):
        self.cfg, self.cx, self.ref = cfg, cx, ref
        self.poids = _poids(cx)
        self._agenda_cache: dict[int, list] = {}
        self.alias = defaultdict(list)
        for r in cx.execute("SELECT terme, axe, valeur, poids FROM alias"):
            self.alias[r["axe"]].append((r["terme"], r["valeur"], r["poids"]))
        self.lieux = cx.execute("SELECT * FROM lieux").fetchall()

    # --- Signaux par candidat --------------------------------------------------

    def _evenements(self, t: float):
        jour = int(t // 86400)
        if jour not in self._agenda_cache:
            self._agenda_cache[jour] = self.ref.agenda(jour * 86400 - 86400, jour * 86400 + 2 * 86400)
        return [e for e in self._agenda_cache[jour] if e.debut - 900 <= t <= e.fin + 1800]

    def signaux_dossier(self, frag, page, doc, voisins: dict[str, float]) -> dict[str, dict[str, float]]:
        cand: dict[str, dict[str, float]] = defaultdict(dict)
        texte = f"{frag['texte']} {frag['sujet'] or ''} {' '.join(json.loads(frag['personnes'] or '[]'))}"
        t_mots = mots(texte)
        t_norm = " " + normaliser(re.sub(r"[‐‑–—]", "-", texte)) + " "

        if frag["marque_dossier"] and frag["marque_dossier"] in self.ref.dossiers:
            cand[frag["marque_dossier"]]["marque"] = 1.0
        for d in self.ref.dossiers.values():
            # Code d'un dossier créé dans l'app ou venu d'un connecteur, écrit tel quel sur la page.
            if d.origine in ("manuel", "connecteur") and len(d.code) >= 3 and \
                    re.search(rf"(?<![a-z0-9]){re.escape(normaliser(d.code))}(?![a-z0-9])", t_norm):
                cand[d.code]["marque"] = max(cand[d.code].get("marque", 0), 0.9)

        if page["heure_fiable"] and page["ecrite_le"]:
            for e in self._evenements(page["ecrite_le"]):
                if e.dossier:
                    cand[e.dossier]["moment"] = 1.0

        if page["lat"] is not None:
            for l in self.lieux:
                if l["axe"] == "dossier" and _distance_km(page["lat"], page["lon"], l["lat"], l["lon"]) < 0.3:
                    cand[l["valeur"]]["lieu"] = min(1.0, 0.5 + 0.1 * l["vu"])
            for d in self.ref.dossiers.values():
                s = _proximite(page, d.position)
                if s:
                    cand[d.code]["position"] = s

        imp = mots(frag["imprime"] or "")
        rang = normaliser(doc["dossier_tablette"] or "") + " " + normaliser(doc["nom"] or "")
        for d in self.ref.dossiers.values():
            dm = d.mots
            if not dm:
                continue
            titre = mots(d.titre)
            commun = t_mots & dm
            if commun:
                s = len(commun) / min(4, len(dm))
                if titre and titre <= t_mots:
                    s += 0.5
                cand[d.code]["mots"] = min(1.0, s) * (0.6 if d.archive else 1.0)
            if imp and imp & dm:
                cand[d.code]["imprime"] = min(1.0, len(imp & dm) / min(3, len(dm)))
            if titre and all(c in rang for c in titre):
                cand[d.code]["rangement"] = 1.0

        for terme, valeur, p in self.alias["dossier"]:
            if f" {terme} " in t_norm and valeur in self.ref.dossiers:
                cand[valeur]["alias"] = max(cand[valeur].get("alias", 0), min(1.0, 0.4 + 0.2 * p))

        for valeur, s in voisins.items():
            if valeur in self.ref.dossiers:
                cand[valeur]["voisinage"] = s
        return cand

    def signaux_theme(self, frag, dossier_retenu: str | None, score_dossier: float,
                      voisins: dict[str, float], page=None) -> dict[str, dict[str, float]]:
        cand: dict[str, dict[str, float]] = defaultdict(dict)
        texte = f"{frag['texte']} {frag['sujet'] or ''} {frag['imprime'] or ''}"
        t_mots = set(normaliser(texte).split())
        t_norm = " " + normaliser(re.sub(r"[‐‑–—]", "-", texte)) + " "
        # Un dossier porte son thème : le dossier retenu emporte le thème.
        d = self.ref.dossiers.get(dossier_retenu or "")
        if d is not None and d.theme:
            cand[d.theme]["dossier"] = score_dossier
        for t in self.cfg.themes:
            liste = set(normaliser(" ".join(t["mots"])).split())
            commun = t_mots & liste
            if commun:
                cand[t["cle"]]["mots"] = min(1.0, len(commun) / 3)
            s = _proximite(page, t["position"])
            if s:
                cand[t["cle"]]["position"] = s
        cles = {t["cle"] for t in self.cfg.themes}
        for terme, valeur, p in self.alias["theme"]:
            if f" {terme} " in t_norm and valeur in cles:
                cand[valeur]["alias"] = max(cand[valeur].get("alias", 0), min(1.0, 0.4 + 0.2 * p))
        for valeur, s in voisins.items():
            if valeur in cles:
                cand[valeur]["voisinage"] = s
        return {v: sig for v, sig in cand.items() if v in cles}

    # --- Score ------------------------------------------------------------------

    def classer_candidats(self, cand: dict[str, dict[str, float]]) -> list[tuple[str, float, dict]]:
        sommes = []
        for valeur, sig in cand.items():
            if not any(v > 0 for v in sig.values()):
                continue
            apports = {k: round(self.poids.get(k, 1.0) * v, 3) for k, v in sig.items() if v > 0}
            sommes.append((valeur, sum(apports.values()), apports))
        sommes.sort(key=lambda x: -x[1])
        sortie = []
        for i, (valeur, s, apports) in enumerate(sommes[:5]):
            autre = sommes[1][1] if i == 0 and len(sommes) > 1 else (sommes[0][1] if i > 0 else 0.0)
            c = confiance(s, autre)
            # Un code de dossier écrit sur la page que nul autre candidat ne porte emporte la décision.
            if i == 0 and "marque" in apports and not any("marque" in a for _, _, a in sommes[1:]):
                c = max(c, MARQUE_SURE)
            sortie.append((valeur, c, apports))
        return sortie

    def _voisins(self, frag, axe: str) -> dict[str, float]:
        """Étiquettes des fragments proches : même page (0,8), même document (0,5)."""
        sortie: dict[str, float] = {}
        for r in self.cx.execute("""SELECT e.valeur, f.page_id = ? AS meme_page FROM fragments f
                                    JOIN etiquettes e ON e.fragment_id=f.id AND e.axe=?
                                    JOIN pages p ON p.id=f.page_id
                                    WHERE p.document_id=(SELECT document_id FROM pages WHERE id=?) AND f.id != ?""",
                                 (frag["page_id"], axe, frag["page_id"], frag["id"])):
            s = 0.8 if r["meme_page"] else 0.5
            if r["valeur"] != AUCUN:
                sortie[r["valeur"]] = max(sortie.get(r["valeur"], 0), s)
        return sortie

    # --- Passage ----------------------------------------------------------------

    def classer_fragment(self, frag) -> dict:
        page = self.cx.execute("SELECT * FROM pages WHERE id=?", (frag["page_id"],)).fetchone()
        doc = self.cx.execute("SELECT * FROM documents WHERE id=?", (page["document_id"],)).fetchone()
        self.cx.execute("DELETE FROM propositions WHERE fragment_id=?", (frag["id"],))
        resultat = {}
        manuel = {r["axe"]: r["valeur"] for r in self.cx.execute(
            "SELECT axe, valeur FROM etiquettes WHERE fragment_id=? AND origine=?", (frag["id"], db.ORIGINE))}

        cand_d = self.signaux_dossier(frag, page, doc, self._voisins(frag, "dossier"))
        props_d = self.classer_candidats(cand_d)
        if not props_d or props_d[0][1] < 0.25:
            cand_d[AUCUN]["absence"] = 1.0 - (props_d[0][1] if props_d else 0.0)
            props_d = self.classer_candidats(cand_d)
        dossier = manuel.get("dossier") or props_d[0][0]
        score_d = 1.0 if "dossier" in manuel else props_d[0][1]
        props_t = self.classer_candidats(self.signaux_theme(frag, dossier, score_d, self._voisins(frag, "theme"), page))
        if not props_t and self.cfg.theme_defaut:
            props_t = [(self.cfg.theme_defaut, 0.3, {"defaut": 0.3})]

        for axe, props in (("dossier", props_d), ("theme", props_t)):
            if not props:  # aucun thème déclaré
                continue
            for rang, (valeur, score, apports) in enumerate(props):
                libelle = self._libelle(axe, valeur)
                self.cx.execute("INSERT INTO propositions(fragment_id, axe, valeur, libelle, score, rang, explication) "
                                "VALUES (?,?,?,?,?,?,?)",
                                (frag["id"], axe, valeur, libelle, round(score, 4), rang, json.dumps(apports)))
            if axe in manuel:
                resultat[axe] = (manuel[axe], 1.0)
                continue
            valeur, score, _ = props[0]
            resultat[axe] = (valeur, score)
            if score >= seuil_pour(self.cfg, axe, valeur):
                self.cx.execute("""INSERT INTO etiquettes(fragment_id, axe, valeur, libelle, origine, le)
                                   VALUES (?,?,?,?, 'auto', ?) ON CONFLICT(fragment_id, axe) DO UPDATE SET
                                   valeur=excluded.valeur, libelle=excluded.libelle, le=excluded.le
                                   WHERE etiquettes.origine='auto'""",
                                (frag["id"], axe, valeur, self._libelle(axe, valeur), time.time()))
            else:
                self.cx.execute("DELETE FROM etiquettes WHERE fragment_id=? AND axe=? AND origine='auto'",
                                (frag["id"], axe))
        n_auto = self.cx.execute("SELECT COUNT(*) FROM etiquettes WHERE fragment_id=?", (frag["id"],)).fetchone()[0]
        etat = "valide" if len(manuel) == 2 else ("auto" if n_auto == 2 else "a_trier")
        self.cx.execute("UPDATE fragments SET etat=?, maj=? WHERE id=?", (etat, time.time(), frag["id"]))
        return {"dossier": resultat["dossier"], "theme": resultat.get("theme", (None, 0.0)), "etat": etat}

    def _libelle(self, axe: str, valeur: str) -> str:
        if axe == "dossier":
            d = self.ref.dossiers.get(valeur)
            return d.libelle if d else "Hors dossier"
        return self.cfg.nom_theme(valeur)


def arbitrer(cfg, cx, ref: Referentiel, limite: int = 15) -> int:
    """Pour les fragments à trier, le modèle choisit parmi les candidats. Un appel par lot.

    Claude s'il est permis, Apple Intelligence sinon (toujours avec « IA locales uniquement »).
    Coupé proprement si aucun modèle n'est là, et toujours sur une base d'essai.
    """
    modele = modele_texte(cfg)
    if modele is None:
        return 0
    lignes = cx.execute("""SELECT f.id, f.texte, f.sujet FROM fragments f WHERE f.etat='a_trier'
                           AND NOT EXISTS (SELECT 1 FROM propositions p WHERE p.fragment_id=f.id
                                           AND p.explication LIKE '%modele%')
                           ORDER BY f.maj DESC LIMIT ?""", (limite,)).fetchall()
    if not lignes:
        return 0
    fragments = []
    for f in lignes:
        cands = [r["valeur"] for r in cx.execute(
            "SELECT valeur FROM propositions WHERE fragment_id=? AND axe='dossier' ORDER BY rang LIMIT 4", (f["id"],))]
        fragments.append({"id": f["id"], "texte": f["texte"][:900],
                          "candidats": [{"code": c, "libelle": ref.dossiers[c].libelle}
                                        for c in cands if c in ref.dossiers]})
    entree = {"themes": [{"cle": t["cle"], "nom": t["nom"], "description": t["description"]} for t in cfg.themes],
              "fragments": fragments}
    try:
        if modele == "claude":
            rep = _arbitrer_claude(cfg, entree)
        else:
            rep = appeler(cfg, "arbitrer", entree=entree, timeout=180) or {}
    except Exception as e:  # aide absente, modèle indisponible, réponse illisible : l'arbitrage attend
        log.info("arbitrage coupé : %s", e)
        return 0
    classeur = Classeur(cfg, cx, ref)
    n = 0
    for c in rep.get("choix", []):
        fid = int(c.get("id", 0))
        cert = max(0.0, min(1.0, float(c.get("certitude") or 0)))
        frag = cx.execute("SELECT * FROM fragments WHERE id=?", (fid,)).fetchone()
        if not frag:
            continue
        # Le signal « modele » est ajouté puis le fragment est reclassé sur l'ensemble des signaux.
        _ajouter_modele(classeur, frag, "dossier", c.get("dossier"), cert)
        _ajouter_modele(classeur, frag, "theme", c.get("theme"), cert)
        n += 1
    cx.commit()
    return n


def _arbitrer_claude(cfg, entree: dict) -> dict:
    from .lecture import appeler_claude, _extraire_json

    themes = "\n".join(f"- {t['cle']} : {t['nom']} — {t['description']}" for t in entree["themes"])
    blocs = []
    for f in entree["fragments"]:
        desc = "; ".join(f"{c['code']} = {c['libelle']}" for c in f["candidats"]) or "aucun"
        blocs.append(f"### Fragment {f['id']}\n{f['texte']}\nCandidats dossier : {desc}")
    invite = ("Tu classes des notes manuscrites" + (f" ({cfg.profil})" if cfg.profil else "") + ".\n"
              "Pour chaque fragment, choisis le dossier parmi les candidats (ou « aucun ») et le thème parmi :\n"
              + themes + "\nRéponds uniquement par ce JSON :\n"
              '{"choix":[{"id":<n>,"dossier":"<code ou aucun>","theme":"<clé>","certitude":<0 à 1>}]}\n\n'
              + "\n\n".join(blocs))
    return _extraire_json(appeler_claude(cfg, invite))


def _ajouter_modele(classeur: Classeur, frag, axe: str, valeur, cert: float) -> None:
    if not valeur:
        return
    cx = classeur.cx
    props = {r["valeur"]: json.loads(r["explication"]) for r in cx.execute(
        "SELECT valeur, explication FROM propositions WHERE fragment_id=? AND axe=?", (frag["id"], axe))}
    cand = {v: {k: s / classeur.poids.get(k, 1.0) for k, s in e.items() if k in classeur.poids}
            for v, e in props.items()}
    cand.setdefault(valeur, {})["modele"] = cert
    classes = classeur.classer_candidats(cand)
    cx.execute("DELETE FROM propositions WHERE fragment_id=? AND axe=?", (frag["id"], axe))
    for rang, (v, score, apports) in enumerate(classes):
        cx.execute("INSERT INTO propositions(fragment_id, axe, valeur, libelle, score, rang, explication) "
                   "VALUES (?,?,?,?,?,?,?)", (frag["id"], axe, v, classeur._libelle(axe, v), round(score, 4),
                                              rang, json.dumps(apports)))
    manuel = cx.execute("SELECT 1 FROM etiquettes WHERE fragment_id=? AND axe=? AND origine=?",
                        (frag["id"], axe, db.ORIGINE)).fetchone()
    if classes and classes[0][1] >= seuil_pour(classeur.cfg, axe, classes[0][0]) and not manuel:
        v = classes[0][0]
        cx.execute("""INSERT INTO etiquettes(fragment_id, axe, valeur, libelle, origine, le) VALUES (?,?,?,?, 'auto', ?)
                      ON CONFLICT(fragment_id, axe) DO UPDATE SET valeur=excluded.valeur, libelle=excluded.libelle,
                      le=excluded.le WHERE etiquettes.origine='auto'""",
                   (frag["id"], axe, v, classeur._libelle(axe, v), time.time()))
    n = cx.execute("SELECT COUNT(*) FROM etiquettes WHERE fragment_id=?", (frag["id"],)).fetchone()[0]
    if n == 2 and frag["etat"] == "a_trier":
        cx.execute("UPDATE fragments SET etat='auto' WHERE id=?", (frag["id"],))


def appliquer_seuils(cfg, cx) -> int:
    """Repose les étiquettes d'office selon les seuils du moment, sur les propositions déjà calculées.

    Aucun recalcul : le signal « modele » de l'arbitrage, gardé dans les propositions, n'est pas perdu.
    Rend le nombre de fragments qui changent d'état.
    """
    n = 0
    maintenant = time.time()
    for f in cx.execute("SELECT id, etat FROM fragments WHERE etat IN ('a_trier', 'auto')").fetchall():
        manuel = {r["axe"] for r in cx.execute(
            "SELECT axe FROM etiquettes WHERE fragment_id=? AND origine=?", (f["id"], db.ORIGINE))}
        poses = 0
        for axe in ("dossier", "theme"):
            if axe in manuel:
                poses += 1
                continue
            p = cx.execute("SELECT valeur, libelle, score FROM propositions WHERE fragment_id=? AND axe=? AND rang=0",
                           (f["id"], axe)).fetchone()
            if p and p["score"] >= seuil_pour(cfg, axe, p["valeur"]):
                cx.execute("""INSERT INTO etiquettes(fragment_id, axe, valeur, libelle, origine, le)
                              VALUES (?,?,?,?, 'auto', ?) ON CONFLICT(fragment_id, axe) DO UPDATE SET
                              valeur=excluded.valeur, libelle=excluded.libelle, le=excluded.le
                              WHERE etiquettes.origine='auto'""",
                           (f["id"], axe, p["valeur"], p["libelle"], maintenant))
                poses += 1
            else:
                cx.execute("DELETE FROM etiquettes WHERE fragment_id=? AND axe=? AND origine='auto'", (f["id"], axe))
        etat = "auto" if poses == 2 else "a_trier"
        if etat != f["etat"]:
            cx.execute("UPDATE fragments SET etat=?, maj=? WHERE id=?", (etat, maintenant, f["id"]))
            n += 1
    cx.commit()
    return n


def classer(cfg, cx, ref: Referentiel, tout: bool = False, arbitrage: bool = True) -> dict:
    classeur = Classeur(cfg, cx, ref)
    filtre = "etat NOT IN ('valide', 'bruit')" if tout else "etat='a_classer'"
    stats = {"fragments": 0, "auto": 0, "a_trier": 0, "arbitres": 0}
    for f in cx.execute(f"SELECT * FROM fragments WHERE {filtre} ORDER BY page_id, ordre").fetchall():
        r = classeur.classer_fragment(f)
        stats["fragments"] += 1
        stats[r["etat"]] = stats.get(r["etat"], 0) + 1
    cx.commit()
    if arbitrage:
        stats["arbitres"] = arbitrer(cfg, cx, ref)
    stats["seuils"] = appliquer_seuils(cfg, cx)
    stats["auto"] = cx.execute("SELECT COUNT(*) FROM fragments WHERE etat='auto'").fetchone()[0]
    stats["a_trier"] = cx.execute("SELECT COUNT(*) FROM fragments WHERE etat='a_trier'").fetchone()[0]
    db.journal(cx, "classement", json.dumps(stats))
    cx.commit()
    return stats
