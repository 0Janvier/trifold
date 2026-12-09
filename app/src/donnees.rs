//! Lecture de la base Trifold (SQLite, lecture seule) et gestes de l'utilisateur.
//!
//! L'app n'écrit jamais dans la base. Chaque geste passe par la commande
//! `trifold` du moteur, qui tient l'apprentissage (alias, lieux, poids).

use std::cell::Cell;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};

use chrono::{Local, TimeZone};
use rusqlite::{Connection, OpenFlags, Row, params};

pub fn dossier_donnees() -> PathBuf {
    std::env::var_os("TRIFOLD_DATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| support().join("Trifold"))
}

fn support() -> PathBuf {
    dirs::home_dir()
        .unwrap_or_default()
        .join("Library/Application Support")
}

/// Chemin montré à l'écran : le dossier personnel devient « ~ », pour qu'une capture ne montre pas le nom du compte.
pub fn abrege(chemin: &str) -> String {
    let maison = dirs::home_dir().unwrap_or_default();
    match std::path::Path::new(chemin).strip_prefix(&maison) {
        Ok(reste) if !maison.as_os_str().is_empty() => {
            if reste.as_os_str().is_empty() { "~".into() } else { format!("~/{}", reste.display()) }
        }
        _ => chemin.to_string(),
    }
}

pub fn binaire() -> PathBuf {
    std::env::var_os("TRIFOLD_BIN")
        .map(PathBuf::from)
        .unwrap_or_else(|| support().join("Trifold/bin/trifold"))
}

#[derive(Clone, Debug)]
pub struct Prop {
    pub valeur: String,
    pub libelle: String,
    pub score: f64,
    pub pourquoi: Vec<String>,
}

#[derive(Clone, Debug)]
pub struct Etiquette {
    pub valeur: String,
    pub libelle: String,
    pub par_utilisateur: bool,
}

#[derive(Clone, Debug)]
pub struct Tache {
    pub id: i64,
    pub fragment: i64,
    pub action: String,
    pub echeance: Option<String>,
    pub etat: String,
    pub dossier: String,
    /// Vrai quand le rappel existe déjà dans Rappels.
    pub rappel: bool,
    pub liste: Option<String>,
    /// Note écrite il y a plus de 30 jours : repliée sous « Plus anciennes ».
    pub ancienne: bool,
}

/// Un rendez-vous relevé dans une note, proposé puis enregistré au Calendrier.
#[derive(Clone, Debug)]
pub struct Rdv {
    pub id: i64,
    pub objet: String,
    pub date: Option<String>,
    pub heure: Option<String>,
    pub etat: String,
    pub calendrier: Option<String>,
    pub dossier: String,
    pub au_calendrier: bool,
}

#[derive(Clone, Debug)]
pub struct Fragment {
    pub id: i64,
    pub texte: String,
    /// Lecture d'origine, présente quand le texte a été modifié à la main.
    pub texte_lu: Option<String>,
    pub sujet: Option<String>,
    pub etat: String,
    /// tache | rdv | information
    pub nature: String,
    pub image: Option<PathBuf>,
    pub source: String,
    pub document: String,
    pub numero: i64,
    /// Identifiant de la page (`<document>:<numéro>`, du texte).
    pub page: String,
    pub quand: String,
    pub dossier: Vec<Prop>,
    pub theme: Vec<Prop>,
    pub etiq_dossier: Option<Etiquette>,
    pub etiq_theme: Option<Etiquette>,
    pub taches: Vec<Tache>,
    pub rdvs: Vec<Rdv>,
}

impl Fragment {
    /// Étiquette retenue sur un axe : celle de l'utilisateur, sinon la proposition de tête.
    pub fn retenu(&self, axe: &str) -> Option<String> {
        let (e, p) = if axe == "dossier" {
            (&self.etiq_dossier, &self.dossier)
        } else {
            (&self.etiq_theme, &self.theme)
        };
        e.as_ref()
            .map(|e| e.libelle.clone())
            .or_else(|| p.first().map(|p| p.libelle.clone()))
    }
}

#[derive(Clone, Debug)]
pub struct Groupe {
    pub valeur: String,
    pub libelle: String,
    pub n: i64,
}

#[derive(Clone, Debug, Default)]
pub struct Compteurs {
    pub a_trier: i64,
    pub classes: i64,
    pub taches: i64,
    pub a_lire: i64,
}

pub struct Base {
    cx: Connection,
    /// La base porte la colonne `texte_lu` (moteur 0.3.1 ou plus récent).
    edition: Cell<bool>,
}

const SOURCE_LIBELLE: [(&str, &str); 2] = [("scan", "scan"), ("photo", "photo")];

/// Valeur retenue d'un fragment sur un axe (étiquette, sinon proposition de tête).
const RETENU: &str = "
  SELECT f.id AS fid, COALESCE(e.valeur, p.valeur) AS valeur, COALESCE(e.libelle, p.libelle) AS libelle
  FROM fragments f
  LEFT JOIN etiquettes e ON e.fragment_id = f.id AND e.axe = ?1
  LEFT JOIN propositions p ON p.fragment_id = f.id AND p.axe = ?1 AND p.rang = 0
  WHERE f.etat IN ('auto', 'valide')";

impl Base {
    pub fn ouvrir() -> Result<Self, String> {
        let chemin = dossier_donnees().join("trifold.db");
        if !chemin.exists() {
            return Err(format!("Base absente : {}", abrege(&chemin.display().to_string())));
        }
        let cx = Connection::open_with_flags(
            &chemin,
            OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        )
        .map_err(|e| format!("Base illisible : {e}"))?;
        let _ = cx.busy_timeout(std::time::Duration::from_secs(5));
        Ok(Base { cx, edition: Cell::new(false) })
    }

    /// Vrai quand le moteur installé sait modifier le texte d'un fragment.
    /// La colonne arrive avec la première commande du moteur 0.3.1, donc la question se repose tant qu'elle manque.
    pub fn edition(&self) -> bool {
        if !self.edition.get() {
            let presente = self
                .cx
                .query_row("SELECT COUNT(*) FROM pragma_table_info('fragments') WHERE name = 'texte_lu'", [], |r| {
                    r.get::<_, i64>(0)
                })
                .unwrap_or(0)
                > 0;
            self.edition.set(presente);
        }
        self.edition.get()
    }

    pub fn compteurs(&self) -> Compteurs {
        let n = |sql: &str| self.cx.query_row(sql, [], |r| r.get(0)).unwrap_or(0);
        Compteurs {
            a_trier: n("SELECT COUNT(*) FROM fragments WHERE etat='a_trier'"),
            classes: n("SELECT COUNT(*) FROM fragments WHERE etat IN ('auto','valide')"),
            taches: n("SELECT COUNT(*) FROM taches WHERE etat IN ('proposee','validee')")
                + n("SELECT COUNT(*) FROM rdv WHERE etat = 'propose'"),
            a_lire: n("SELECT COUNT(*) FROM pages WHERE etat='a_lire'"),
        }
    }

    fn ids(&self, sql: &str, p: &[&dyn rusqlite::ToSql]) -> Vec<i64> {
        let Ok(mut st) = self.cx.prepare(sql) else {
            return vec![];
        };
        st.query_map(p, |r| r.get(0))
            .map(|it| it.flatten().collect())
            .unwrap_or_default()
    }

    pub fn a_trier(&self) -> Vec<Fragment> {
        let ids = self.ids(
            "SELECT f.id FROM fragments f JOIN pages p ON p.id = f.page_id
             WHERE f.etat = 'a_trier' ORDER BY COALESCE(p.ecrite_le, p.maj) DESC, f.ordre",
            &[],
        );
        self.charger(&ids)
    }

    pub fn groupes(&self, axe: &str) -> Vec<Groupe> {
        let sql = format!(
            "SELECT valeur, MAX(libelle), COUNT(*) FROM ({RETENU}) WHERE valeur IS NOT NULL
             GROUP BY valeur ORDER BY (valeur = 'aucun'), COUNT(*) DESC, valeur"
        );
        let Ok(mut st) = self.cx.prepare(&sql) else {
            return vec![];
        };
        st.query_map(params![axe], |r| {
            Ok(Groupe {
                valeur: r.get(0)?,
                libelle: r.get::<_, Option<String>>(1)?.unwrap_or_default(),
                n: r.get(2)?,
            })
        })
        .map(|it| it.flatten().collect())
        .unwrap_or_default()
    }

    pub fn par_groupe(&self, axe: &str, valeur: &str) -> Vec<Fragment> {
        let sql = format!(
            "SELECT r.fid FROM ({RETENU}) r JOIN fragments f ON f.id = r.fid JOIN pages p ON p.id = f.page_id
             WHERE r.valeur = ?2 ORDER BY COALESCE(p.ecrite_le, p.maj) DESC, f.ordre"
        );
        let ids = self.ids(&sql, &[&axe, &valeur]);
        self.charger(&ids)
    }

    pub fn chercher(&self, requete: &str) -> Vec<Fragment> {
        let mots: Vec<String> = requete
            .split_whitespace()
            .map(|m| m.replace('"', ""))
            .filter(|m| !m.is_empty())
            .map(|m| format!("\"{m}\"*"))
            .collect();
        if mots.is_empty() {
            return vec![];
        }
        let ids = self.ids(
            "SELECT rowid FROM fragments_fts WHERE fragments_fts MATCH ?1 ORDER BY rank LIMIT 60",
            &[&mots.join(" ")],
        );
        self.charger(&ids)
    }

    pub fn taches(&self) -> Vec<Tache> {
        let sql = format!(
            "SELECT t.id, t.fragment_id, COALESCE(t.titre, t.action), t.echeance, t.etat,
                    COALESCE(r.libelle, 'à classer'), t.rappel_id IS NOT NULL, t.liste,
                    COALESCE(p.ecrite_le, p.maj, t.maj) < CAST(strftime('%s', 'now') AS REAL) - 2592000 AS ancienne
             FROM taches t LEFT JOIN ({RETENU}) r ON r.fid = t.fragment_id
             LEFT JOIN fragments f ON f.id = t.fragment_id LEFT JOIN pages p ON p.id = f.page_id
             WHERE t.etat IN ('proposee', 'validee')
                OR (t.etat = 'faite' AND t.maj > CAST(strftime('%s', 'now') AS REAL) - 259200)
             ORDER BY ancienne, t.etat = 'faite', t.etat = 'proposee' DESC, t.echeance IS NULL, t.echeance,
                      t.fragment_id DESC, t.id"
        );
        let Ok(mut st) = self.cx.prepare(&sql) else {
            return vec![];
        };
        st.query_map(params!["dossier"], tache)
            .map(|it| it.flatten().collect())
            .unwrap_or_default()
    }

    /// Rendez-vous à enregistrer, puis ceux déjà au Calendrier et encore à venir.
    pub fn rdvs(&self) -> Vec<Rdv> {
        let sql = format!(
            "SELECT v.id, v.objet, v.date, v.heure, v.etat, v.calendrier, COALESCE(r.libelle, 'à classer'),
                    v.evenement_id IS NOT NULL
             FROM rdv v LEFT JOIN ({RETENU}) r ON r.fid = v.fragment_id
             WHERE v.etat = 'propose' OR (v.etat = 'valide' AND v.date >= date('now', 'localtime'))
             ORDER BY v.etat = 'propose' DESC, v.date, v.heure"
        );
        let Ok(mut st) = self.cx.prepare(&sql) else {
            return vec![];
        };
        st.query_map(params!["dossier"], rdv)
            .map(|it| it.flatten().collect())
            .unwrap_or_default()
    }

    fn charger(&self, ids: &[i64]) -> Vec<Fragment> {
        ids.iter().filter_map(|id| self.fragment(*id)).collect()
    }

    fn fragment(&self, id: i64) -> Option<Fragment> {
        let texte_lu = if self.edition() { "f.texte_lu" } else { "NULL" };
        let mut f = self
            .cx
            .query_row(
                &format!(
                    "SELECT f.id, f.texte, f.sujet, f.etat, p.image, d.source, d.nom, p.numero,
                            COALESCE(p.ecrite_le, p.maj), f.nature, p.id, {texte_lu}
                     FROM fragments f JOIN pages p ON p.id = f.page_id JOIN documents d ON d.id = p.document_id
                     WHERE f.id = ?1"
                ),
                params![id],
                |r| {
                    let source: String = r.get(5)?;
                    let quand: f64 = r.get::<_, Option<f64>>(8)?.unwrap_or(0.);
                    Ok(Fragment {
                        id: r.get(0)?,
                        texte: r.get(1)?,
                        texte_lu: r.get(11)?,
                        sujet: r.get(2)?,
                        etat: r.get(3)?,
                        nature: r.get::<_, Option<String>>(9)?.unwrap_or_default(),
                        image: r.get::<_, Option<String>>(4)?.map(PathBuf::from),
                        source: SOURCE_LIBELLE
                            .iter()
                            .find(|(k, _)| *k == source)
                            .map(|(_, v)| v.to_string())
                            .unwrap_or(source),
                        document: r.get(6)?,
                        numero: r.get(7)?,
                        page: r.get(10)?,
                        quand: date(quand),
                        dossier: vec![],
                        theme: vec![],
                        etiq_dossier: None,
                        etiq_theme: None,
                        taches: vec![],
                        rdvs: vec![],
                    })
                },
            )
            .ok()?;
        if let Ok(mut st) = self.cx.prepare(
            "SELECT axe, valeur, COALESCE(libelle, valeur), score, explication FROM propositions
             WHERE fragment_id = ?1 ORDER BY axe, rang",
        ) {
            let lignes = st.query_map(params![id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    Prop {
                        valeur: r.get(1)?,
                        libelle: r.get(2)?,
                        score: r.get(3)?,
                        pourquoi: pourquoi(r.get::<_, Option<String>>(4)?.as_deref()),
                    },
                ))
            });
            for (axe, p) in lignes.into_iter().flatten().flatten() {
                if axe == "dossier" { f.dossier.push(p) } else { f.theme.push(p) }
            }
        }
        if let Ok(mut st) = self.cx.prepare(
            "SELECT axe, valeur, COALESCE(libelle, valeur), origine FROM etiquettes WHERE fragment_id = ?1",
        ) {
            let lignes = st.query_map(params![id], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    Etiquette {
                        valeur: r.get(1)?,
                        libelle: r.get(2)?,
                        par_utilisateur: r.get::<_, String>(3)? == "utilisateur",
                    },
                ))
            });
            for (axe, e) in lignes.into_iter().flatten().flatten() {
                if axe == "dossier" { f.etiq_dossier = Some(e) } else { f.etiq_theme = Some(e) }
            }
        }
        if let Ok(mut st) = self.cx.prepare(
            "SELECT id, fragment_id, COALESCE(titre, action), echeance, etat, '', rappel_id IS NOT NULL, liste, 0
             FROM taches WHERE fragment_id = ?1 AND etat != 'rejetee' ORDER BY id",
        ) {
            f.taches = st
                .query_map(params![id], tache)
                .map(|it| it.flatten().collect())
                .unwrap_or_default();
        }
        if let Ok(mut st) = self.cx.prepare(
            "SELECT id, objet, date, heure, etat, calendrier, '', evenement_id IS NOT NULL
             FROM rdv WHERE fragment_id = ?1 AND etat != 'rejete' ORDER BY id",
        ) {
            f.rdvs = st
                .query_map(params![id], rdv)
                .map(|it| it.flatten().collect())
                .unwrap_or_default();
        }
        Some(f)
    }
}

