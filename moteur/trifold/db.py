"""Base SQLite de Trifold. Schéma lu aussi par l'app (app/src/base.rs)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,              -- scan:<sha> | photo:<sha>
  source TEXT NOT NULL,             -- scan | photo
  nom TEXT NOT NULL,
  chemin TEXT,                      -- fichier d'origine
  dossier_tablette TEXT,            -- dossier parent du fichier (rangement passé)
  version TEXT,                     -- date de modification distante ou empreinte
  original_a_garder INTEGER DEFAULT 0,
  maj REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pages (
  id TEXT PRIMARY KEY,              -- <document>:<page>
  document_id TEXT NOT NULL REFERENCES documents(id),
  numero INTEGER NOT NULL,
  image TEXT,                       -- PNG dans le cache
  ecrite_le REAL,                   -- horodatage (EXIF, scan)
  heure_fiable INTEGER DEFAULT 0,   -- 1 si l'heure est celle de l'écriture
  lat REAL, lon REAL,
  empreinte TEXT,                   -- dHash, doublons
  doublon_de TEXT,
  texte_tape TEXT,
  etat TEXT NOT NULL DEFAULT 'a_lire', -- a_lire | lue | vide | erreur
  erreur TEXT,
  maj REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS fragments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  page_id TEXT NOT NULL REFERENCES pages(id),
  ordre INTEGER NOT NULL,
  texte TEXT NOT NULL,
  imprime TEXT,
  date_ecrite TEXT,
  marque_dossier TEXT,
  sujet TEXT,
  personnes TEXT,                   -- JSON
  confiance_lecture REAL,
  etat TEXT NOT NULL DEFAULT 'a_classer', -- a_classer | auto | a_trier | valide
  maj REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS propositions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fragment_id INTEGER NOT NULL REFERENCES fragments(id) ON DELETE CASCADE,
  axe TEXT NOT NULL,                -- dossier | theme
  valeur TEXT NOT NULL,             -- code dossier, « aucun », ou clé de thème / sous-thème
  libelle TEXT,
  score REAL NOT NULL,
  rang INTEGER NOT NULL,
  explication TEXT                  -- JSON {signal: apport, ...}
);
CREATE TABLE IF NOT EXISTS etiquettes (
  fragment_id INTEGER NOT NULL REFERENCES fragments(id) ON DELETE CASCADE,
  axe TEXT NOT NULL,
  valeur TEXT NOT NULL,
  libelle TEXT,
  origine TEXT NOT NULL,            -- auto | utilisateur
  le REAL NOT NULL,
  PRIMARY KEY (fragment_id, axe)
);
CREATE TABLE IF NOT EXISTS taches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fragment_id INTEGER NOT NULL REFERENCES fragments(id) ON DELETE CASCADE,
  action TEXT NOT NULL,
  echeance TEXT,
  case_dessinee INTEGER DEFAULT 0,
  etat TEXT NOT NULL DEFAULT 'proposee', -- proposee | validee | rejetee | faite
  rappel_id TEXT,
  maj REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS rdv (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fragment_id INTEGER NOT NULL REFERENCES fragments(id) ON DELETE CASCADE,
  objet TEXT NOT NULL,
  date TEXT,                        -- AAAA-MM-JJ
  heure TEXT,                       -- HH:MM, vide = journée entière
  duree_min INTEGER DEFAULT 60,
  lieu TEXT,
  etat TEXT NOT NULL DEFAULT 'propose', -- propose | valide | rejete
  evenement_id TEXT,
  calendrier TEXT,
  maj REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reunions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id TEXT NOT NULL,
  date TEXT NOT NULL,               -- AAAA-MM-JJ
  objet TEXT,
  participants TEXT,                -- JSON
  empreinte TEXT,                   -- empreinte du texte source, le compte rendu n'est refait que s'il change
  corps TEXT,                       -- Markdown du compte rendu
  maj REAL NOT NULL,
  UNIQUE (document_id, date)
);
CREATE TABLE IF NOT EXISTS notes_coffre (
  cle TEXT PRIMARY KEY,             -- fragment:<id> | dossier:<code> | theme:<clé> | reunion:<id>
  chemin TEXT NOT NULL,             -- relatif à la racine du coffre, figé à la première écriture
  empreinte TEXT
);
CREATE TABLE IF NOT EXISTS alias (
  terme TEXT NOT NULL,              -- forme normalisée lue dans les notes
  axe TEXT NOT NULL,
  valeur TEXT NOT NULL,
  poids REAL NOT NULL DEFAULT 1,
  vu INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (terme, axe, valeur)
);
CREATE TABLE IF NOT EXISTS lieux (
  nom TEXT PRIMARY KEY,
  lat REAL NOT NULL, lon REAL NOT NULL,
  axe TEXT NOT NULL, valeur TEXT NOT NULL,
  vu INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS poids_signaux (
  signal TEXT PRIMARY KEY,
  poids REAL NOT NULL,
  justes INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS corrections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  fragment_id INTEGER NOT NULL,
  axe TEXT NOT NULL,
  avant TEXT, apres TEXT NOT NULL,
  le REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS copies_dossier (
  fragment_id INTEGER PRIMARY KEY,
  etat TEXT NOT NULL,               -- a_copier | copiee | refusee
  chemin TEXT,
  le REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  le REAL NOT NULL,
  quoi TEXT NOT NULL,
  detail TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS fragments_fts USING fts5(texte, imprime, sujet, content='fragments', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS fragments_ai AFTER INSERT ON fragments BEGIN
  INSERT INTO fragments_fts(rowid, texte, imprime, sujet) VALUES (new.id, new.texte, new.imprime, new.sujet);
END;
CREATE TRIGGER IF NOT EXISTS fragments_ad AFTER DELETE ON fragments BEGIN
  INSERT INTO fragments_fts(fragments_fts, rowid, texte, imprime, sujet) VALUES('delete', old.id, old.texte, old.imprime, old.sujet);
END;
CREATE TRIGGER IF NOT EXISTS fragments_au AFTER UPDATE OF texte, imprime, sujet ON fragments BEGIN
  INSERT INTO fragments_fts(fragments_fts, rowid, texte, imprime, sujet) VALUES('delete', old.id, old.texte, old.imprime, old.sujet);
  INSERT INTO fragments_fts(rowid, texte, imprime, sujet) VALUES (new.id, new.texte, new.imprime, new.sujet);
END;
CREATE INDEX IF NOT EXISTS i_pages_doc ON pages(document_id);
CREATE INDEX IF NOT EXISTS i_frag_page ON fragments(page_id);
CREATE INDEX IF NOT EXISTS i_frag_etat ON fragments(etat);
CREATE INDEX IF NOT EXISTS i_prop_frag ON propositions(fragment_id);
CREATE INDEX IF NOT EXISTS i_rdv_frag ON rdv(fragment_id);
"""

