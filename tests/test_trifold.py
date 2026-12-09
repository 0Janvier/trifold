"""Tests sur base jetable : images synthétiques, réglages en JSON, aucun appel aux apps d'Apple."""

import json
import plistlib
import time
import tomllib
import unicodedata
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from trifold import aide, apprentissage, classement, cli, connaissances, db, edition, lecture, projections, reglages
from trifold.config import Config
from trifold.pages import distance, empreinte, enregistrer_page
from trifold.referentiel import Evenement, Referentiel
from trifold.sources import papier

REGLAGES = {
    "themes": [
        {"cle": "travail", "nom": "Travail", "mots": ["réunion", "client"], "liste": "Travail", "calendrier": "Bureau"},
        {"cle": "projets", "nom": "Projets", "mots": ["projet", "idée"]},
        {"cle": "perso", "nom": "Personnel", "mots": ["famille", "maison"], "liste": "Perso"},
    ],
    "dossiers": [
        {"code": "P-104", "nom": "Rénovation cuisine", "theme": "perso", "mots": ["devis", "carrelage"]},
        {"code": "dupont", "nom": "Contrat Dupont", "theme": "travail", "mots": ["dupont"]},
    ],
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "finder" / "Jardin partagé").mkdir(parents=True)
    (tmp_path / "finder" / "_brouillons").mkdir()
    r = dict(REGLAGES, racines=[{"chemin": str(tmp_path / "finder"), "theme": "projets"}],
             sources=[{"chemin": str(tmp_path / "depot"), "nature": "mixte"}])
    (data / "reglages.json").write_text(json.dumps(r, ensure_ascii=False))
    monkeypatch.setenv("TRIFOLD_DATA", str(data))
    monkeypatch.setenv("TRIFOLD_PROJECTIONS", "0")
    monkeypatch.setenv("TRIFOLD_LAUNCHAGENTS", str(tmp_path / "agents"))
    monkeypatch.delenv("TRIFOLD_MOTEUR", raising=False)
    monkeypatch.delenv("TRIFOLD_IA_LOCALE", raising=False)
    monkeypatch.setenv("TRIFOLD_CLAUDE", str(tmp_path / "sans-claude"))  # aucun appel réel à Claude en test
    cfg = Config().preparer()
    cx = db.ouvrir(cfg.base)
    return cfg, cx, Referentiel(cfg)


def test_premier_lancement_sans_theme(tmp_path, monkeypatch, capsys):
    data = tmp_path / "vierge"
    monkeypatch.setenv("TRIFOLD_DATA", str(data))
    monkeypatch.setenv("TRIFOLD_PROJECTIONS", "0")
    monkeypatch.setenv("TRIFOLD_CLAUDE", str(tmp_path / "sans-claude"))
    cfg = Config().preparer()
    assert cfg.themes == [] and cfg.dossiers == [] and cfg.theme_defaut == ""
    cx = db.ouvrir(cfg.base)
    ref = Referentiel(cfg)
    fid = ajouter_fragment(cx, cfg, "Acheter du pain et rappeler Sam")
    classement.classer(cfg, cx, ref, arbitrage=False)
    assert cx.execute("SELECT COUNT(*) FROM propositions WHERE fragment_id=? AND axe='theme'", (fid,)).fetchone()[0] == 0
    assert json_cli(capsys, "reglages")["themes"] == []
    assert [t["nom"] for t in json_cli(capsys, "themes", "ajoute", "Maison")["themes"]] == ["Maison"]


def recharger():
    cfg = Config().preparer()
    return cfg, Referentiel(cfg)


def json_cli(capsys, *args):
    capsys.readouterr()
    assert cli.main(list(args)) == 0
    return json.loads(capsys.readouterr().out)


def doc(cx, doc_id="photo:a"):
    cx.execute("INSERT OR IGNORE INTO documents(id, source, nom, maj) VALUES (?, 'photo', 'essai', 0)", (doc_id,))


def page_ecrite(texte="Note", taille=(800, 1000)):
    img = Image.new("RGB", taille, "white")
    d = ImageDraw.Draw(img)
    for i in range(12):
        d.line((60, 100 + 60 * i, 700 - 20 * i, 110 + 60 * i), fill="black", width=4)
    d.text((80, 40), texte, fill="black")
    return img


def ajouter_fragment(cx, cfg, texte, page_id="photo:x:1", ecrite_le=None, heure_fiable=1, marque=None):
    d = page_id.rsplit(":", 1)[0]
    cx.execute("INSERT OR IGNORE INTO documents(id, source, nom, maj) VALUES (?, 'photo', 'essai', 0)", (d,))
    cx.execute("INSERT OR IGNORE INTO pages(id, document_id, numero, ecrite_le, heure_fiable, etat, maj) "
               "VALUES (?,?,1,?,?, 'lue', 0)", (page_id, d, ecrite_le or time.time(), heure_fiable))
    cur = cx.execute("INSERT INTO fragments(page_id, ordre, texte, marque_dossier, personnes, etat, maj) "
                     "VALUES (?, 0, ?, ?, '[]', 'a_classer', 0)", (page_id, texte, marque))
    cx.commit()
    return cur.lastrowid


def tache(cx, cfg, ref, texte="voir P-104", action="Demander le devis", echeance="2026-12-10", marque="P-104"):
    fid = ajouter_fragment(cx, cfg, texte, marque=marque, heure_fiable=0)
    cur = cx.execute("INSERT INTO taches(fragment_id, action, echeance, etat, maj) VALUES (?,?,?, 'proposee', 0)",
                     (fid, action, echeance))
    cx.commit()
    classement.classer(cfg, cx, ref, arbitrage=False)
    return fid, cur.lastrowid


# --- Référentiel ------------------------------------------------------------------

def test_dossiers_manuels_et_du_finder(env):
    cfg, cx, ref = env
    m, f = ref.dossiers["P-104"], ref.dossiers["f:Jardin partagé"]
    assert (m.theme, m.origine, m.libelle) == ("perso", "manuel", "Personnel · Rénovation cuisine")
    assert (f.theme, f.origine, f.libelle) == ("projets", "finder", "Projets · Jardin partagé")
    assert "f:_brouillons" not in ref.dossiers
    assert ref.dossier_dans("appeler pour le devis du carrelage P-104") == "P-104"
    assert "Contrat Dupont" in ref.noms_propres()


def test_referentiel_garde_son_format(env, capsys):
    r = json_cli(capsys, "referentiel")
    assert {"code": "P-104", "libelle": "Personnel · Rénovation cuisine", "theme": "perso", "origine": "manuel"} in r["dossiers"]
    assert r["themes"][0] == {"cle": "travail", "libelle": "Travail"}


# --- Pages et papier -----------------------------------------------------------------