fn tache(r: &Row) -> rusqlite::Result<Tache> {
    Ok(Tache {
        id: r.get(0)?,
        fragment: r.get(1)?,
        action: r.get(2)?,
        echeance: r.get(3)?,
        etat: r.get(4)?,
        dossier: r.get(5)?,
        rappel: r.get(6)?,
        liste: r.get(7)?,
        ancienne: r.get::<_, Option<bool>>(8)?.unwrap_or(false),
    })
}

fn rdv(r: &Row) -> rusqlite::Result<Rdv> {
    Ok(Rdv {
        id: r.get(0)?,
        objet: r.get(1)?,
        date: r.get(2)?,
        heure: r.get(3)?,
        etat: r.get(4)?,
        calendrier: r.get(5)?,
        dossier: r.get(6)?,
        au_calendrier: r.get(7)?,
    })
}

/// AAAA-MM-JJ rendu en JJ/MM/AAAA. Une autre forme reste telle quelle.
pub fn date_fr(iso: &str) -> String {
    match chrono::NaiveDate::parse_from_str(iso.get(..10).unwrap_or(iso), "%Y-%m-%d") {
        Ok(d) => d.format("%d/%m/%Y").to_string(),
        Err(_) => iso.to_string(),
    }
}

/// Date saisie (JJ/MM/AAAA, JJ/MM/AA, JJ/MM ou AAAA-MM-JJ) rendue en AAAA-MM-JJ.
/// Sans année, la prochaine occurrence est retenue.
pub fn date_iso(saisie: &str) -> Option<String> {
    use chrono::{Datelike, NaiveDate};
    let s = saisie.trim().replace(['.', '-', ' '], "/");
    let p: Vec<i64> = s.split('/').map(|x| x.parse().ok()).collect::<Option<_>>()?;
    let auj = Local::now().date_naive();
    let d = match p.as_slice() {
        [a, m, j] if *a > 999 => NaiveDate::from_ymd_opt(*a as i32, *m as u32, *j as u32)?,
        [j, m, a] => NaiveDate::from_ymd_opt(if *a < 100 { 2000 + *a } else { *a } as i32, *m as u32, *j as u32)?,
        [j, m] => {
            let d = NaiveDate::from_ymd_opt(auj.year(), *m as u32, *j as u32)?;
            if d < auj { NaiveDate::from_ymd_opt(auj.year() + 1, *m as u32, *j as u32)? } else { d }
        }
        _ => return None,
    };
    Some(d.format("%Y-%m-%d").to_string())
}

