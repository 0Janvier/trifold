"""Lecture des pages : transcription, découpage en fragments, tâches et rendez-vous.

Quatre moteurs. `mixte` (défaut) : Apple Vision transcrit sur le Mac ; une page douteuse part chez Claude,
une page nette est structurée par Apple Intelligence. `claude` : claude -p en vision fait tout en un appel.
`apple` : Vision puis Apple Intelligence (Foundation Models), tout reste sur le Mac. `vision` : Vision seul,
découpé par heuristique. Avec « IA locales uniquement », mixte et claude deviennent apple : aucun appel à Claude.
Si Apple Intelligence manque, apple se replie sur l'heuristique.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import date
from pathlib import Path

import subprocess
import tempfile

from . import db, edition
from .aide import AideIndisponible, appeler

log = logging.getLogger("trifold.lecture")
INVITES = Path(__file__).parent / "invites"


def _extraire_json(texte: str) -> dict:
    texte = texte.strip()
    m = re.search(r"\{.*\}", texte, re.S)
    if not m:
        raise ValueError("aucun JSON dans la réponse")
    return json.loads(m.group(0))


class ClaudeInterdit(RuntimeError):
    pass


def appeler_claude(cfg, invite: str, outils: str | None = None, delai: int = 300) -> str:
    """claude -p sans session persistante. Refusé net quand l'IA locale est imposée."""
    if cfg.ia_locale:
        raise ClaudeInterdit("IA locales uniquement : Claude n'est pas appelé")
    if not Path(cfg.claude).exists():
        raise ClaudeInterdit(f"Claude Code introuvable : {cfg.claude}")
    cmd = [cfg.claude, "-p", "--permission-mode", "auto", "--model", cfg.modele, "--output-format", "text"]
    if outils:
        cmd += ["--allowedTools", outils]
    else:
        cmd += ["--tools", ""]
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(cmd, input=invite, capture_output=True, text=True, timeout=delai, cwd=tmp)
    if r.returncode != 0:
        raise RuntimeError(f"claude -p code {r.returncode} : {(r.stderr or r.stdout)[-300:]}")
    return r.stdout


def lexique(cx, ref=None, n: int = 250) -> list[str]:
    """Noms propres utiles à la lecture, tirés des dossiers et des alias appris."""
    noms: list[str] = []
    if ref is not None:
        noms += ref.noms_propres()
    noms += [r["terme"] for r in cx.execute("SELECT terme FROM alias ORDER BY vu DESC LIMIT 80")]
    for r in cx.execute("SELECT personnes FROM fragments f JOIN etiquettes e ON e.fragment_id=f.id "
                        "WHERE e.origine=? ORDER BY f.maj DESC LIMIT 200", (db.ORIGINE,)):
        try:
            noms += json.loads(r["personnes"] or "[]")
        except ValueError:
            pass
    vus, sortie = set(), []
    for x in noms:
        k = x.strip().lower()
        if len(k) >= 3 and k not in vus:
            vus.add(k)
            sortie.append(x.strip())
    return sortie[:n]


_TACHE = re.compile(r"^\s*(?:☐|\[ \]|-\s*\[ \]|→|->|TODO|à faire|a faire)\s*(.+)$", re.I | re.M)
_DATE = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})\b")
_DATE_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HEURE = re.compile(r"^\d{1,2}:\d{2}$")
NATURES = ("tache", "rdv", "information")


def ocr(cfg, image: Path) -> dict:
    """Texte de la page par Apple Vision : {texte, confiance}."""
    return appeler(cfg, "ocr", str(image), timeout=120)


def decouper(texte: str, confiance: float = 0.0, minimum: float | None = None) -> dict:
    """Heuristique sans modèle : un fragment, tâches repérées par case ou flèche, première date lue."""
    taches = [{"action": m.group(1).strip(), "echeance": None, "case": m.group(0).strip().startswith(("☐", "["))}
              for m in _TACHE.finditer(texte)]
    dt = _DATE.search(texte)
    quand = None
    minimum = confiance if minimum is None else minimum
    if dt:
        j, mo, a = dt.groups()
        a = int(a) + 2000 if len(a) == 2 else int(a)
        quand = f"{a:04d}-{int(mo):02d}-{int(j):02d}"
    return {"fragments": [{"texte": texte, "imprime": "", "date_ecrite": quand, "marque_dossier": None,
                           "sujet": "", "personnes": [], "taches": taches, "confiance": confiance,
                           "minimum": minimum}]}