def test_empreinte_doublon(env):
    a = page_ecrite("A")
    assert distance(empreinte(a), empreinte(a.resize((400, 500)))) <= 6


def test_ajout_photo_copie_l_original_sans_le_toucher(env, tmp_path):
    cfg, cx, _ = env
    f = tmp_path / "photo.jpg"
    page_ecrite().save(f)
    avant = f.read_bytes()
    st = papier.ajouter(cfg, cx, f)
    assert st["pages"] == 1 and f.read_bytes() == avant
    assert len(list(cfg.originaux.iterdir())) == 1
    assert papier.ajouter(cfg, cx, f)["deja"]
    assert cx.execute("SELECT source FROM documents").fetchone()[0] == "photo"


def test_page_blanche_ignoree(env, tmp_path):
    cfg, cx, _ = env
    f = tmp_path / "blanc.png"
    Image.new("RGB", (800, 1000), "white").save(f)
    assert papier.ajouter(cfg, cx, f)["vides"] == 1


def test_doublon_entre_photo_et_scan(env, tmp_path):
    cfg, cx, _ = env
    img = page_ecrite("même page")
    img.save(tmp_path / "a.png")
    img.resize((700, 875)).save(tmp_path / "b.jpg", quality=92)
    papier.ajouter(cfg, cx, tmp_path / "a.png")
    st = papier.ajouter(cfg, cx, tmp_path / "b.jpg")
    assert st["doublons"] + cx.execute("SELECT COUNT(*) FROM pages WHERE etat='doublon'").fetchone()[0] >= 1


def test_page_inchangee_non_relue(env):
    cfg, cx, _ = env
    img = page_ecrite()
    doc(cx)
    assert enregistrer_page(cfg, cx, "photo:a", 1, img)
    cx.execute("UPDATE pages SET etat='lue'")
    assert not enregistrer_page(cfg, cx, "photo:a", 1, img)


# --- Lecture -------------------------------------------------------------------------

def test_lecture_enregistre_fragments_taches_et_rdv(env, monkeypatch):
    cfg, cx, ref = env
    doc(cx)
    enregistrer_page(cfg, cx, "photo:a", 1, page_ecrite())
    rep = {"reunion": {"objet": "Point chantier", "participants": ["Durand"]},
           "fragments": [{"texte": "Devis carrelage P-104, relancer l'artisan", "marque_dossier": "P‐104",
                          "nature": "tache", "taches": [{"action": "Relancer l'artisan", "echeance": "2026-12-10"}]},
                         {"texte": "RDV mardi 10h avec Durand", "nature": "rdv",
                          "rdv": [{"objet": "Durand", "date": "2026-12-08", "heure": "10:00"},
                                  {"objet": "sans date", "date": "bientôt"}]},
                         {"texte": "Le carrelage arrive en janvier", "nature": "inconnue"},
                         {"texte": "[?]"}]}
    vu = {}

    def lire(cfg, image, lex, texte_tape=""):
        vu["lex"] = lex
        return rep
    monkeypatch.setattr(lecture, "lire_apple", lire)
    assert lecture.lire(cfg, cx, ref) == {"pages": 1, "fragments": 3, "erreurs": 0, "apple": 1}
    assert [r[0] for r in cx.execute("SELECT nature FROM fragments ORDER BY ordre")] == ["tache", "rdv", "information"]
    assert cx.execute("SELECT echeance FROM taches").fetchone()[0] == "2026-12-10"
    r = cx.execute("SELECT objet, date, heure, duree_min, etat FROM rdv").fetchall()
    assert len(r) == 1 and tuple(r[0]) == ("Durand", "2026-12-08", "10:00", 60, "propose")
    assert json.loads(cx.execute("SELECT reunion FROM pages").fetchone()[0])["objet"] == "Point chantier"
    assert "Rénovation cuisine" in vu["lex"]


def test_lecture_sans_apple_intelligence_decoupe(env, monkeypatch, tmp_path):
    cfg, cx, _ = env

    def appeler(cfg, commande, *a, **k):
        if commande == "ocr":
            return {"texte": "☐ Appeler le notaire\nRéunion lundi", "confiance": 0.8}
        raise aide.AideIndisponible("modèle indisponible")
    monkeypatch.setattr(lecture, "appeler", appeler)
    r = lecture.lire_apple(cfg, tmp_path / "x.png", [])
    assert any(t["action"] == "Appeler le notaire" for f in r["fragments"] for t in f.get("taches") or [])


def test_extraire_json_tolere_le_texte_autour():
    assert lecture._extraire_json('Voici :\n```json\n{"a": 1}\n```') == {"a": 1}


# --- Classement et apprentissage -------------------------------------------------------