/// Heure saisie (14:30, 14h30, 14h, 14) rendue en HH:MM.
pub fn heure_iso(saisie: &str) -> Option<String> {
    let s = saisie.trim().to_lowercase().replace(' ', "").replace('h', ":");
    let (h, m) = s.split_once(':').unwrap_or((&s, ""));
    let h: u32 = h.parse().ok()?;
    let m: u32 = if m.is_empty() { 0 } else { m.parse().ok()? };
    (h < 24 && m < 60).then(|| format!("{h:02}:{m:02}"))
}

fn date(t: f64) -> String {
    if t <= 0. {
        return String::new();
    }
    Local
        .timestamp_opt(t as i64, 0)
        .single()
        .map(|d| d.format("%d/%m/%Y · %H h %M").to_string())
        .unwrap_or_default()
}

/// Explication lisible des signaux, du plus fort au plus faible.
fn pourquoi(json: Option<&str>) -> Vec<String> {
    let Some(v) = json.and_then(|j| serde_json::from_str::<serde_json::Value>(j).ok()) else {
        return vec![];
    };
    let Some(o) = v.as_object() else {
        return vec![];
    };
    let mut s: Vec<(String, f64)> = o
        .iter()
        .map(|(k, v)| (k.clone(), v.as_f64().unwrap_or(0.)))
        .filter(|(_, v)| *v > 0.)
        .collect();
    s.sort_by(|a, b| b.1.total_cmp(&a.1));
    s.into_iter()
        .map(|(k, _)| {
            match k.as_str() {
                "marque" => "numéro écrit",
                "moment" => "agenda",
                "lieu" => "lieu",
                "imprime" => "imprimé",
                "mots" => "mots du dossier",
                "rangement" => "rangement",
                "voisinage" => "page voisine",
                "alias" => "alias appris",
                "modele" => "lecture du modèle",
                "absence" => "aucun indice",
                "dossier" => "dossier retenu",
                autre => autre,
            }
            .to_string()
        })
        .collect()
}

