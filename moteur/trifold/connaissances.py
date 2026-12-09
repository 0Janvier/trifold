"""Base de connaissances en Markdown, dans un dossier choisi dans le Finder (iCloud Drive par défaut).

Une note par fragment, un fichier par dossier et par thème (texte en ordre chronologique inverse),
un compte rendu par réunion, un journal par jour. Trifold n'écrit que sous `cfg.coffre`.
Le contenu généré tient entre deux marqueurs. Ce que l'utilisateur écrit sous « ## Mes notes » est conservé.
Le chemin d'une note est figé à sa première écriture : un reclassement ne renomme rien.
Les liens sont des liens Markdown relatifs, lisibles par tout éditeur et par Aperçu rapide.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from .aide import AideIndisponible, appeler, modele_texte

log = logging.getLogger("trifold.connaissances")

DEBUT, FIN, MES_NOTES = "<!-- trifold:debut -->", "<!-- trifold:fin -->", "## Mes notes"
NATURES = {"tache": "tâche", "rdv": "rendez-vous", "information": "information"}
REUNIONS_PAR_PASSAGE = 3  # comptes rendus rédigés par passage, le reste attend le passage suivant


def nom_sur(texte: str, longueur: int = 70) -> str:
    """Nom de fichier NFC, sans caractère gênant pour le Finder ou les liens Markdown."""
    t = unicodedata.normalize("NFC", texte or "")
    t = re.sub(r'[\\/:*?"<>|#^\[\]\n\r\t]+', " ", t)
    t = re.sub(r"\s+", " ", t).strip(" .")
    return t[:longueur].rstrip(" .") or "sans titre"


def _yaml(v) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(_yaml(x) for x in v) + "]"
    if isinstance(v, (int, float)):
        return str(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _tete(champs: dict) -> str:
    return "---\n" + "\n".join(f"{k}: {_yaml(v)}" for k, v in champs.items() if v not in (None, "", [])) + "\n---\n"


class Coffre:
    def __init__(self, cfg, cx, ref=None):
        self.cfg, self.cx, self.ref = cfg, cx, ref
        self.racine = cfg.coffre
        self.ecrits = 0
        self._depuis = ""   # note en cours d'écriture, base des liens relatifs
        self.cles_themes = [t["cle"] for t in cfg.themes]
        self.nom_theme = cfg.nom_theme

    # --- Écriture -------------------------------------------------------------

    def _relatif(self, rel: str) -> str:
        base = str(PurePosixPath(self._depuis).parent)
        return quote(os.path.relpath(rel, base if base != "." else "."), safe="/()·',-")

    def lien(self, rel: str | None, texte: str | None = None) -> str:
        if not rel:
            return texte or ""
        return f"[{texte or PurePosixPath(rel).stem}]({self._relatif(rel)})"

    def image_md(self, rel: str) -> str:
        return f"![Page]({self._relatif(rel)})"

    def ouvrir(self, cle: str, propose: str) -> str:
        """Réserve le chemin d'une note et la prend comme base des liens qui suivent."""
        self._depuis = self.chemin(cle, propose)
        return self._depuis

    def chemin(self, cle: str, propose: str) -> str:
        """Chemin figé d'une note. Le premier chemin proposé reste, même si le classement change."""
        propose = unicodedata.normalize("NFC", propose)
        r = self.cx.execute("SELECT chemin FROM notes_coffre WHERE cle=?", (cle,)).fetchone()
        if r:
            return r["chemin"]
        rel, n = propose, 2
        while (self.cx.execute("SELECT 1 FROM notes_coffre WHERE chemin=?", (rel,)).fetchone()
               or (self.racine / rel).exists()):
            rel = re.sub(r"(\.\w+)$", rf" ({n})\1", propose)
            n += 1
        self.cx.execute("INSERT INTO notes_coffre(cle, chemin) VALUES (?, ?)", (cle, rel))
        return rel

    def ecrire(self, cle: str, propose: str, tete: dict, corps: str) -> str:
        rel = self.chemin(cle, propose)
        genere = _tete(tete) + f"\n{DEBUT}\n{corps.strip()}\n{FIN}\n"
        # « updated » ne compte pas dans l'empreinte, sinon chaque passage réécrirait tout.
        empreinte = hashlib.sha1(re.sub(r"^updated: .*\n", "", genere, flags=re.M).encode()).hexdigest()
        fichier = self.racine / rel
        connu = self.cx.execute("SELECT empreinte FROM notes_coffre WHERE cle=?", (cle,)).fetchone()
        if connu and connu["empreinte"] == empreinte and fichier.exists():
            return rel
        notes = ""
        if fichier.exists():
            ancien = fichier.read_text(errors="ignore")
            if MES_NOTES in ancien:
                notes = ancien.split(MES_NOTES, 1)[1]
        fichier.parent.mkdir(parents=True, exist_ok=True)
        tmp = fichier.with_name(fichier.name + ".tmp")
        tmp.write_text(genere + f"\n{MES_NOTES}" + (notes if notes.strip() else "\n"))
        tmp.replace(fichier)
        self.cx.execute("UPDATE notes_coffre SET empreinte=? WHERE cle=?", (empreinte, cle))
        self.ecrits += 1
        return rel

    def image(self, page) -> str | None:
        """Copie réduite de la page (JPEG 1600 px). L'original n'est jamais modifié."""
        if not page["image"] or not Path(page["image"]).exists():
            return None
        rel = f"_pages/{nom_sur(page['document_id'].replace(':', '-'), 60)}-p{page['numero']}.jpg"
        cible = self.racine / rel
        if not cible.exists():
            try:
                from PIL import Image
                cible.parent.mkdir(parents=True, exist_ok=True)
                with Image.open(page["image"]) as im:
                    im = im.convert("RGB")
                    im.thumbnail((1600, 1600))
                    im.save(cible, "JPEG", quality=80)
            except Exception as e:
                log.info("image %s : %s", page["image"], e)
                return None
        return rel

    # --- Lecture de la base ---------------------------------------------------

    def fragments(self) -> list[dict]:
        lignes = self.cx.execute("""
            SELECT f.id, f.texte, f.sujet, f.personnes, f.nature, f.etat, f.date_ecrite, f.ordre,
                   p.id AS page_id, p.numero, p.image, p.ecrite_le, p.document_id, p.reunion,
                   d.nom AS document, d.source
            FROM fragments f JOIN pages p ON p.id=f.page_id JOIN documents d ON d.id=p.document_id
            WHERE f.etat IN ('auto', 'a_trier', 'valide') ORDER BY p.ecrite_le, p.numero, f.ordre""").fetchall()
        axes: dict[int, dict] = defaultdict(dict)
        for r in self.cx.execute("SELECT fragment_id, axe, valeur, libelle FROM propositions WHERE rang=0"):
            axes[r["fragment_id"]][r["axe"]] = (r["valeur"], r["libelle"])
        for r in self.cx.execute("SELECT fragment_id, axe, valeur, libelle FROM etiquettes"):
            axes[r["fragment_id"]][r["axe"]] = (r["valeur"], r["libelle"])
        taches, rdvs = defaultdict(list), defaultdict(list)
        for t in self.cx.execute("SELECT * FROM taches WHERE etat != 'rejetee' ORDER BY id"):
            taches[t["fragment_id"]].append(dict(t))
        for r in self.cx.execute("SELECT * FROM rdv WHERE etat != 'rejete' ORDER BY date, heure"):
            rdvs[r["fragment_id"]].append(dict(r))
        sortie = []
        for l in lignes:
            f = dict(l)
            classe = f["etat"] in ("auto", "valide")
            d = axes[f["id"]].get("dossier")
            t = axes[f["id"]].get("theme")
            f["dossier"] = d[0] if d and d[0] != "aucun" else None
            f["theme"] = t[0] if t and t[0] in self.cles_themes else None
            f["classe"] = classe
            f["quand"] = datetime.fromtimestamp(f["ecrite_le"] or 0)
            f["taches"], f["rdv"] = taches[f["id"]], rdvs[f["id"]]
            sortie.append(f)
        return sortie

    def nom_dossier(self, code: str) -> tuple[str, str | None]:
        """Nom de fichier et thème d'un dossier. Hors référentiel, le code sert de nom."""
        d = self.ref.dossiers.get(code) if self.ref else None
        if d is not None:
            return d.nom, d.theme
        return (code.split(":", 1)[1] if code[:2] == "f:" else code), None

    # --- Notes ----------------------------------------------------------------

    def note_fragment(self, f: dict, liens: dict) -> str:
        q = f["quand"]
        sujet = f["sujet"] or f["texte"].split("\n")[0]
        propose = f"Fragments/{q:%Y}/{q:%m}/{q:%Y-%m-%d %Hh%M} · {nom_sur(sujet, 50)} (#{f['id']}).md"
        self.ouvrir(f"fragment:{f['id']}", propose)
        img = self.image(f)
        corps = [f"# {sujet.strip() or 'Note manuscrite'}", "", f["texte"].strip(), ""]
        if f["taches"]:
            corps += ["## Tâches", *[self._ligne_tache(t) for t in f["taches"]], ""]
        if f["rdv"]:
            corps += ["## Rendez-vous", *[self._ligne_rdv(r) for r in f["rdv"]], ""]
        if img:
            corps += [self.image_md(img), ""]
        rattache = [self.lien(liens.get(f"dossier:{f['dossier']}"), "Dossier") if f["dossier"] else "",
                    self.lien(liens.get(f"theme:{f['theme']}"), self.nom_theme(f["theme"])) if f["theme"] else "",
                    self.lien(f"Journal/{q:%Y-%m-%d}.md", f"{q:%d/%m/%Y}")]
        corps.append(" · ".join(x for x in rattache if x))
        dossier = self.nom_dossier(f["dossier"])[0] if f["dossier"] else None
        tete = {"type": "note-manuscrite", "nature": f["nature"], "titre": sujet.strip()[:120],
                "created": f"{q:%Y-%m-%d}", "updated": f"{datetime.now():%Y-%m-%d}",
                "statut": "classé" if f["classe"] else "à trier", "source": f["source"], "document": f["document"],
                "page": f["numero"], "dossier": dossier, "theme": self.nom_theme(f["theme"]) if f["theme"] else None,
                "personnes": json.loads(f["personnes"] or "[]"), "fragment_id": f["id"], "tags": ["trifold"]}
        return self.ecrire(f"fragment:{f['id']}", propose, tete, "\n".join(corps))

    @staticmethod
    def _ligne_tache(t: dict) -> str:
        etat = "rappel créé" if t["rappel_id"] and t["etat"] == "validee" else {"faite": "fait", "proposee": "à régler"}.get(t["etat"], "")
        ech = f" (échéance {t['echeance'][8:10]}/{t['echeance'][5:7]}/{t['echeance'][:4]})" if t["echeance"] and len(t["echeance"]) >= 10 else ""
        return f"- [{'x' if t['etat'] == 'faite' else ' '}] {t['titre'] or t['action']}{ech}" + (f" · {etat}" if etat else "")

    @staticmethod
    def _ligne_rdv(r: dict) -> str:
        jour = f"{r['date'][8:10]}/{r['date'][5:7]}/{r['date'][:4]}" if r["date"] else "date à préciser"
        heure = f" à {r['heure'].replace(':', ' h ')}" if r["heure"] else ""
        lieu = f", {r['lieu']}" if r["lieu"] else ""
        etat = f"au calendrier {r['calendrier'] or ''}".strip() if r["evenement_id"] else "à enregistrer"
        return f"- {jour}{heure} · {r['objet']}{lieu} · {etat}"

    def _entrees(self, frags: list[dict], liens: dict) -> list[str]:
        """Entrées datées, la plus récente en tête."""
        sortie = []
        for f in sorted(frags, key=lambda x: (x["ecrite_le"] or 0, x["id"]), reverse=True):
            sortie += [f"### {f['quand']:%d/%m/%Y}" + (f" · {f['sujet'].strip()}" if f["sujet"] else ""), "",
                       f["texte"].strip(), "", self.lien(liens.get(f"fragment:{f['id']}"), "note et page"), ""]
        return sortie

    def _suivi(self, frags: list[dict]) -> list[str]:
        taches = [t for f in frags for t in f["taches"] if t["etat"] in ("proposee", "validee")]
        rdvs = [r for f in frags for r in f["rdv"] if (r["date"] or "") >= f"{datetime.now():%Y-%m-%d}"]
        sortie = []
        if taches:
            sortie += ["## Tâches ouvertes", *[self._ligne_tache(t) for t in taches], ""]
        if rdvs:
            sortie += ["## Rendez-vous à venir", *[self._ligne_rdv(r) for r in rdvs], ""]
        return sortie

    def note_dossier(self, code: str, frags: list[dict], liens: dict) -> str:
        nom, theme = self.nom_dossier(code)
        theme = theme or next((f["theme"] for f in frags if f["theme"]), None)
        self.ouvrir(f"dossier:{code}", f"Dossiers/{self.nom_theme(theme) if theme else 'Sans thème'}/{nom_sur(nom)}.md")
        d = self.ref.dossiers.get(code) if self.ref else None
        corps = [f"# {d.libelle if d else nom}", ""]
        if theme:
            corps += [f"Thème {self.lien(liens.get(f'theme:{theme}'), self.nom_theme(theme))}", ""]
        corps += self._suivi(frags)
        reunions = sorted({liens[k] for f in frags if (k := f.get("cle_reunion")) and k in liens}, reverse=True)
        if reunions:
            corps += ["## Comptes rendus", *[f"- {self.lien(r)}" for r in reunions], ""]
        infos = [f for f in frags if f["nature"] == "information"]
        corps += ["## Informations", "", *(self._entrees(infos, liens) or ["Aucune information pour le moment.", ""])]
        tete = {"type": "dossier-trifold", "titre": nom, "dossier": nom, "code": code,
                "theme": self.nom_theme(theme) if theme else None, "origine": d.origine if d else None,
                "updated": f"{datetime.now():%Y-%m-%d}", "fragments": len(frags), "tags": ["trifold"]}
        return self.ecrire(f"dossier:{code}", f"Dossiers/{self.nom_theme(theme) if theme else 'Sans thème'}/{nom_sur(nom)}.md",
                           tete, "\n".join(corps))

    def note_theme(self, theme: str, frags: list[dict], codes: list[str], liens: dict) -> str:
        libres = [f for f in frags if not f["dossier"]]
        self.ouvrir(f"theme:{theme}", f"Thèmes/{nom_sur(self.nom_theme(theme))}.md")
        corps = [f"# {self.nom_theme(theme)}", "", *self._suivi(libres), "## Informations sans dossier", "",
                 *(self._entrees([f for f in libres if f["nature"] == "information"], liens)
                   or ["Aucune information pour le moment.", ""]), "## Dossiers du thème", ""]
        corps += [f"- {self.lien(liens.get(f'dossier:{c}'), self.nom_dossier(c)[0])}" for c in sorted(codes)] or ["Aucun."]
        tete = {"type": "theme-trifold", "titre": self.nom_theme(theme), "theme": self.nom_theme(theme),
                "updated": f"{datetime.now():%Y-%m-%d}", "fragments": len(frags), "tags": ["trifold"]}
        return self.ecrire(f"theme:{theme}", f"Thèmes/{nom_sur(self.nom_theme(theme))}.md", tete, "\n".join(corps))

    # --- Comptes rendus de réunion --------------------------------------------

    def reunions(self, frags: list[dict], liens: dict) -> int:
        """Un compte rendu par document et par jour dont une page porte le drapeau « réunion »."""
        groupes: dict[tuple, list[dict]] = defaultdict(list)
        for f in frags:
            groupes[(f["document_id"], f"{f['quand']:%Y-%m-%d}")].append(f)
        appels, n = 0, 0
        for (doc, jour), fs in sorted(groupes.items()):
            drapeaux = [json.loads(f["reunion"]) for f in fs if f["reunion"]]
            if not drapeaux:
                continue
            objet = next((d.get("objet") for d in drapeaux if d.get("objet")), None) or "Réunion"
            participants = list(dict.fromkeys(p for d in drapeaux for p in d.get("participants") or []))
            texte = "\n\n".join(f["texte"].strip() for f in fs)
            empreinte = hashlib.sha1(texte.encode()).hexdigest()
            r = self.cx.execute("SELECT * FROM reunions WHERE document_id=? AND date=?", (doc, jour)).fetchone()
            corps = r["corps"] if r and r["empreinte"] == empreinte else None
            if corps is None:
                corps = None if appels >= REUNIONS_PAR_PASSAGE else self._rediger(objet, jour, participants, texte)
                appels += 1
                redige = corps is not None
                corps = corps or self._repli(fs)
                self.cx.execute("""INSERT INTO reunions(document_id, date, objet, participants, empreinte, corps, maj)
                                   VALUES (?,?,?,?,?,?,?) ON CONFLICT(document_id, date) DO UPDATE SET
                                   objet=excluded.objet, participants=excluded.participants,
                                   empreinte=excluded.empreinte, corps=excluded.corps, maj=excluded.maj""",
                                (doc, jour, objet, json.dumps(participants, ensure_ascii=False),
                                 empreinte if redige else None, corps, time.time()))
                r = self.cx.execute("SELECT * FROM reunions WHERE document_id=? AND date=?", (doc, jour)).fetchone()
            dossiers = [f["dossier"] for f in fs if f["dossier"] and f["classe"]]
            dossier = max(set(dossiers), key=dossiers.count) if dossiers else None
            theme = next((f["theme"] for f in fs if f["theme"]), None)
            pages = list(dict.fromkeys(i for f in fs if (i := self.image(f))))
            cle = f"reunion:{r['id']}"
            self.ouvrir(cle, f"Comptes rendus/{jour} {nom_sur(objet, 60)}.md")
            suite = ["", "## Pages", *[self.image_md(i) for i in pages], "", "## Notes d'origine",
                     *[f"- {self.lien(liens.get('fragment:%d' % f['id']), f['sujet'] or 'fragment %d' % f['id'])}" for f in fs]]
            tete = {"type": "notes-reunion", "titre": f"{objet}, {jour[8:10]}/{jour[5:7]}/{jour[:4]}", "created": jour,
                    "updated": f"{datetime.now():%Y-%m-%d}", "date": jour, "objet": objet, "participants": participants,
                    "dossier": self.nom_dossier(dossier)[0] if dossier else None,
                    "theme": self.nom_theme(theme) if theme else None, "source": "notes manuscrites (Trifold)",
                    "tags": ["trifold", "reunion"]}
            liens[cle] = self.ecrire(cle, f"Comptes rendus/{jour} {nom_sur(objet, 60)}.md", tete,
                                     f"# {objet}\n\n{corps.strip()}\n" + "\n".join(suite))
            for f in fs:
                f["cle_reunion"] = cle
            n += 1
        return n

    def _rediger(self, objet: str, jour: str, participants: list[str], texte: str) -> str | None:
        """Compte rendu rédigé par Claude s'il est permis, sinon par Apple Intelligence.
        En essai, sans modèle ou en échec, le repli déterministe sert."""
        modele = modele_texte(self.cfg)
        if modele is None:
            return None
        from . import lecture
        consignes = (lecture.INVITES / "compte_rendu.md").read_text()
        try:
            if modele == "claude":
                invite = (consignes + f"\nObjet : {objet}\nDate : {jour}\nParticipants : "
                          + f"{', '.join(participants) or 'non relevés'}\n\nNotes manuscrites transcrites :\n{texte}\n")
                sortie = lecture.appeler_claude(self.cfg, invite, delai=180).strip()
            else:
                entree = {"consignes": consignes, "objet": objet, "date": jour,
                          "participants": participants, "texte": texte}
                sortie = ((appeler(self.cfg, "rediger", entree=entree, timeout=180) or {}).get("texte") or "").strip()
            return sortie if sortie.startswith("## ") else None
        except Exception as e:
            log.info("compte rendu %s : %s", jour, e)
            return None

    @staticmethod
    def _repli(fs: list[dict]) -> str:
        actions = [f"- [ ] {t['action']}" for f in fs for t in f["taches"]]
        return "\n".join(["## Notes", "", *[f["texte"].strip() + "\n" for f in fs],
                          *(["## Actions", *actions] if actions else [])])

    # --- Vues d'ensemble ------------------------------------------------------

    def vues(self, frags: list[dict], liens: dict) -> None:
        aujourd_hui = f"{datetime.now():%Y-%m-%d}"
        par_jour: dict[str, list[dict]] = defaultdict(list)
        for f in frags:
            par_jour[f"{f['quand']:%Y-%m-%d}"].append(f)
        for jour, fs in par_jour.items():
            self.ouvrir(f"jour:{jour}", f"Journal/{jour}.md")
            corps = [f"# Notes manuscrites du {jour[8:10]}/{jour[5:7]}/{jour[:4]}", ""]
            corps += [f"- {f['quand']:%H h %M} · {self.lien(liens.get('fragment:%d' % f['id']), f['sujet'] or f['texte'][:60])}"
                      f" ({NATURES.get(f['nature'], f['nature'])})" for f in fs]
            self.ecrire(f"jour:{jour}", f"Journal/{jour}.md",
                        {"type": "journal-trifold", "created": jour, "tags": ["trifold"]}, "\n".join(corps))

        def groupes(lignes):
            g: dict[str, list[str]] = defaultdict(list)
            for f, ligne in lignes:
                cle = self.nom_dossier(f["dossier"])[0] if f["dossier"] else (self.nom_theme(f["theme"]) if f["theme"] else "Sans dossier")
                g[cle].append(ligne + f" · {self.lien(liens.get('fragment:%d' % f['id']), 'note')}")
            return [x for cle in sorted(g) for x in (f"## {cle}", *g[cle], "")]

        self.ouvrir("vue:taches", "Tâches.md")
        taches = [(f, self._ligne_tache(t)) for f in frags for t in f["taches"] if t["etat"] in ("proposee", "validee")]
        self.ecrire("vue:taches", "Tâches.md", {"type": "vue-trifold", "titre": "Tâches", "tags": ["trifold"]},
                    "\n".join(["# Tâches relevées dans les notes", "", *(groupes(taches) or ["Aucune tâche ouverte."])]))
        self.ouvrir("vue:rdv", "Rendez-vous.md")
        rdvs = sorted(((f, r) for f in frags for r in f["rdv"]), key=lambda x: x[1]["date"] or "")
        avenir = [(f, self._ligne_rdv(r)) for f, r in rdvs if (r["date"] or "") >= aujourd_hui]
        passes = [(f, self._ligne_rdv(r)) for f, r in rdvs if (r["date"] or "") < aujourd_hui][-30:]
        self.ecrire("vue:rdv", "Rendez-vous.md", {"type": "vue-trifold", "titre": "Rendez-vous", "tags": ["trifold"]},
                    "\n".join(["# Rendez-vous relevés dans les notes", "", "## À venir",
                               *([l + f" · {self.lien(liens.get('fragment:%d' % f['id']), 'note')}" for f, l in avenir] or ["Aucun."]),
                               "", "## Passés",
                               *([l + f" · {self.lien(liens.get('fragment:%d' % f['id']), 'note')}" for f, l in reversed(passes)] or ["Aucun."])]))
        self.ouvrir("vue:accueil", "Trifold.md")
        derniers = sorted(frags, key=lambda f: f["ecrite_le"] or 0, reverse=True)[:15]
        a_trier = sum(1 for f in frags if not f["classe"])
        corps = ["# Trifold", "", "Notes manuscrites lues, classées par dossier et par thème.", "",
                 f"- {self.lien('Tâches.md', 'Tâches')} ({len(taches)} ouvertes)",
                 f"- {self.lien('Rendez-vous.md', 'Rendez-vous')} ({len(avenir)} à venir)",
                 f"- {len(frags)} fragments, dont {a_trier} à trier dans l'app", "", "## Thèmes",
                 *[f"- {self.lien(liens[f'theme:{t}'], self.nom_theme(t))}" for t in self.cles_themes if f"theme:{t}" in liens], "",
                 "## Comptes rendus",
                 *([f"- {self.lien(liens[k])}" for k in sorted((k for k in liens if k.startswith("reunion:")),
                                                               key=lambda k: liens[k], reverse=True)[:10]] or ["Aucun."]),
                 "", "## Dernières notes",
                 *[f"- {f['quand']:%d/%m/%Y} · {self.lien(liens.get('fragment:%d' % f['id']), f['sujet'] or f['texte'][:60])}"
                   for f in derniers]]
        self.ecrire("vue:accueil", "Trifold.md", {"type": "vue-trifold", "titre": "Trifold", "tags": ["trifold"]},
                    "\n".join(corps))