def lire_vision(cfg, image: Path) -> dict:
    d = ocr(cfg, image)
    return decouper(d["texte"], d.get("confiance", 0), d.get("minimum", d.get("confiance", 0)))


def structurer(cfg, texte: str, lex: list[str], aujourdhui: str | None = None) -> dict:
    """Apple Intelligence découpe le texte en fragments typés (sortie guidée @Generable)."""
    entree = {"texte": texte, "aujourdhui": aujourdhui or date.today().isoformat(),
              "consignes": (INVITES / "lecture.md").read_text()
              + (f"\nQui écrit ces notes : {cfg.profil}\n" if cfg.profil else ""), "lexique": lex[:60]}
    return appeler(cfg, "structurer", entree=entree, timeout=180) or {}


def lire_apple(cfg, image: Path, lex: list[str], texte_tape: str = "", ocr_fait: dict | None = None) -> dict:
    d = ocr_fait or ocr(cfg, image)
    texte = (d.get("texte") or "").strip()
    if texte_tape:
        texte = f"{texte}\n{texte_tape}".strip()
    if not texte:
        return {"fragments": []}
    try:
        r = structurer(cfg, texte, lex)
    except AideIndisponible as e:
        log.info("Apple Intelligence indisponible, découpage heuristique : %s", e)
        return decouper(texte, d.get("confiance", 0), d.get("minimum"))
    for f in r.get("fragments") or []:
        f.setdefault("confiance", d.get("confiance", 0))
        f.setdefault("imprime", "")
    return r if r.get("fragments") else decouper(texte, d.get("confiance", 0), d.get("minimum"))


def lire_claude(cfg, image: Path, lex: list[str], texte_tape: str = "") -> dict:
    invite = (INVITES / "lecture_claude.md").read_text()
    if cfg.profil:
        invite += f"\nQui écrit ces notes : {cfg.profil}\n"
    if lex:
        invite += "\nNoms propres fréquents (à préférer quand l'écriture est ambiguë) : " + ", ".join(lex) + "\n"
    if texte_tape:
        invite += f"\nTexte tapé au clavier sur la page (déjà exact) :\n{texte_tape}\n"
    invite += f"\nImage : {image}\n"
    return _extraire_json(appeler_claude(cfg, invite, outils="Read"))


def lire_mixte(cfg, image: Path, lex: list[str], texte_tape: str = "", source: str = "") -> dict:
    """Vision d'Apple d'abord, pour les scans et les photos. Une page nette est structurée sur le Mac
    (Apple Intelligence). Une page douteuse part chez Claude : une ligne faible signale de l'écriture à la main.
    """
    try:
        d = ocr(cfg, image)
        texte = (d.get("texte") or "").strip()
        if (float(d.get("confiance") or 0) >= cfg.seuil_vision and float(d.get("minimum", 0) or 0) >= 0.8
                and len(texte) >= 20):
            local = lire_apple(cfg, image, lex, texte_tape, ocr_fait=d)
            local["moteur"] = "vision"
            return local
    except Exception as e:  # aide native absente ou en échec : la lecture continue par Claude
        log.info("lecture locale écartée : %s", e)
    if not cfg.claude_permis:
        local = lire_apple(cfg, image, lex, texte_tape)
        local["moteur"] = "apple"
        return local
    resultat = lire_claude(cfg, image, lex, texte_tape)
    resultat["moteur"] = "claude"
    return resultat