/// Dossiers et thèmes connus du moteur.
pub fn referentiel() -> Result<(Vec<(String, String)>, Vec<(String, String)>), String> {
    let out = Command::new(binaire())
        .arg("referentiel")
        .output()
        .map_err(|e| format!("trifold introuvable : {e}"))?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).trim().to_string());
    }
    let v: serde_json::Value =
        serde_json::from_slice(&out.stdout).map_err(|e| format!("référentiel illisible : {e}"))?;
    let liste = |cle: &str, a: &str, b: &str| -> Vec<(String, String)> {
        v[cle]
            .as_array()
            .map(|l| {
                l.iter()
                    .map(|x| {
                        (
                            x[a].as_str().unwrap_or_default().to_string(),
                            x[b].as_str().unwrap_or_default().to_string(),
                        )
                    })
                    .collect()
            })
            .unwrap_or_default()
    };
    Ok((liste("dossiers", "code", "libelle"), liste("themes", "cle", "libelle")))
}

/// Un geste de l'utilisateur, passé au moteur (étiquette, validation, tâche, copie).
pub fn geste(args: &[String]) -> Result<(), String> {
    lancer(args).map(|_| ())
}

/// Un geste qui rend du JSON (fiche de rappel, fiche de rendez-vous, réglages).
pub fn lire(args: &[String]) -> Result<serde_json::Value, String> {
    serde_json::from_slice(&lancer(args)?).map_err(|e| format!("réponse du moteur illisible : {e}"))
}