POIDS_INITIAUX = {
    "marque": 3.0,      # code du dossier écrit sur la page
    "moment": 1.6,      # page écrite pendant un RDV de l'agenda
    "lieu": 1.0,        # GPS de la photo
    "imprime": 1.4,     # texte imprimé de la page annotée
    "mots": 1.0,        # mots-clés et nom du dossier
    "rangement": 0.8,   # dossier d'origine du fichier
    "voisinage": 0.7,   # fragments voisins du même document
    "alias": 1.3,       # corrections passées de l'utilisateur
    "modele": 1.2,      # arbitrage d'Apple Intelligence
    "position": 1.2,    # page prise près du lieu d'un dossier ou d'un thème
    "absence": 1.0,     # aucun dossier ne ressort (candidat « aucun »)
    "dossier": 3.0,     # axe thème : un dossier retenu emporte son thème
}


# Migration douce : la colonne n'est créée que si elle manque.
COLONNES = {
    "fragments": {"nature": "TEXT NOT NULL DEFAULT 'information'",    # tache | rdv | information
                  "texte_lu": "TEXT",          # lecture d'origine, vide tant que le texte n'a pas été modifié
                  "confiance_lue": "REAL"},    # confiance de la lecture d'origine, rendue quand le texte est rétabli
    "pages": {"reunion": "TEXT"},                                     # JSON {objet, participants} si la page est une réunion
    "taches": {"titre": "TEXT", "liste": "TEXT", "priorite": "INTEGER DEFAULT 0"},
}


ORIGINE = "utilisateur"
ANCIENNE_ORIGINE = "ma" + "rc"  # bases d'avant l'édition Apple


def ouvrir(chemin: Path) -> sqlite3.Connection:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    cx = sqlite3.connect(chemin, timeout=30)
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA foreign_keys=ON")
    cx.executescript(SCHEMA)
    for table, colonnes in COLONNES.items():
        presentes = {r["name"] for r in cx.execute(f"PRAGMA table_info({table})")}
        for nom, definition in colonnes.items():
            if nom not in presentes:
                cx.execute(f"ALTER TABLE {table} ADD COLUMN {nom} {definition}")
    cx.execute("UPDATE etiquettes SET origine = ? WHERE origine = ?", (ORIGINE, ANCIENNE_ORIGINE))
    for s, p in POIDS_INITIAUX.items():
        cx.execute("INSERT OR IGNORE INTO poids_signaux(signal, poids) VALUES (?, ?)", (s, p))
    cx.commit()
    return cx


def journal(cx: sqlite3.Connection, quoi: str, detail: str = "") -> None:
    cx.execute("INSERT INTO journal(le, quoi, detail) VALUES (?, ?, ?)", (time.time(), quoi, detail))