def lire_page(cfg, cx, page, lex, stats: dict | None = None) -> int:
    """Lit une page et enregistre ses fragments. Rend le nombre de fragments."""
    image = Path(page["image"]) if page["image"] else None
    if image is None and page["texte_tape"]:
        resultat = {"fragments": [{"texte": page["texte_tape"], "imprime": "", "date_ecrite": None,
                                   "marque_dossier": None, "sujet": "", "personnes": [], "taches": [],
                                   "confiance": 1.0}]}
    elif cfg.moteur == "vision":
        resultat = lire_vision(cfg, image)
    elif cfg.moteur == "mixte":
        source = page["document_id"].split(":", 1)[0]
        resultat = lire_mixte(cfg, image, lex, page["texte_tape"] or "", source)
    elif cfg.moteur == "claude":
        resultat = lire_claude(cfg, image, lex, page["texte_tape"] or "")
        resultat["moteur"] = "claude"
    else:
        resultat = lire_apple(cfg, image, lex, page["texte_tape"] or "")
        resultat["moteur"] = "apple"
    if stats is not None and resultat.get("moteur"):
        stats[resultat["moteur"]] = stats.get(resultat["moteur"], 0) + 1
    frags = [f for f in resultat.get("fragments", []) if (f.get("texte") or "").strip(" [?]\n")]
    releves = edition.relever(cx, page["id"])
    cx.execute("DELETE FROM fragments WHERE page_id=?", (page["id"],))
    maintenant = time.time()
    for i, f in enumerate(frags):
        marque = (f.get("marque_dossier") or "").strip()[:60] or None
        taches = [t for t in f.get("taches") or [] if (t.get("action") or "").strip()]
        rdvs = [r for r in f.get("rdv") or [] if (r.get("objet") or "").strip() and _DATE_ISO.match(r.get("date") or "")]
        nature = f.get("nature") if f.get("nature") in NATURES else None
        nature = nature or ("rdv" if rdvs else "information")
        cur = cx.execute("""INSERT INTO fragments(page_id, ordre, texte, imprime, date_ecrite, marque_dossier, sujet,
                            personnes, confiance_lecture, nature, etat, maj) VALUES (?,?,?,?,?,?,?,?,?,?, 'a_classer', ?)""",
                         (page["id"], i, f.get("texte", "").strip(), (f.get("imprime") or "").strip(),
                          f.get("date_ecrite"), marque, (f.get("sujet") or "").strip(),
                          json.dumps(f.get("personnes") or [], ensure_ascii=False),
                          float(f.get("confiance") or 0), nature, maintenant))
        fid = cur.lastrowid
        for r in rdvs:
            heure = r.get("heure") if _HEURE.match(r.get("heure") or "") else None
            cx.execute("INSERT INTO rdv(fragment_id, objet, date, heure, duree_min, lieu, etat, maj) "
                       "VALUES (?,?,?,?,?,?, 'propose', ?)",
                       (fid, r["objet"].strip(), r["date"], heure, int(r.get("duree_min") or cfg.duree_rdv),
                        (r.get("lieu") or "").strip() or None, maintenant))
        for t in f.get("taches") or []:
            if (t.get("action") or "").strip():
                cx.execute("INSERT INTO taches(fragment_id, action, echeance, case_dessinee, etat, maj) "
                           "VALUES (?,?,?,?, 'proposee', ?)",
                           (fid, t["action"].strip(), t.get("echeance"), int(bool(t.get("case"))), maintenant))
    report = edition.reporter(cx, page["id"], releves)
    if stats is not None and (report["reportes"] or report["non_reportes"]):
        for k, v in report.items():
            stats[f"textes_{k}"] = stats.get(f"textes_{k}", 0) + v
    reunion = resultat.get("reunion") if isinstance(resultat.get("reunion"), dict) else None
    cx.execute("UPDATE pages SET etat=?, erreur=NULL, reunion=?, maj=? WHERE id=?",
               ("lue" if frags else "vide", json.dumps(reunion, ensure_ascii=False) if reunion and frags else None,
                maintenant, page["id"]))
    cx.commit()
    return len(frags)


def lire(cfg, cx, ref=None, limite: int = 40) -> dict:
    lex = lexique(cx, ref)
    stats = {"pages": 0, "fragments": 0, "erreurs": 0}
    pages = cx.execute("SELECT * FROM pages WHERE etat='a_lire' ORDER BY ecrite_le DESC LIMIT ?", (limite,)).fetchall()
    for p in pages:
        try:
            stats["fragments"] += lire_page(cfg, cx, p, lex, stats)
            stats["pages"] += 1
        except Exception as e:
            stats["erreurs"] += 1
            cx.execute("UPDATE pages SET etat='erreur', erreur=?, maj=? WHERE id=?", (str(e)[:500], time.time(), p["id"]))
            cx.commit()
            log.warning("lecture %s : %s", p["id"], e)
    db.journal(cx, "lecture", json.dumps(stats))
    cx.commit()
    return stats