/// Nouveau texte d'un fragment. Le texte passe par l'entrée standard, avec ses retours à la ligne.
pub fn texte(id: i64, texte: &str) -> Result<(), String> {
    let mut enfant = Command::new(binaire())
        .args(["texte", &id.to_string(), "-"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("trifold introuvable : {e}"))?;
    if let Some(mut entree) = enfant.stdin.take() {
        entree.write_all(texte.as_bytes()).map_err(|e| format!("texte non transmis : {e}"))?;
    }
    let out = enfant.wait_with_output().map_err(|e| format!("trifold interrompu : {e}"))?;
    fin(out).map(|_| ())
}

fn lancer(args: &[String]) -> Result<Vec<u8>, String> {
    let out = Command::new(binaire())
        .args(args)
        .output()
        .map_err(|e| format!("trifold introuvable : {e}"))?;
    fin(out)
}

fn fin(out: std::process::Output) -> Result<Vec<u8>, String> {
    if out.status.success() {
        Ok(out.stdout)
    } else {
        let e = String::from_utf8_lossy(&out.stderr);
        Err(e.lines().last().unwrap_or("échec du geste").trim().to_string())
    }
}

/// Lieu attaché à un thème ou à un dossier.
#[derive(Clone, Default)]
pub struct Position {
    pub adresse: String,
    pub rayon_km: f64,
}

/// Un thème de classement, entièrement réglable.
#[derive(Clone, Default)]
pub struct ThemeReg {
    pub cle: String,
    pub nom: String,
    pub description: String,
    pub mots: String,
    pub liste: String,
    pub calendrier: String,
    pub position: Option<Position>,
    pub dossiers: i64,
}

/// Un dossier, créé dans l'app ou tiré d'une racine du Finder.
#[derive(Clone, Default)]
pub struct DossierReg {
    pub code: String,
    pub nom: String,
    pub theme: String,
    pub mots: String,
    pub position: Option<Position>,
    pub finder: bool,
    pub chemin: String,
}

/// Une racine de dossiers du Finder, rattachée à un thème.
#[derive(Clone, Default)]
pub struct Racine {
    pub chemin: String,
    pub theme: String,
    pub existe: bool,
    pub dossiers: i64,
}

/// Un dossier scruté par le moteur.
#[derive(Clone, Default)]
pub struct Source {
    pub chemin: String,
    pub nature: String,
    pub existe: bool,
    pub fichiers: i64,
}

/// Tous les réglages, tels que le moteur les rend (`trifold reglages`).
#[derive(Clone, Default)]
pub struct Reglages {
    pub themes: Vec<ThemeReg>,
    pub dossiers: Vec<DossierReg>,
    pub racines: Vec<Racine>,
    pub sources: Vec<Source>,
    pub connaissances: String,
    pub connaissances_actives: bool,
    pub moteur: String,
    pub moteur_effectif: String,
    pub ia_locale: bool,
    pub claude_installe: bool,
    pub modele: String,
    pub profil: String,
    pub seuil: f64,
    pub apple_intelligence: String,
    pub liste_repli: String,
    pub priorite: i64,
    pub duree_rdv: i64,
    pub apparence: String,
    pub fond_actif: bool,
    pub fond_minutes: i64,
    pub donnees: String,
}

fn chaine(x: &serde_json::Value) -> String {
    match x {
        serde_json::Value::String(s) => s.clone(),
        serde_json::Value::Number(n) => n.to_string(),
        _ => String::new(),
    }
}

fn mots(x: &serde_json::Value) -> String {
    x.as_array()
        .map(|l| l.iter().map(chaine).collect::<Vec<_>>().join(", "))
        .unwrap_or_else(|| chaine(x))
}

fn position(x: &serde_json::Value) -> Option<Position> {
    x.as_object()?;
    Some(Position {
        adresse: chaine(&x["adresse"]),
        rayon_km: x["rayon_km"].as_f64().unwrap_or(1.0),
    })
}

fn liste<T>(v: &serde_json::Value, f: impl Fn(&serde_json::Value) -> T) -> Vec<T> {
    v.as_array().map(|l| l.iter().map(f).collect()).unwrap_or_default()
}

pub fn analyser_reglages(v: &serde_json::Value) -> Reglages {
    Reglages {
        themes: liste(&v["themes"], |t| ThemeReg {
            cle: chaine(&t["cle"]),
            nom: chaine(&t["nom"]),
            description: chaine(&t["description"]),
            mots: mots(&t["mots"]),
            liste: chaine(&t["liste"]),
            calendrier: chaine(&t["calendrier"]),
            position: position(&t["position"]),
            dossiers: t["dossiers"].as_i64().unwrap_or(0),
        }),
        dossiers: liste(&v["dossiers"], |d| DossierReg {
            code: chaine(&d["code"]),
            nom: chaine(&d["nom"]),
            theme: chaine(&d["theme"]),
            mots: mots(&d["mots"]),
            position: position(&d["position"]),
            finder: d["origine"].as_str() == Some("finder"),
            chemin: chaine(&d["chemin"]),
        }),
        racines: liste(&v["racines"], |r| Racine {
            chemin: chaine(&r["chemin"]),
            theme: chaine(&r["theme"]),
            existe: r["existe"].as_bool().unwrap_or(false),
            dossiers: r["dossiers"].as_i64().unwrap_or(0),
        }),
        sources: liste(&v["sources"], |s| Source {
            chemin: chaine(&s["chemin"]),
            nature: chaine(&s["nature"]),
            existe: s["existe"].as_bool().unwrap_or(false),
            fichiers: s["fichiers"].as_i64().unwrap_or(0),
        }),
        connaissances: chaine(&v["connaissances"]["dossier"]),
        connaissances_actives: v["connaissances"]["actif"].as_bool().unwrap_or(true),
        moteur: chaine(&v["lecture"]["moteur"]),
        moteur_effectif: chaine(&v["lecture"]["moteur_effectif"]),
        ia_locale: v["lecture"]["ia_locale"].as_bool().unwrap_or(false),
        claude_installe: v["lecture"]["claude_installe"].as_bool().unwrap_or(false),
        modele: chaine(&v["lecture"]["modele"]),
        profil: chaine(&v["lecture"]["profil"]),
        seuil: v["lecture"]["seuil"].as_f64().unwrap_or(0.85),
        apple_intelligence: chaine(&v["lecture"]["apple_intelligence"]),
        liste_repli: chaine(&v["rappels"]["liste_repli"]),
        priorite: v["rappels"]["priorite"].as_i64().unwrap_or(0),
        duree_rdv: v["calendrier"]["duree_min"].as_i64().unwrap_or(60),
        apparence: chaine(&v["apparence"]),
        fond_actif: v["fond"]["actif"].as_bool().unwrap_or(false),
        fond_minutes: v["fond"]["minutes"].as_i64().unwrap_or(30),
        donnees: chaine(&v["donnees"]),
    }
}

/// Lance une commande de réglage (ou `reglages` seul) et rend l'état complet.
pub fn reglages(args: &[String]) -> Result<Reglages, String> {
    lire(args).map(|v| analyser_reglages(&v))
}

/// Listes de Rappels et calendriers disponibles, pour les choix des thèmes.
pub fn listes() -> Result<(Vec<String>, Vec<String>), String> {
    let v = lire(&["listes".to_string()])?;
    Ok((liste(&v["listes"], chaine), liste(&v["calendriers"], chaine)))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Base en mémoire au schéma du moteur, lu dans `db.py`. Un type faux dans `Fragment` casse ce test.
    fn base(colonnes: &[&str]) -> Base {
        let source = include_str!("../../moteur/trifold/db.py");
        let debut = source.find("SCHEMA = \"\"\"").expect("schéma du moteur") + 12;
        let fin = debut + source[debut..].find("\"\"\"").expect("fin du schéma");
        let cx = Connection::open_in_memory().unwrap();
        cx.execute_batch(&source[debut..fin]).unwrap();
        for colonne in colonnes {
            cx.execute_batch(&format!("ALTER TABLE {colonne}")).unwrap();
        }
        cx.execute_batch(
            "INSERT INTO documents(id, source, nom, maj) VALUES ('scan:abc', 'scan', 'Carnet', 1);
             INSERT INTO pages(id, document_id, numero, etat, maj) VALUES ('scan:abc:3', 'scan:abc', 3, 'lue', 1);
             INSERT INTO fragments(page_id, ordre, texte, sujet, etat, maj)
             VALUES ('scan:abc:3', 0, 'Appeler la banque [?]', 'Banque', 'a_trier', 1);",
        )
        .unwrap();
        Base { cx, edition: Cell::new(false) }
    }

    const MOTEUR_0_3_0: [&str; 3] = [
        "fragments ADD COLUMN nature TEXT NOT NULL DEFAULT 'information'",
        "taches ADD COLUMN titre TEXT",
        "taches ADD COLUMN liste TEXT",
    ];

    #[test]
    fn fragment_lu_sur_le_schema_du_moteur() {
        let mut colonnes = MOTEUR_0_3_0.to_vec();
        colonnes.push("fragments ADD COLUMN texte_lu TEXT");
        let b = base(&colonnes);
        b.cx.execute("UPDATE fragments SET texte_lu = 'Appeler la banque', texte = 'Appeler la banque demain'", [])
            .unwrap();
        assert!(b.edition());
        let f = b.a_trier();
        assert_eq!(f.len(), 1);
        assert_eq!(f[0].page, "scan:abc:3");
        assert_eq!(f[0].source, "scan");
        assert_eq!(f[0].texte, "Appeler la banque demain");
        assert_eq!(f[0].texte_lu.as_deref(), Some("Appeler la banque"));
    }

    #[test]
    fn fragment_lu_sur_un_moteur_sans_edition() {
        let b = base(&MOTEUR_0_3_0);
        assert!(!b.edition());
        let f = b.a_trier();
        assert_eq!(f.len(), 1);
        assert_eq!(f[0].texte_lu, None);
    }
}