def ecrire(cfg, cx, ref=None) -> dict:
    """Met le coffre à jour. Idempotent : un passage sans changement n'écrit aucun fichier."""
    c = Coffre(cfg, cx, ref)
    c.racine.mkdir(parents=True, exist_ok=True)
    frags = c.fragments()
    # Les chemins sont réservés avant toute écriture, pour que les notes se citent entre elles.
    liens: dict[str, str] = {}
    par_dossier: dict[str, list[dict]] = defaultdict(list)
    par_theme: dict[str, list[dict]] = defaultdict(list)
    for f in frags:
        if f["classe"] and f["dossier"]:
            par_dossier[f["dossier"]].append(f)
        if f["classe"] and f["theme"]:
            par_theme[f["theme"]].append(f)
    themes_dossiers: dict[str, list[str]] = defaultdict(list)
    for code, fs in par_dossier.items():
        nom, theme = c.nom_dossier(code)
        theme = theme or next((f["theme"] for f in fs if f["theme"]), None)
        liens[f"dossier:{code}"] = c.chemin(f"dossier:{code}",
                                            f"Dossiers/{c.nom_theme(theme) if theme else 'Sans thème'}/{nom_sur(nom)}.md")
        if theme:
            themes_dossiers[theme].append(code)
    for t in set(par_theme) | set(themes_dossiers):
        liens[f"theme:{t}"] = c.chemin(f"theme:{t}", f"Thèmes/{nom_sur(c.nom_theme(t))}.md")
    for f in frags:
        liens[f"fragment:{f['id']}"] = c.note_fragment(f, liens)
    stats = {"fragments": len(frags), "reunions": c.reunions(frags, liens)}
    for code, fs in par_dossier.items():
        c.note_dossier(code, fs, liens)
    for t in set(par_theme) | set(themes_dossiers):
        c.note_theme(t, par_theme.get(t, []), themes_dossiers.get(t, []), liens)
    c.vues(frags, liens)
    cx.commit()
    stats.update(dossiers=len(par_dossier), themes=len(set(par_theme) | set(themes_dossiers)), ecrits=c.ecrits,
                 racine=str(c.racine))
    return stats