def test_marque_suffit_a_classer(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "voir P-104 pour la suite", marque="P-104", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    e = cx.execute("SELECT valeur, origine FROM etiquettes WHERE fragment_id=? AND axe='dossier'", (fid,)).fetchone()
    assert e["valeur"] == "P-104" and e["origine"] == "auto"
    assert cx.execute("SELECT valeur FROM etiquettes WHERE fragment_id=? AND axe='theme'", (fid,)).fetchone()[0] == "perso"


def test_moment_du_calendrier(env):
    cfg, cx, ref = env
    t = time.time() - 1800
    ref.agenda = lambda debut, fin: [Evenement("Rendez-vous", t - 600, t + 3600, dossier="dupont")]
    fid = ajouter_fragment(cx, cfg, "points à revoir avant signature", ecrite_le=t)
    classement.classer(cfg, cx, ref, arbitrage=False)
    p = cx.execute("SELECT valeur, explication FROM propositions WHERE fragment_id=? AND axe='dossier' AND rang=0",
                   (fid,)).fetchone()
    assert p["valeur"] == "dupont" and "moment" in json.loads(p["explication"])


def test_rien_ne_ressort_donne_aucun(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "acheter du pain", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    assert cx.execute("SELECT valeur FROM propositions WHERE fragment_id=? AND axe='dossier' AND rang=0",
                      (fid,)).fetchone()[0] == "aucun"


def test_etiquette_utilisateur_jamais_remplacee_et_alias_appris(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "Zorglub plan de travail", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    apprentissage.etiqueter(cfg, cx, ref, fid, "dossier", "P-104")
    classement.classer(cfg, cx, ref, tout=True, arbitrage=False)
    assert cx.execute("SELECT valeur, origine FROM etiquettes WHERE fragment_id=? AND axe='dossier'",
                      (fid,)).fetchone()[:] == ("P-104", "utilisateur")
    assert cx.execute("SELECT COUNT(*) FROM alias WHERE terme='zorglub' AND valeur='P-104'").fetchone()[0] == 1
    f2 = ajouter_fragment(cx, cfg, "appeler Zorglub", page_id="photo:y:1", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    p = cx.execute("SELECT valeur, explication FROM propositions WHERE fragment_id=? AND axe='dossier' AND rang=0",
                   (f2,)).fetchone()
    assert p["valeur"] == "P-104" and "alias" in json.loads(p["explication"])


def test_dossier_du_finder_emporte_son_theme(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "arrosage des bacs", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    apprentissage.etiqueter(cfg, cx, ref, fid, "dossier", "f:Jardin partagé")
    classement.classer(cfg, cx, ref, tout=True, arbitrage=False)
    p = cx.execute("SELECT valeur FROM propositions WHERE fragment_id=? AND axe='theme' AND rang=0", (fid,)).fetchone()
    assert p[0] == "projets"


def test_poids_et_precision(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "voir P-104", marque="P-104", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    apprentissage.etiqueter(cfg, cx, ref, fid, "dossier", "dupont")
    assert apprentissage.recalculer_poids(cx)["marque"] < 3.0
    assert apprentissage.precision(cx)["dossier"]["precision"] == 0.0


def test_etiquette_refuse_un_theme_inconnu(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "note", heure_fiable=0)
    assert cli.main(["etiquette", str(fid), "theme", "inconnu"]) == 2
    assert cli.main(["etiquette", str(fid), "theme", "projets"]) == 0


# --- Rappels et Calendrier --------------------------------------------------------------

def test_fiche_de_rappel_reglee_puis_creee_une_seule_fois(env):
    cfg, cx, ref = env
    fid, tid = tache(cx, cfg, ref)
    f = projections.fiche_rappel(cfg, cx, tid)
    assert f["titre"] == "[P-104] Demander le devis" and f["liste"] == "Perso" and f["echeance"] == "2026-12-10"
    assert "Rappels" in f["listes"]
    assert cli.main(["rappel", str(tid), "--titre", "Devis cuisine", "--liste", "Travail", "--priorite", "1", "--cree"]) == 0
    t = cx.execute("SELECT * FROM taches WHERE id=?", (tid,)).fetchone()
    assert (t["rappel_id"], t["titre"], t["liste"], t["priorite"], t["etat"]) == ("essai", "Devis cuisine", "Travail", 1, "validee")
    assert cli.main(["rappel", str(tid), "--cree"]) == 3
    assert cli.main(["rappel", "999"]) == 2
    _, t2 = tache(cx, cfg, ref, "autre P-104", "Autre")
    with pytest.raises(ValueError):
        projections.creer_rappel(cfg, cx, t2, echeance="10/12/2026")


def test_liste_de_repli_sans_dossier(env):
    cfg, cx, ref = env
    fid, tid = tache(cx, cfg, ref, "acheter du pain", "Acheter du pain", None, None)
    apprentissage.etiqueter(cfg, cx, ref, fid, "theme", "projets")
    f = projections.fiche_rappel(cfg, cx, tid)
    assert f["liste"] == "Rappels" and f["titre"] == "Acheter du pain" and f["echeance"] == ""


def test_retour_des_coches(env):
    cfg, cx, ref = env
    ids = [tache(cx, cfg, ref, f"voir P-104 n{i}", f"Action {i}")[1] for i in range(3)]
    cx.execute("UPDATE taches SET etat='validee', rappel_id='x-' || id")
    assert projections.appliquer_etats(cx, [(ids[0], "1"), (ids[1], "0"), (ids[2], "absent")]) == 2
    assert [r[0] for r in cx.execute("SELECT etat FROM taches ORDER BY id")] == ["faite", "validee", "faite"]
    assert cx.execute("SELECT COUNT(*) FROM journal WHERE quoi='rappel_absent'").fetchone()[0] == 1
    assert projections.retour_rappels(cfg, cx) == 0


def test_fiche_de_rdv_reglee_puis_creee_une_seule_fois(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "Dupont signature", marque="dupont", heure_fiable=0)
    rid = cx.execute("INSERT INTO rdv(fragment_id, objet, date, heure, maj) VALUES (?, 'Signature', '2027-01-14', '14:00', 0)",
                     (fid,)).lastrowid
    cx.commit()
    classement.classer(cfg, cx, ref, arbitrage=False)
    f = projections.fiche_rdv(cfg, cx, rid)
    assert f["titre"] == "[dupont] Signature" and f["duree"] == 60 and f["calendrier"] == "Bureau"
    assert cli.main(["rdv", str(rid), "--heure", "15:30", "--duree", "90", "--lieu", "Atelier", "--cree"]) == 0
    r = cx.execute("SELECT * FROM rdv").fetchone()
    assert (r["evenement_id"], r["heure"], r["duree_min"], r["lieu"], r["etat"]) == ("essai", "15:30", 90, "Atelier", "valide")
    assert cli.main(["rdv", str(rid), "--cree"]) == 3


def test_projections_sans_effet_exterieur(env, tmp_path):
    cfg, cx, ref = env
    dehors = cfg.connaissances_dossier  # dossier de sortie réel, qui existe si Trifold sert sur cette machine

    def etat():
        return {f: f.stat().st_mtime_ns for f in dehors.rglob("*")} if dehors.exists() else None

    avant = etat()
    tache(cx, cfg, ref)
    st = projections.projeter(cfg, cx, ref)
    assert cx.execute("SELECT rappel_id FROM taches").fetchone()[0] is None
    assert st["coffre"]["racine"] == str(cfg.data / "coffre")
    assert etat() == avant


# --- Notes Markdown -----------------------------------------------------------------------

def coffre(cfg, cx, ref):
    return connaissances.ecrire(cfg, cx, ref), cfg.data / "coffre"


def test_coffre_note_de_fragment_dossier_et_theme(env):
    cfg, cx, ref = env
    fid, _ = tache(cx, cfg, ref, "P-104 : le carreleur conseille un joint gris")
    libre = ajouter_fragment(cx, cfg, "Idée de randonnée à Gavarnie", page_id="photo:z:1", heure_fiable=0)
    classement.classer(cfg, cx, ref, arbitrage=False)
    apprentissage.etiqueter(cfg, cx, ref, libre, "dossier", "aucun")
    apprentissage.etiqueter(cfg, cx, ref, libre, "theme", "projets")
    st, racine = coffre(cfg, cx, ref)
    notes = list((racine / "Fragments").rglob("*.md"))
    assert len(notes) == 2 and st["fragments"] == 2
    note = next(n for n in notes if f"(#{fid})" in n.name).read_text()
    assert 'type: "note-manuscrite"' in note and "fragment_id: %d" % fid in note and "- [ ] Demander le devis" in note
    dossier = (racine / "Dossiers" / "Personnel" / "Rénovation cuisine.md").read_text()
    assert "joint gris" in dossier and "## Tâches ouvertes" in dossier
    theme = (racine / "Thèmes" / "Projets.md").read_text()
    assert "Gavarnie" in theme and "joint gris" not in theme
    assert "Rénovation cuisine" in (racine / "Thèmes" / "Personnel.md").read_text()
    for f in ("Trifold.md", "Tâches.md", "Rendez-vous.md"):
        assert (racine / f).exists()
    assert any((racine / "Journal").glob("*.md"))


def test_coffre_idempotent_et_notes_de_l_utilisateur_preservees(env):
    cfg, cx, ref = env
    fid, _ = tache(cx, cfg, ref)
    st, racine = coffre(cfg, cx, ref)
    assert st["ecrits"] > 0
    assert coffre(cfg, cx, ref)[0]["ecrits"] == 0
    note = next((racine / "Fragments").rglob("*.md"))
    note.write_text(note.read_text() + "\nUne remarque personnelle.\n")
    cx.execute("UPDATE fragments SET texte='voir P-104, texte corrigé' WHERE id=?", (fid,))
    cx.commit()
    assert coffre(cfg, cx, ref)[0]["ecrits"] > 0
    texte = note.read_text()
    assert "texte corrigé" in texte and "Une remarque personnelle." in texte and texte.count("## Mes notes") == 1


def test_coffre_chemin_fige_apres_reclassement(env):
    cfg, cx, ref = env
    fid, _ = tache(cx, cfg, ref)
    _, racine = coffre(cfg, cx, ref)
    avant = sorted(p.name for p in (racine / "Fragments").rglob("*.md"))
    cx.execute("UPDATE fragments SET sujet='Un tout autre sujet' WHERE id=?", (fid,))
    apprentissage.etiqueter(cfg, cx, ref, fid, "dossier", "dupont")
    coffre(cfg, cx, ref)
    assert sorted(p.name for p in (racine / "Fragments").rglob("*.md")) == avant
    assert "Contrat Dupont" in next((racine / "Fragments").rglob("*.md")).read_text()


def test_coffre_noms_nfc_sans_caractere_interdit():
    nom = connaissances.nom_sur(unicodedata.normalize("NFD", "Réunion : jardin / état [1] ?"))
    assert nom == unicodedata.normalize("NFC", "Réunion jardin état 1")


def test_compte_rendu_de_reunion(env):
    cfg, cx, ref = env
    tache(cx, cfg, ref, "P-104 visite de chantier, le carreleur valide le plan", "Envoyer les cotes")
    cx.execute("UPDATE pages SET reunion=?", (json.dumps({"objet": "Visite de chantier", "participants": ["M. Durand"]}),))
    cx.commit()
    st, racine = coffre(cfg, cx, ref)
    assert st["reunions"] == 1
    cr = next((racine / "Comptes rendus").glob("*.md"))
    texte = cr.read_text()
    assert "Visite de chantier" in cr.name and 'type: "notes-reunion"' in texte
    assert "M. Durand" in texte and "- [ ] Envoyer les cotes" in texte
    assert "## Comptes rendus" in (racine / "Dossiers" / "Personnel" / "Rénovation cuisine.md").read_text()
    assert coffre(cfg, cx, ref)[0]["ecrits"] == 0


# --- Réglages ------------------------------------------------------------------------------

CLES_REGLAGES = {"themes", "dossiers", "racines", "sources", "connaissances", "lecture", "rappels", "calendrier",
                 "apparence", "fond", "donnees"}


def test_reglages_json_complet(env, capsys):
    r = json_cli(capsys, "reglages")
    assert set(r) == CLES_REGLAGES
    assert "apple_intelligence" in r["lecture"] and r["lecture"]["moteur"] == "mixte"
    assert r["lecture"]["ia_locale"] is False and r["lecture"]["claude"] is False  # Claude absent en test
    perso = next(t for t in r["themes"] if t["cle"] == "perso")
    assert perso["nom"] == "Personnel" and perso["dossiers"] == 1 and perso["liste"] == "Perso"
    assert {d["code"]: d["origine"] for d in r["dossiers"]} == {"P-104": "manuel", "dupont": "manuel",
                                                               "f:Jardin partagé": "finder"}
    assert r["racines"][0]["dossiers"] == 1 and r["sources"][0]["existe"] is False


def test_themes_ajoute_modifie_retire(env, capsys):
    cfg, cx, ref = env
    r = json_cli(capsys, "themes", "ajoute", "Associatif", "--mots", "club, bénévoles", "--liste", "Asso")
    t = next(t for t in r["themes"] if t["cle"] == "associatif")
    assert t["mots"] == ["club", "bénévoles"] and t["liste"] == "Asso"
    r = json_cli(capsys, "themes", "ajoute", "Associatif")
    assert "associatif-2" in {t["cle"] for t in r["themes"]}
    r = json_cli(capsys, "themes", "modifie", "associatif", "--nom", "Vie associative", "--liste", "")
    t = next(t for t in r["themes"] if t["cle"] == "associatif")
    assert t["nom"] == "Vie associative" and t["liste"] == ""
    assert cli.main(["themes", "modifie", "absent", "--nom", "x"]) == 2


def test_retrait_d_un_theme_remet_a_trier(env, capsys):
    cfg, cx, ref = env
    fid, _ = tache(cx, cfg, ref)
    assert cx.execute("SELECT valeur FROM etiquettes WHERE fragment_id=? AND axe='theme'", (fid,)).fetchone()[0] == "perso"
    r = json_cli(capsys, "themes", "retire", "perso")
    assert "perso" not in {t["cle"] for t in r["themes"]}
    assert next(d for d in r["dossiers"] if d["code"] == "P-104")["theme"] == "travail"
    assert cx.execute("SELECT COUNT(*) FROM etiquettes WHERE axe='theme' AND valeur='perso'").fetchone()[0] == 0
    assert cx.execute("SELECT etat FROM fragments WHERE id=?", (fid,)).fetchone()[0] == "a_trier"
    assert cli.main(["themes", "retire", "travail"]) == 0
    assert Config().preparer().dossiers[0]["theme"] == "projets"
    assert cli.main(["themes", "retire", "projets"]) == 2


def test_dossiers_ajoute_modifie_retire(env, capsys):
    cfg, cx, ref = env
    r = json_cli(capsys, "dossiers", "ajoute", "Voyage à Lisbonne", "--theme", "perso", "--mots", "avion, hôtel")
    d = next(d for d in r["dossiers"] if d["code"] == "voyage-a-lisbonne")
    assert d["nom"] == "Voyage à Lisbonne" and d["mots"] == ["avion", "hôtel"] and d["origine"] == "manuel"
    assert cli.main(["dossiers", "ajoute", "Doublon", "--theme", "perso", "--code", "P-104"]) == 2
    assert cli.main(["dossiers", "ajoute", "X", "--theme", "perso", "--code", "f:X"]) == 2
    assert cli.main(["dossiers", "ajoute", "X", "--theme", "absent"]) == 2
    r = json_cli(capsys, "dossiers", "modifie", "voyage-a-lisbonne", "--nom", "Lisbonne", "--theme", "projets")
    d = next(d for d in r["dossiers"] if d["code"] == "voyage-a-lisbonne")
    assert (d["nom"], d["theme"]) == ("Lisbonne", "projets")
    # Dossier du Finder : thème et mots surchargés, nom refusé, retrait refusé.
    r = json_cli(capsys, "dossiers", "modifie", "f:Jardin partagé", "--theme", "perso", "--mots", "potager")
    d = next(d for d in r["dossiers"] if d["code"] == "f:Jardin partagé")
    assert (d["theme"], d["mots"]) == ("perso", ["potager"])
    assert cli.main(["dossiers", "modifie", "f:Jardin partagé", "--nom", "Autre"]) == 2
    assert cli.main(["dossiers", "retire", "f:Jardin partagé"]) == 2
    # Retrait d'un dossier manuel : ses fragments repassent à trier.
    fid, _ = tache(cx, cfg, ref)
    r = json_cli(capsys, "dossiers", "retire", "P-104")
    assert "P-104" not in {d["code"] for d in r["dossiers"]}
    assert cx.execute("SELECT etat FROM fragments WHERE id=?", (fid,)).fetchone()[0] == "a_trier"
    assert cx.execute("SELECT COUNT(*) FROM etiquettes WHERE valeur='P-104'").fetchone()[0] == 0


def test_position_par_adresse_ici_et_effacement(env, capsys, monkeypatch):
    vus = []

    def appeler(cfg, *args, **k):
        vus.append(args)
        if args[0] == "geocode":
            return {"adresse": "Place Bellecour, Lyon", "lat": 45.7578, "lon": 4.8320}
        return {"adresse": "", "lat": 45.75, "lon": 4.83}
    monkeypatch.setattr(aide, "appeler", appeler)
    r = json_cli(capsys, "position", "theme", "travail", "--adresse", "Bellecour Lyon", "--rayon", "2")
    p = next(t for t in r["themes"] if t["cle"] == "travail")["position"]
    assert (p["lat"], p["lon"], p["rayon_km"]) == (45.7578, 4.8320, 2.0) and p["adresse"].startswith("Place")
    r = json_cli(capsys, "position", "theme", "travail", "--rayon", "5")
    assert next(t for t in r["themes"] if t["cle"] == "travail")["position"]["rayon_km"] == 5.0
    r = json_cli(capsys, "position", "dossier", "f:Jardin partagé", "--ici")
    assert next(d for d in r["dossiers"] if d["code"] == "f:Jardin partagé")["position"]["lat"] == 45.75
    r = json_cli(capsys, "position", "dossier", "P-104", "--adresse", "Lyon")
    assert next(d for d in r["dossiers"] if d["code"] == "P-104")["position"]["rayon_km"] == 1.0
    r = json_cli(capsys, "position", "theme", "travail", "--efface")
    assert next(t for t in r["themes"] if t["cle"] == "travail")["position"] is None
    assert cli.main(["position", "theme", "projets", "--rayon", "3"]) == 2
    assert cli.main(["position", "dossier", "absent", "--ici"]) == 2
    assert [a[0] for a in vus if a[0] != "disponible"] == ["geocode", "ici", "geocode"]


def test_position_rapproche_le_dossier(env, monkeypatch):
    cfg, cx, _ = env
    monkeypatch.setattr(aide, "appeler", lambda cfg, *a, **k: {"adresse": "", "lat": 45.75, "lon": 4.83})
    reglages.position(cfg, "dossier", "dupont", ici=True)
    cfg, ref = recharger()
    fid = ajouter_fragment(cx, cfg, "notes prises sur place", heure_fiable=0)
    cx.execute("UPDATE pages SET lat=45.7501, lon=4.8301")
    cx.commit()
    classement.classer(cfg, cx, ref, arbitrage=False)
    p = cx.execute("SELECT valeur, explication FROM propositions WHERE fragment_id=? AND axe='dossier' AND rang=0",
                   (fid,)).fetchone()
    assert p["valeur"] == "dupont" and "position" in json.loads(p["explication"])


def test_racines_et_sources_reglables(env, capsys, tmp_path):
    autre = tmp_path / "perso"
    (autre / "Maison").mkdir(parents=True)
    r = json_cli(capsys, "racines", "--ajoute", str(autre), "--theme", "perso")
    assert "f:Maison" in {d["code"] for d in r["dossiers"]}
    assert cli.main(["racines", "--ajoute", str(autre)]) == 2
    assert cli.main(["racines", "--ajoute", str(tmp_path / "absent"), "--theme", "perso"]) == 2
    r = json_cli(capsys, "racines", "--retire", str(autre))
    assert "f:Maison" not in {d["code"] for d in r["dossiers"]}
    assert cli.main(["racines", "--retire", str(autre)]) == 2

    depot = tmp_path / "scans"
    depot.mkdir()
    (depot / "note.jpg").write_bytes(b"x")
    r = json_cli(capsys, "sources", "--ajoute", str(depot), "--nature", "scans")
    s = next(s for s in r["sources"] if s["chemin"] == str(depot.resolve()))
    assert (s["nature"], s["existe"], s["fichiers"]) == ("scans", True, 1)
    r = json_cli(capsys, "sources", "--retire", str(depot))
    assert str(depot.resolve()) not in {s["chemin"] for s in r["sources"]}


def test_regles_simples_et_bornes(env, capsys, tmp_path):
    r = json_cli(capsys, "regle", "seuil", "0,9")
    assert r["lecture"]["seuil"] == 0.9
    assert json_cli(capsys, "regle", "moteur", "vision")["lecture"]["moteur"] == "vision"
    r = json_cli(capsys, "regle", "moteur", "mixte")
    assert r["lecture"]["moteur_effectif"] == "mixte"
    r = json_cli(capsys, "regle", "ia_locale", "oui")
    assert r["lecture"]["ia_locale"] is True and r["lecture"]["moteur_effectif"] == "apple"
    assert json_cli(capsys, "regle", "profil", "Architecte, notes de chantier")["lecture"]["profil"].startswith("Archi")
    assert json_cli(capsys, "regle", "priorite", "5")["rappels"]["priorite"] == 5
    assert json_cli(capsys, "regle", "liste_repli", "")["rappels"]["liste_repli"] == "Rappels"
    assert json_cli(capsys, "regle", "duree_rdv", "45")["calendrier"]["duree_min"] == 45
    assert json_cli(capsys, "regle", "apparence", "sombre")["apparence"] == "sombre"
    notes = tmp_path / "notes"
    notes.mkdir()
    assert json_cli(capsys, "regle", "connaissances", str(notes))["connaissances"]["dossier"] == str(notes.resolve())
    assert json_cli(capsys, "regle", "connaissances_actives", "non")["connaissances"]["actif"] is False
    for cle, v in (("seuil", "0,2"), ("moteur", "autre"), ("priorite", "3"), ("duree_rdv", "2"),
                   ("apparence", "rose"), ("connaissances", str(tmp_path / "absent")), ("connaissances_actives", "peut-être"),
                   ("fond_minutes", "1"), ("duree_rdv", "beaucoup"), ("ia_locale", "bof")):
        assert cli.main(["regle", cle, v]) == 2, cle
    assert Config().preparer().seuil == 0.9


def test_fond_ecrit_le_plist_sans_le_charger(env, capsys, tmp_path):
    cfg, _, _ = env
    r = json_cli(capsys, "fond", "--active")
    assert r["fond"] == {"actif": True, "minutes": 30}
    chemin = tmp_path / "agents" / f"{reglages.LABEL}.plist"
    p = plistlib.loads(chemin.read_bytes())
    assert p["Label"] == "fr.trifold.app" and p["StartInterval"] == 1800
    assert p["ProgramArguments"] == [str(cfg.data / "bin/trifold"), "tout"]
    json_cli(capsys, "regle", "fond_minutes", "15")
    assert plistlib.loads(chemin.read_bytes())["StartInterval"] == 900
    r = json_cli(capsys, "fond", "--coupe")
    assert r["fond"]["actif"] is False and not chemin.exists()


def test_listes_en_essai(env, capsys):
    r = json_cli(capsys, "listes")
    assert "Rappels" in r["listes"] and "Perso" in r["listes"] and r["calendriers"] == ["Essai"]


def test_lecture_type_les_fragments(env, monkeypatch):
    cfg, cx, ref = env
    doc(cx)
    enregistrer_page(cfg, cx, "photo:a", 1, page_ecrite())
    rep = {"reunion": {"objet": "Point vélo", "participants": ["Durand"]},
           "fragments": [{"texte": "RDV garage le 14", "nature": "rdv", "taches": [],
                          "rdv": [{"objet": "Garage", "date": "2027-01-14", "heure": "9:30", "lieu": "Lyon"},
                                  {"objet": "sans date", "date": "bientôt"}]},
                         {"texte": "Envoyer le plan", "nature": "tache", "taches": [{"action": "Envoyer le plan"}]},
                         {"texte": "Le taux de raccordement atteint 80 %", "nature": "inconnue", "taches": []}]}
    monkeypatch.setattr(lecture, "lire_apple", lambda *a, **k: rep)
    lecture.lire(cfg, cx, ref)
    assert [r[0] for r in cx.execute("SELECT nature FROM fragments ORDER BY ordre")] == ["rdv", "tache", "information"]
    r = cx.execute("SELECT objet, date, heure, lieu, etat FROM rdv").fetchall()
    assert len(r) == 1 and tuple(r[0]) == ("Garage", "2027-01-14", "9:30", "Lyon", "propose")
    assert json.loads(cx.execute("SELECT reunion FROM pages").fetchone()[0])["objet"] == "Point vélo"


def proposer(cx, fid, axe, valeur, score, libelle=None):
    cx.execute("INSERT INTO propositions(fragment_id, axe, valeur, libelle, score, rang, explication) "
               "VALUES (?,?,?,?,?,0,'{}')", (fid, axe, valeur, libelle or valeur, score))
    cx.execute("UPDATE fragments SET etat='a_trier' WHERE id=?", (fid,))


def test_seuils_par_axe_sans_recalcul(env):
    cfg, cx, ref = env
    a = ajouter_fragment(cx, cfg, "idée de budget pour la commission", page_id="photo:a:1")
    b = ajouter_fragment(cx, cfg, "relire les conclusions Bertin", page_id="photo:b:1")
    proposer(cx, a, "dossier", "aucun", 0.55)
    proposer(cx, a, "theme", "projets", 0.52)
    proposer(cx, b, "dossier", "dupont", 0.7)  # vrai dossier sous 0,85 : reste à trier
    proposer(cx, b, "theme", "travail", 0.9)
    cx.commit()
    assert classement.appliquer_seuils(cfg, cx) == 1
    etats = dict(cx.execute("SELECT id, etat FROM fragments").fetchall())
    assert etats[a] == "auto" and etats[b] == "a_trier"
    assert cx.execute("SELECT COUNT(*) FROM propositions").fetchone()[0] == 4  # rien de recalculé
    cfg.seuil_theme = 0.6  # seuil relevé : l'étiquette d'office est retirée
    classement.appliquer_seuils(cfg, cx)
    assert cx.execute("SELECT etat FROM fragments WHERE id=?", (a,)).fetchone()[0] == "a_trier"


def test_seuils_lus_dans_les_reglages(env):
    cfg, cx, ref = env
    cfg.seuil_theme = 0.42
    cfg.enregistrer()
    c = Config().preparer()
    assert c.seuil_theme == 0.42 and c.seuil == 0.85


def test_bruit_ecarte_sans_rien_supprimer(env):
    from trifold import menage
    cfg, cx, ref = env
    bruit = [ajouter_fragment(cx, cfg, t, page_id=f"photo:n{i}:1") for i, t in enumerate(["A", "↳ [?]", "12 h 10", "Nadia"])]
    garde = ajouter_fragment(cx, cfg, "Salut Alex", page_id="photo:g:1")
    court_tache = ajouter_fragment(cx, cfg, "IA", page_id="photo:t:1")
    cx.execute("INSERT INTO taches(fragment_id, action, maj) VALUES (?, 'Voir IA', 0)", (court_tache,))
    cx.commit()
    assert menage.marquer_bruit(cx) == 4
    etats = dict(cx.execute("SELECT id, etat FROM fragments").fetchall())
    assert all(etats[i] == "bruit" for i in bruit)
    assert etats[garde] != "bruit" and etats[court_tache] != "bruit"
    assert cx.execute("SELECT COUNT(*) FROM fragments").fetchone()[0] == 6
    classement.classer(cfg, cx, ref, tout=True, arbitrage=False)
    assert cx.execute("SELECT COUNT(*) FROM fragments WHERE etat='bruit'").fetchone()[0] == 4


def test_natures_retrouvees_sur_le_texte(env):
    from datetime import date
    from trifold import menage
    cfg, cx, ref = env
    t = ajouter_fragment(cx, cfg, "Relancer le plombier", page_id="photo:t:1")
    cx.execute("INSERT INTO taches(fragment_id, action, maj) VALUES (?, 'Relancer le plombier', 0)", (t,))
    r = ajouter_fragment(cx, cfg, "Atelier vélo\nRDV 12/12 à 14h30 avec Sam", page_id="photo:r:1",
                         ecrite_le=time.mktime((2026, 12, 4, 10, 0, 0, 0, 0, -1)))
    i = ajouter_fragment(cx, cfg, "Réflexion sur le livre du 12/07/2025", page_id="photo:i:1")
    cx.commit()
    s = menage.natures(cx)
    assert s == {"taches": 1, "rdv": 1}
    nat = dict(cx.execute("SELECT id, nature FROM fragments").fetchall())
    assert nat[t] == "tache" and nat[r] == "rdv" and nat[i] == "information"
    rdv = cx.execute("SELECT date, heure, etat FROM rdv WHERE fragment_id=?", (r,)).fetchone()
    assert tuple(rdv) == ("2026-12-12", "14:30", "propose")
    assert menage.natures(cx) == {"taches": 0, "rdv": 0}  # idempotent
    assert menage.trouver_rdv("rencontre le 3 janv.", date(2026, 12, 20))["date"] == "2027-01-03"
    assert menage.trouver_rdv("Réunion 11.09 Équipe", date(2026, 9, 11)) is None  # réunion du jour, pas un RDV
    assert menage.trouver_rdv("RDV 5.01 | 14h\nBernard", date(2026, 12, 20))["objet"] == "Bernard"


def test_lecture_mixte_garde_le_local_si_sur(env, monkeypatch, tmp_path):
    cfg, cx, ref = env
    (tmp_path / "claude").write_text("")
    cfg.claude = str(tmp_path / "claude")
    appels, locales = [], []
    monkeypatch.setattr(lecture, "lire_claude", lambda *a, **k: appels.append(1) or {"fragments": []})
    monkeypatch.setattr(lecture, "lire_apple", lambda *a, **k: locales.append(1) or {"fragments": []})
    sur = {"fragments": [{"texte": "Texte imprimé très lisible de la page", "confiance": 0.97, "minimum": 0.95,
                          "taches": []}], "texte": "Texte imprimé très lisible de la page", "confiance": 0.97,
           "minimum": 0.95}
    monkeypatch.setattr(lecture, "ocr", lambda c, i: json.loads(json.dumps(sur)))
    assert lecture.lire_mixte(cfg, tmp_path / "p.png", [], "", "scan")["moteur"] == "vision"
    assert appels == []
    sur["minimum"] = 0.5  # une ligne manuscrite en marge : Claude lit la page
    assert lecture.lire_mixte(cfg, tmp_path / "p.png", [], "", "scan")["moteur"] == "claude"
    assert len(appels) == 1


def test_ia_locale_jamais_claude(env, monkeypatch, tmp_path):
    cfg, cx, ref = env
    (tmp_path / "claude").write_text("")
    cfg.claude = str(tmp_path / "claude")
    cfg.ia_locale = True
    assert cfg.moteur == "apple" and not cfg.claude_permis
    monkeypatch.setattr(lecture.subprocess, "run", lambda *a, **k: pytest.fail("Claude appelé"))
    with pytest.raises(lecture.ClaudeInterdit):
        lecture.appeler_claude(cfg, "bonjour")
    monkeypatch.setattr(lecture, "lire_apple", lambda *a, **k: {"fragments": []})
    monkeypatch.setattr(lecture, "ocr", lambda c, i: {"texte": "", "confiance": 0.1, "minimum": 0.1})
    assert lecture.lire_mixte(cfg, tmp_path / "p.png", [], "", "scan")["moteur"] == "apple"
    cfg.projections_actives = True
    monkeypatch.setattr(cfg.__class__, "outils", property(lambda s: tmp_path / "claude"), raising=False)
    assert aide.modele_texte(cfg) == "apple"
    cfg.ia_locale = False
    assert aide.modele_texte(cfg) == "claude"
    cfg.moteur_lecture = "apple"
    assert aide.modele_texte(cfg) == "apple"


def test_taches_en_rafale(env):
    cfg, cx, ref = env
    f = ajouter_fragment(cx, cfg, "Appeler la banque et relancer l'expert", page_id="photo:t:1")
    ids = [cx.execute("INSERT INTO taches(fragment_id, action, maj) VALUES (?,?,?)", (f, a, time.time())).lastrowid
           for a in ("Appeler la banque", "Relancer l'expert")]
    cx.commit()
    assert cli.main(["tache", str(ids[0]), "validee", str(ids[1])]) == 0
    assert {r[0] for r in cx.execute("SELECT etat FROM taches")} == {"validee"}


def test_texte_modifie_puis_retabli(env, capsys, monkeypatch):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "Appeler le plonbier [?] du quartier")
    cx.execute("UPDATE fragments SET confiance_lecture=0.6 WHERE id=?", (fid,))
    cx.commit()
    assert cli.main(["texte", str(fid), "Appeler le plombier du quartier"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["modifie"] and rep["texte_lu"] == "Appeler le plonbier [?] du quartier"
    f = cx.execute("SELECT texte, texte_lu, confiance_lecture FROM fragments WHERE id=?", (fid,)).fetchone()
    assert f[:] == ("Appeler le plombier du quartier", "Appeler le plonbier [?] du quartier", 1)
    c = cx.execute("SELECT avant, apres FROM corrections WHERE axe='texte'").fetchone()
    assert c[:] == ("Appeler le plonbier [?] du quartier", "Appeler le plombier du quartier")
    # Une deuxième modification garde la première lecture, pas le texte intermédiaire.
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("Appeler le plombier\ndu quartier voisin\n"))
    assert cli.main(["texte", str(fid), "-"]) == 0
    capsys.readouterr()
    f = cx.execute("SELECT texte, texte_lu FROM fragments WHERE id=?", (fid,)).fetchone()
    assert f[:] == ("Appeler le plombier\ndu quartier voisin", "Appeler le plonbier [?] du quartier")
    assert cli.main(["texte", str(fid), "   "]) == 2  # un texte vide ne remplace rien
    assert cli.main(["texte", "999", "x"]) == 2
    capsys.readouterr()
    assert cli.main(["texte", str(fid), "--retablit"]) == 0
    assert not json.loads(capsys.readouterr().out)["modifie"]
    f = cx.execute("SELECT texte, texte_lu, confiance_lecture, confiance_lue FROM fragments WHERE id=?", (fid,)).fetchone()
    assert f[:] == ("Appeler le plonbier [?] du quartier", None, 0.6, None)
    assert apprentissage.precision(cx)["dossier"]["gestes"] == 0  # l'axe texte ne compte pas dans la précision


def test_recherche_suit_le_texte_modifie(env):
    cfg, cx, ref = env
    fid = ajouter_fragment(cx, cfg, "Relancer le notère pour l'acte")
    trouve = lambda mot: [r[0] for r in cx.execute("SELECT rowid FROM fragments_fts WHERE fragments_fts MATCH ?", (f'"{mot}"',))]
    assert trouve("notère") == [fid]
    edition.modifier(cx, fid, "Relancer le notaire pour l'acte")
    assert trouve("notaire") == [fid] and trouve("notère") == []


def _relire(cfg, cx, ref, monkeypatch, textes):
    monkeypatch.setattr(lecture, "lire_apple", lambda cfg, image, lex, tt="", **k: {
        "fragments": [{"texte": t, "taches": [], "confiance": 0.8} for t in textes]})
    return lecture.lire(cfg, cx, ref)


def test_correction_reportee_apres_relecture(env, monkeypatch):
    cfg, cx, ref = env
    doc(cx)
    enregistrer_page(cfg, cx, "photo:a", 1, page_ecrite())
    _relire(cfg, cx, ref, monkeypatch, ["Réunion Bertine lundi, relancer l'expair", "Acheter du pain"])
    f1, f2 = [r[0] for r in cx.execute("SELECT id FROM fragments ORDER BY ordre")]
    edition.modifier(cx, f1, "Réunion Bertin lundi, relancer l'expert")
    apprentissage.etiqueter(cfg, cx, ref, f1, "dossier", "dupont")
    apprentissage.etiqueter(cfg, cx, ref, f2, "theme", "perso")
    # La page change : ses fragments restent tant qu'elle attend sa relecture.
    assert enregistrer_page(cfg, cx, "photo:a", 1, page_ecrite("Note complétée", taille=(820, 1000)))
    assert cx.execute("SELECT etat FROM pages").fetchone()[0] == "a_lire"
    assert cx.execute("SELECT COUNT(*) FROM fragments").fetchone()[0] == 2
    st = _relire(cfg, cx, ref, monkeypatch, ["Acheter du pain", "Réunion Bertine lundi, relancer l'expair.", "Ligne ajoutée"])
    assert st["textes_reportes"] == 2 and st["textes_non_reportes"] == 0
    lignes = {r["texte"]: r for r in cx.execute("SELECT * FROM fragments")}
    corrige = lignes["Réunion Bertin lundi, relancer l'expert"]
    assert corrige["texte_lu"] == "Réunion Bertine lundi, relancer l'expair." and corrige["confiance_lecture"] == 1
    assert lignes["Acheter du pain"]["texte_lu"] is None and lignes["Ligne ajoutée"]["texte_lu"] is None
    etiq = lambda fid: {r["axe"]: (r["valeur"], r["origine"]) for r in cx.execute(
        "SELECT axe, valeur, origine FROM etiquettes WHERE fragment_id=? AND origine='utilisateur'", (fid,))}
    assert etiq(corrige["id"]) == {"dossier": ("dupont", "utilisateur")}
    assert etiq(lignes["Acheter du pain"]["id"]) == {"theme": ("perso", "utilisateur")}
    assert cx.execute("SELECT fragment_id FROM corrections WHERE axe='texte'").fetchone()[0] == corrige["id"]
    assert cli.etat(cfg, cx)["textes_modifies"] == 1


def test_correction_journalisee_si_la_relecture_differe(env, monkeypatch):
    cfg, cx, ref = env
    doc(cx)
    enregistrer_page(cfg, cx, "photo:a", 1, page_ecrite())
    _relire(cfg, cx, ref, monkeypatch, ["Voir le dossier Bertin avant jeudi"])
    fid = cx.execute("SELECT id FROM fragments").fetchone()[0]
    edition.modifier(cx, fid, "Voir le dossier Bertin avant vendredi")
    enregistrer_page(cfg, cx, "photo:a", 1, page_ecrite("Autre page", taille=(820, 1000)))
    st = _relire(cfg, cx, ref, monkeypatch, ["Budget annuel, réunion de famille"])
    assert st["textes_non_reportes"] == 1
    assert cx.execute("SELECT texte, texte_lu FROM fragments").fetchone()[:] == ("Budget annuel, réunion de famille", None)
    j = json.loads(cx.execute("SELECT detail FROM journal WHERE quoi='texte_non_reporte'").fetchone()[0])
    assert j["texte"] == "Voir le dossier Bertin avant vendredi" and j["lecture"] == "Voir le dossier Bertin avant jeudi"
    assert cli.etat(cfg, cx)["textes_non_reportes"] == 1


def test_base_ancienne_recoit_la_colonne(env):
    cfg, cx, ref = env
    assert {"texte_lu", "confiance_lue"} <= {r["name"] for r in cx.execute("PRAGMA table_info(fragments)")}



def test_connecteur_et_racine_a_fiches(env, tmp_path):
    cfg, cx, ref = env
    module = tmp_path / "logiciel.py"
    module.write_text(
        "def charger(cfg):\n"
        "    return [{'code': 'A-12', 'titre': 'Location atelier', 'theme': 'travail', 'libelle': 'A-12 Martin · Atelier',\n"
        "             'nom': 'A-12 Martin', 'noms': ['Martin']}, {'titre': 'sans code'}]\n"
        "def agenda(cfg, debut, fin):\n"
        "    return [{'titre': 'Visite', 'debut': debut + 60, 'fin': debut + 3600, 'dossier': 'A-12'}]\n")
    casse = tmp_path / "casse.py"
    casse.write_text("def charger(cfg):\n    raise RuntimeError('base absente')\n")
    notes = tmp_path / "coffre"
    (notes / "Alex").mkdir(parents=True)
    (notes / "Alex" / "Alex.md").write_text("---\nperimetre: famille\n---\n# Alex\n")
    (notes / "Sans fiche").mkdir()
    cfg.connecteurs = [str(module), str(casse)]
    cfg.racines.append({"chemin": str(notes), "theme": "", "prefixe": "c", "alias": {"famille": "perso"}})
    r = Referentiel(cfg)
    d = r.dossiers["A-12"]
    assert d.origine == "connecteur" and d.libelle == "A-12 Martin · Atelier" and d.nom == "A-12 Martin"
    assert "Martin" in r.noms_propres()
    assert r.dossiers["c:Alex"].theme == "perso" and r.dossiers["c:Sans fiche"].theme == cfg.theme_defaut
    assert r.dossier_dans("Relire le devis A‐12 avant jeudi") == "A-12"
    assert [e.dossier for e in r.agenda(1000.0, 9000.0)] == ["A-12"]
    f = ajouter_fragment(cx, cfg, "Devis A‐12 : relancer le fournisseur")
    c = classement.Classeur(cfg, cx, r)
    page = cx.execute("SELECT * FROM pages").fetchone()
    assert c.signaux_dossier(cx.execute("SELECT * FROM fragments WHERE id=?", (f,)).fetchone(), page,
                             cx.execute("SELECT * FROM documents").fetchone(), {})["A-12"]


def test_version(capsys):
    assert cli.main(["version"]) == 0
    projet = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text())
    assert capsys.readouterr().out.strip() == projet["project"]["version"]
