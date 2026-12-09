//! Trifold : boîte à trier des notes manuscrites. Trois vues (Trier, Notes, À faire),
//! recherche ⌘F, palette ⌘K, réglages complets ⌘, (IA locale ou Claude, sources, thèmes).

mod donnees;
mod input;
mod theme;
mod zone_texte;

use std::path::PathBuf;
use std::time::{Duration, Instant};

use donnees::{Base, Compteurs, Fragment, Groupe, Position, Prop, Rdv, Reglages, Tache};
use gpui::{
    AnyElement, App, Application, Bounds, ClickEvent, ClipboardItem, Context, Div, Entity, FocusHandle,
    Focusable, FontWeight, HighlightStyle, KeyBinding, KeyDownEvent, ObjectFit, SharedString, StyledText,
    Window, WindowBounds, WindowOptions, actions, div, img, prelude::*, px, rgb, size,
};
use input::{InputEvent, TextInput};
use zone_texte::{ZoneEvent, ZoneTexte};

actions!(trifold, [Quitter, OuvrirReglages, AjouterSource, AjouterRacine]);

const LETTRES_DOSSIER: [&str; 3] = ["a", "z", "e"];
const LETTRES_THEME: [&str; 3] = ["q", "s", "d"];
const VIE_TOAST: Duration = Duration::from_secs(4);
const RAFRAICHIR: Duration = Duration::from_secs(20);
/// Priorités de Rappels (aucune, basse, moyenne, haute), dans l'ordre des touches 0 à 3.
const PRIORITES: [(i64, &str); 4] = [(0, "aucune"), (9, "basse"), (5, "moyenne"), (1, "haute")];
const CHAMPS_RAPPEL: [&str; 2] = ["Titre", "Échéance"];
const CHAMPS_RDV: [&str; 5] = ["Titre", "Date", "Heure", "Durée (min)", "Lieu"];

#[derive(Clone, Copy, PartialEq)]
enum Vue {
    ATrier,
    Dossiers,
    Themes,
    AFaire,
    Recherche,
    Reglages,
}

impl Vue {
    /// Les trois onglets, ⌘1 à ⌘3. Recherche (⌘F) et Réglages (⌘,) n'ont pas d'onglet.
    const ONGLETS: [Vue; 3] = [Vue::ATrier, Vue::Dossiers, Vue::AFaire];
    fn nom(self) -> &'static str {
        match self {
            Vue::ATrier => "Trier",
            Vue::Dossiers => "Notes par dossier",
            Vue::Themes => "Notes par thème",
            Vue::AFaire => "À faire",
            Vue::Recherche => "Recherche",
            Vue::Reglages => "Réglages",
        }
    }
    fn onglet(self) -> &'static str {
        match self {
            Vue::Dossiers | Vue::Themes => "Notes",
            v => v.nom(),
        }
    }
    fn notes(self) -> bool {
        matches!(self, Vue::Dossiers | Vue::Themes)
    }
    fn axe(self) -> &'static str {
        if self == Vue::Themes { "theme" } else { "dossier" }
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Genre {
    Rappel,
    Rdv,
}

/// Fiche réglée par l'utilisateur avant la création du rappel ou du rendez-vous.
/// `actif` parcourt les champs de texte, puis la liste (ou le calendrier), puis la priorité.
struct Fiche {
    genre: Genre,
    id: i64,
    contexte: String,
    choix: Vec<String>,
    choix_sel: usize,
    priorite: usize,
    actif: usize,
}

impl Fiche {
    fn libelles(&self) -> &'static [&'static str] {
        if self.genre == Genre::Rappel { &CHAMPS_RAPPEL } else { &CHAMPS_RDV }
    }
    fn positions(&self) -> usize {
        self.libelles().len() + if self.genre == Genre::Rappel { 2 } else { 1 }
    }
}

struct Toast {
    texte: String,
    erreur: bool,
    fin: Instant,
}

/// Texte d'un fragment en cours de modification.
struct EditionTexte {
    id: i64,
    /// Texte à l'ouverture, pour savoir si le texte a changé.
    origine: String,
    /// Un premier Échap a déjà prévenu que le texte a changé.
    alerte: bool,
}

/// Saisie en cours dans les réglages. La valeur tapée se place entre `args` et `suite`.
#[derive(Clone)]
struct Edition {
    titre: String,
    args: Vec<String>,
    suite: Vec<String>,
    puis_theme: bool,
}

/// Choix d'un thème attendu après un autre geste.
#[derive(Clone)]
enum Attente {
    Racine(String),
    NouveauDossier(String),
    ThemeDossier(String),
}

/// Choix d'une liste de Rappels ou d'un calendrier.
#[derive(Clone)]
enum ChoixListe {
    Liste(String),
    Calendrier(String),
    Repli,
}

/// Ce que demande le sélecteur du Finder.
#[derive(Clone, Copy)]
enum But {
    Source,
    Racine,
    Connaissances,
}

/// Geste déclenché par un clic dans les réglages.
#[derive(Clone)]
enum Act {
    Regler(Vec<String>, String),
    Editer(Edition, String),
    Finder(But),
    Theme(Attente),
    Liste(ChoixListe),
    Confirmer(String, Vec<String>),
    Scruter,
}

struct Trifold {
    focus: FocusHandle,
    vue: Vue,
    base: Result<Base, String>,
    compte: Compteurs,
    fragments: Vec<Fragment>,
    sel: usize,
    groupes: Vec<Groupe>,
    groupe_sel: usize,
    taches: Vec<Tache>,
    rdvs: Vec<Rdv>,
    tache_sel: usize,
    /// Tâches de plus de 30 jours dépliées, et leur nombre.
    anciennes: bool,
    n_anciennes: usize,
    fiche: Option<Fiche>,
    champs: Vec<Entity<TextInput>>,
    reglages: Option<Reglages>,
    saisie: Option<Edition>,
    champ_reglage: Entity<TextInput>,
    attente: Option<Attente>,
    choix_liste: Option<ChoixListe>,
    confirmer: Option<(String, Vec<String>)>,
    listes_dispo: (Vec<String>, Vec<String>),
    recherche: Entity<TextInput>,
    palette: Option<usize>,
    champ_palette: Entity<TextInput>,
    dossiers_ref: Vec<(String, String)>,
    themes_ref: Vec<(String, String)>,
    toast: Option<Toast>,
    occupe: bool,
    focus_voulu: Option<FocusHandle>,
    requete: String,
    scrutation: bool,
    edition: Option<EditionTexte>,
    zone: Entity<ZoneTexte>,
}

type Ctx<'a> = Context<'a, Trifold>;

impl Trifold {
    fn new(window: &mut Window, cx: &mut Ctx) -> Self {
        let recherche = cx.new(|cx| TextInput::new("Chercher dans toutes les transcriptions…", cx));
        let champ_palette = cx.new(|cx| TextInput::new("Dossier ou thème… (nom, code, mot)", cx));
        cx.subscribe_in(&recherche, window, |this: &mut Self, champ, ev: &InputEvent, _, cx| {
            match ev {
                InputEvent::Changed => {
                    this.requete = champ.read(cx).content().to_string();
                    this.recharger_liste()
                }
                InputEvent::Submit | InputEvent::Down | InputEvent::Cancel => {
                    this.focus_voulu = Some(this.focus.clone())
                }
                _ => {}
            }
            cx.notify();
        })
        .detach();
        cx.subscribe_in(&champ_palette, window, |this: &mut Self, _, ev: &InputEvent, _, cx| {
            match ev {
                InputEvent::Changed => this.palette = Some(0),
                InputEvent::Down => this.palette_bouger(1),
                InputEvent::Up => this.palette_bouger(-1),
                InputEvent::Submit => this.palette_valider(cx),
                InputEvent::Cancel => this.fermer_palette(),
                _ => {}
            }
            cx.notify();
        })
        .detach();

        let zone = cx.new(ZoneTexte::new);
        cx.subscribe_in(&zone, window, |this: &mut Self, _, ev: &ZoneEvent, _, cx| {
            match ev {
                ZoneEvent::Enregistrer => this.edition_enregistrer(cx),
                ZoneEvent::Abandonner => this.edition_abandonner(cx),
                ZoneEvent::Change => {
                    if let Some(e) = this.edition.as_mut() {
                        e.alerte = false;
                    }
                }
            }
            cx.notify();
        })
        .detach();

        let champ_reglage = cx.new(|cx| {
            let mut c = TextInput::new("", cx);
            c.set_style(14., false);
            c
        });
        cx.subscribe_in(&champ_reglage, window, |this: &mut Self, _, ev: &InputEvent, _, cx| {
            match ev {
                InputEvent::Submit => this.edition_valider(cx),
                InputEvent::Cancel => this.edition_fermer(),
                _ => {}
            }
            cx.notify();
        })
        .detach();

        let champs: Vec<Entity<TextInput>> = (0..CHAMPS_RDV.len())
            .map(|_| {
                let c = cx.new(|cx| {
                    let mut c = TextInput::new("", cx);
                    c.set_style(14., false);
                    c
                });
                cx.subscribe_in(&c, window, |this: &mut Self, _, ev: &InputEvent, _, cx| {
                    match ev {
                        InputEvent::Submit => this.fiche_creer(cx),
                        InputEvent::Cancel => this.fiche_fermer(),
                        InputEvent::Down => this.fiche_bouger(1, cx),
                        InputEvent::Up => this.fiche_bouger(-1, cx),
                        _ => {}
                    }
                    cx.notify();
                })
                .detach();
                c
            })
            .collect();

        let mut s = Trifold {
            focus: cx.focus_handle(),
            vue: Vue::ATrier,
            base: Base::ouvrir(),
            compte: Compteurs::default(),
            fragments: vec![],
            sel: 0,
            groupes: vec![],
            groupe_sel: 0,
            taches: vec![],
            rdvs: vec![],
            tache_sel: 0,
            anciennes: false,
            n_anciennes: 0,
            fiche: None,
            champs,
            reglages: None,
            saisie: None,
            champ_reglage,
            attente: None,
            choix_liste: None,
            confirmer: None,
            listes_dispo: (vec![], vec![]),
            recherche,
            palette: None,
            champ_palette,
            dossiers_ref: vec![],
            themes_ref: vec![],
            toast: None,
            occupe: false,
            focus_voulu: None,
            requete: String::new(),
            scrutation: false,
            edition: None,
            zone,
        };
        s.recharger();
        s.charger_reglages(vec!["reglages".into()], None, cx);
        s.charger_listes(cx);
        s.charger_referentiel(cx);

        cx.spawn(async move |this, cx| {
            loop {
                cx.background_executor().timer(Duration::from_millis(500)).await;
                if this.update(cx, |s, cx| s.tic(cx)).is_err() {
                    break;
                }
            }
        })
        .detach();

        if let Ok(pas) = std::env::var("TRIFOLD_RECETTE") {
            cx.spawn(async move |this, cx| {
                for etape in pas.split(',') {
                    cx.background_executor().timer(Duration::from_millis(1800)).await;
                    let etape = etape.trim().to_string();
                    if this.update(cx, |s, cx| s.recette(&etape, cx)).is_err() {
                        break;
                    }
                }
            })
            .detach();
        }
        s
    }

    // ---- Données -------------------------------------------------------

    fn charger_referentiel(&mut self, cx: &mut Ctx) {
        cx.spawn(async move |this, cx| {
            let r = cx.background_executor().spawn(async { donnees::referentiel() }).await;
            this.update(cx, |s, cx| {
                match r {
                    Ok((d, t)) => {
                        s.dossiers_ref = d;
                        s.themes_ref = t;
                    }
                    Err(e) => s.dire(format!("Référentiel indisponible : {e}"), true),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
    }

    fn recharger(&mut self) {
        if self.base.is_err() {
            self.base = Base::ouvrir();
        }
        if let Ok(b) = &self.base {
            self.compte = b.compteurs();
            self.groupes = if self.vue.notes() { b.groupes(self.vue.axe()) } else { vec![] };
            let mut taches = b.taches();
            self.n_anciennes = taches.iter().filter(|t| t.ancienne).count();
            if !self.anciennes {
                taches.retain(|t| !t.ancienne);
            }
            self.taches = taches;
            self.rdvs = b.rdvs();
        }
        self.groupe_sel = self.groupe_sel.min(self.groupes.len().saturating_sub(1));
        self.tache_sel = self.tache_sel.min((self.taches.len() + self.rdvs.len()).saturating_sub(1));
        self.recharger_liste();
    }

    fn recharger_liste(&mut self) {
        let Ok(b) = &self.base else {
            self.fragments.clear();
            return;
        };
        let garde = self.fragments.get(self.sel).map(|f| f.id);
        self.fragments = match self.vue {
            Vue::ATrier => b.a_trier(),
            Vue::Dossiers | Vue::Themes => match self.groupes.get(self.groupe_sel) {
                Some(g) => b.par_groupe(self.vue.axe(), &g.valeur),
                None => vec![],
            },
            Vue::Recherche => {
                b.chercher(&self.requete)
            }
            Vue::AFaire | Vue::Reglages => vec![],
        };
        // Garde la sélection sur le même fragment s'il est encore là, sinon sur la même place.
        if let Some(i) = garde.and_then(|id| self.fragments.iter().position(|f| f.id == id)) {
            self.sel = i;
        }
        self.sel = self.sel.min(self.fragments.len().saturating_sub(1));
    }

    fn tic(&mut self, cx: &mut Ctx) {
        if self.focus_voulu.is_some() {
            cx.notify();
        }
        if self.toast.as_ref().is_some_and(|t| Instant::now() > t.fin) {
            self.toast = None;
            cx.notify();
        }
        static mut DERNIER: Option<Instant> = None;
        // Rafraîchissement discret : le LaunchAgent alimente la base toutes les 30 minutes.
        let maintenant = Instant::now();
        let du = unsafe { DERNIER };
        if du.is_none_or(|d| maintenant.duration_since(d) > RAFRAICHIR) {
            unsafe { DERNIER = Some(maintenant) };
            if !self.occupe && self.palette.is_none() && self.fiche.is_none() && self.edition.is_none() {
                self.recharger();
                cx.notify();
            }
        }
    }

    fn dire(&mut self, texte: impl Into<String>, erreur: bool) {
        self.toast = Some(Toast { texte: texte.into(), erreur, fin: Instant::now() + VIE_TOAST });
    }

    fn courant(&self) -> Option<&Fragment> {
        if matches!(self.vue, Vue::AFaire | Vue::Reglages) {
            return None;
        }
        self.fragments.get(self.sel)
    }

    /// Lance un geste dans le moteur, hors du fil d'interface, puis recharge.
    fn geste(&mut self, args: Vec<String>, message: String, cx: &mut Ctx) {
        if self.occupe {
            return;
        }
        self.occupe = true;
        cx.spawn(async move |this, cx| {
            let r = cx.background_executor().spawn(async move { donnees::geste(&args) }).await;
            this.update(cx, |s, cx| {
                s.occupe = false;
                match r {
                    Ok(()) => s.dire(message, false),
                    Err(e) => s.dire(e, true),
                }
                s.recharger();
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    // ---- Texte d'un fragment (plan 1447) -----------------------------------

    /// Vrai pendant une édition, avec un rappel des deux sorties possibles.
    fn edition_en_cours(&mut self) -> bool {
        if self.edition.is_some() {
            self.dire("Édition en cours · ⌘⏎ enregistre, Échap abandonne", false);
        }
        self.edition.is_some()
    }

    /// M ou double-clic : la zone de texte prend la place de la transcription.
    fn ouvrir_edition(&mut self, cx: &mut Ctx) {
        if self.edition.is_some() || self.occupe {
            return;
        }
        let Some(f) = self.courant() else { return };
        let (id, texte) = (f.id, f.texte.clone());
        if !self.base.as_ref().is_ok_and(|b| b.edition()) {
            return self.dire("Moteur trop ancien pour modifier le texte. Relancer outils/installer.sh.", true);
        }
        self.zone.update(cx, |z, _| z.ouvrir(&texte));
        let origine = self.zone.read(cx).contenu().to_string();
        self.edition = Some(EditionTexte { id, origine, alerte: false });
        cx.notify();
    }

    fn fermer_edition(&mut self) {
        self.edition = None;
        self.focus_voulu = Some(self.focus.clone());
    }

    /// ⌘⏎ : le texte part au moteur. La zone reste ouverte jusqu'à sa réponse.
    fn edition_enregistrer(&mut self, cx: &mut Ctx) {
        let Some(e) = &self.edition else { return };
        if self.occupe {
            return;
        }
        let id = e.id;
        let texte = self.zone.read(cx).contenu().to_string();
        if texte.trim().is_empty() {
            return self.dire("Texte vide. Échap abandonne, le fragment garde son texte.", true);
        }
        if texte == e.origine {
            return self.fermer_edition();
        }
        self.occupe = true;
        cx.spawn(async move |this, cx| {
            let r = cx.background_executor().spawn(async move { donnees::texte(id, &texte) }).await;
            this.update(cx, |s, cx| {
                s.occupe = false;
                match r {
                    Ok(()) => {
                        s.fermer_edition();
                        s.dire("Texte enregistré", false);
                        s.recharger();
                    }
                    Err(e) => s.dire(e, true),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    /// Échap : un texte changé demande un second Échap.
    fn edition_abandonner(&mut self, cx: &mut Ctx) {
        if self.occupe {
            return;
        }
        let Some(e) = self.edition.as_mut() else { return };
        if !e.alerte && self.zone.read(cx).contenu() != e.origine {
            e.alerte = true;
            return self.dire("Texte changé · Échap encore une fois pour l'abandonner, ⌘⏎ pour l'enregistrer", true);
        }
        self.fermer_edition();
    }

    /// ⇧M : rend la lecture d'origine au fragment.
    fn retablir_texte(&mut self, cx: &mut Ctx) {
        let Some(f) = self.courant() else { return };
        if f.texte_lu.is_none() {
            return self.dire("Ce texte est déjà la lecture d'origine", false);
        }
        let args = vec!["texte".into(), f.id.to_string(), "--retablit".into()];
        self.geste(args, "Lecture d'origine rendue".into(), cx);
    }

    fn valider(&mut self, cx: &mut Ctx) {
        let Some(f) = self.courant() else { return };
        let msg = format!("Validé · {}", f.retenu("dossier").unwrap_or_default());
        self.geste(vec!["valide".into(), f.id.to_string()], msg, cx);
    }

    fn etiqueter(&mut self, axe: &str, valeur: String, libelle: String, cx: &mut Ctx) {
        let Some(f) = self.courant() else { return };
        let args = vec!["etiquette".into(), f.id.to_string(), axe.into(), valeur];
        self.geste(args, format!("Classé · {libelle}"), cx);
    }

    fn choisir(&mut self, axe: &str, i: usize, cx: &mut Ctx) {
        let Some(f) = self.courant() else { return };
        let props = if axe == "dossier" { &f.dossier } else { &f.theme };
        if let Some(p) = props.get(i) {
            let (v, l) = (p.valeur.clone(), p.libelle.clone());
            self.etiqueter(axe, v, l, cx);
        }
    }

    /// ⇧⏎ dans Trier : valide d'un geste tous les fragments à trier de la même page.
    fn valider_page(&mut self, cx: &mut Ctx) {
        let Some(f) = self.courant() else { return };
        let page = f.page.clone();
        let ids: Vec<String> = self.fragments.iter().filter(|g| g.page == page).map(|g| g.id.to_string()).collect();
        let msg = format!("Page validée · {}", pluriel(ids.len(), "fragment"));
        self.geste([vec!["valide".to_string()], ids].concat(), msg, cx);
    }

    /// ⇧⏎ et ⇧⌫ dans À faire : retient ou écarte toutes les tâches proposées du même fragment.
    fn taches_rafale(&mut self, etat: &str, cx: &mut Ctx) {
        let Some(frag) = self.taches.get(self.tache_sel).map(|t| t.fragment) else { return };
        let ids: Vec<String> = self
            .taches
            .iter()
            .filter(|t| t.fragment == frag && t.etat == "proposee")
            .map(|t| t.id.to_string())
            .collect();
        let Some((premier, autres)) = ids.split_first() else {
            return self.dire("Aucune tâche proposée sur ce fragment", false);
        };
        let verbe = if etat == "validee" { "retenue" } else { "écartée" };
        let msg = format!("{} {verbe}{}", pluriel(ids.len(), "tâche"), if ids.len() > 1 { "s" } else { "" });
        let args = [vec!["tache".to_string(), premier.clone(), etat.to_string()], autres.to_vec()].concat();
        self.geste(args, msg, cx);
    }

    fn basculer_anciennes(&mut self) {
        self.anciennes = !self.anciennes;
        self.recharger();
    }

    fn taches_du_fragment(&mut self, cx: &mut Ctx) {
        let Some(f) = self.courant() else { return };
        let Some(t) = f.taches.iter().find(|t| t.etat == "proposee") else {
            self.dire("Aucune tâche proposée sur ce fragment", false);
            return;
        };
        let msg = format!("Tâche retenue · {}", t.action);
        self.geste(vec!["tache".into(), t.id.to_string(), "validee".into()], msg, cx);
    }

    fn rdv_sel(&self) -> Option<&Rdv> {
        self.tache_sel.checked_sub(self.taches.len()).and_then(|i| self.rdvs.get(i))
    }

    fn tache_etat(&mut self, etat: &str, cx: &mut Ctx) {
        if let Some(r) = self.rdv_sel() {
            let (id, objet, pris) = (r.id, r.objet.clone(), r.au_calendrier);
            match etat {
                "validee" => self.rdv_courant(cx),
                "rejetee" if !pris => {
                    self.geste(vec!["rdv".into(), id.to_string(), "--rejette".into()], format!("Écarté · {objet}"), cx)
                }
                "rejetee" => self.dire("Déjà au Calendrier, à retirer dans Calendrier", true),
                _ => {}
            }
            return;
        }
        let Some(t) = self.taches.get(self.tache_sel) else { return };
        let msg = format!(
            "{} · {}",
            match etat {
                "validee" => "Retenue",
                "faite" => "Faite",
                _ => "Écartée",
            },
            t.action
        );
        self.geste(vec!["tache".into(), t.id.to_string(), etat.into()], msg, cx);
    }

    fn changer_vue(&mut self, v: Vue, window: &mut Window, cx: &mut Ctx) {
        if self.edition_en_cours() {
            return cx.notify();
        }
        if self.vue != v {
            self.vue = v;
            self.sel = 0;
            self.groupe_sel = 0;
            self.recharger();
        }
        if v == Vue::Recherche {
            window.focus(&self.recherche.focus_handle(cx));
        } else {
            window.focus(&self.focus);
        }
        cx.notify();
    }

    fn bouger(&mut self, d: isize) {
        let (i, n) = match self.vue {
            Vue::AFaire => (&mut self.tache_sel, self.taches.len() + self.rdvs.len()),
            _ => (&mut self.sel, self.fragments.len()),
        };
        if n > 0 {
            *i = (*i as isize + d).clamp(0, n as isize - 1) as usize;
        }
    }

    fn bouger_groupe(&mut self, d: isize) {
        let n = self.groupes.len();
        if n > 0 {
            self.groupe_sel = (self.groupe_sel as isize + d).clamp(0, n as isize - 1) as usize;
            self.sel = 0;
            self.recharger_liste();
        }
    }

    // ---- Fiches de rappel et de rendez-vous ----------------------------------

    /// R : la tâche sélectionnée (À faire) ou la première tâche sans rappel du fragment.
    fn rappel_courant(&mut self, cx: &mut Ctx) {
        let t = if self.vue == Vue::AFaire {
            self.taches.get(self.tache_sel)
        } else {
            self.courant().and_then(|f| f.taches.iter().find(|t| !t.rappel && t.etat != "faite"))
        };
        match t.map(|t| (t.id, t.rappel, t.etat == "faite")) {
            None => self.dire("Aucune tâche sans rappel ici", false),
            Some((_, true, _)) => self.dire("Cette tâche a déjà son rappel", false),
            Some((_, _, true)) => self.dire("Tâche déjà faite", false),
            Some((id, _, _)) => self.ouvrir_fiche(Genre::Rappel, id, cx),
        }
    }

    /// V : le rendez-vous sélectionné (À faire) ou le premier du fragment qui n'est pas au Calendrier.
    fn rdv_courant(&mut self, cx: &mut Ctx) {
        let r = if self.vue == Vue::AFaire {
            self.rdv_sel()
        } else {
            self.courant().and_then(|f| f.rdvs.iter().find(|r| !r.au_calendrier))
        };
        match r.map(|r| (r.id, r.au_calendrier)) {
            None => self.dire("Aucun rendez-vous à enregistrer ici", false),
            Some((_, true)) => self.dire("Ce rendez-vous est déjà au Calendrier", false),
            Some((id, _)) => self.ouvrir_fiche(Genre::Rdv, id, cx),
        }
    }

    /// Demande la fiche pré-remplie au moteur, puis l'ouvre.
    fn ouvrir_fiche(&mut self, genre: Genre, id: i64, cx: &mut Ctx) {
        if self.occupe || self.fiche.is_some() {
            return;
        }
        self.occupe = true;
        let cmd = if genre == Genre::Rappel { "rappel" } else { "rdv" };
        let args = vec![cmd.to_string(), id.to_string()];
        cx.spawn(async move |this, cx| {
            let r = cx.background_executor().spawn(async move { donnees::lire(&args) }).await;
            this.update(cx, |s, cx| {
                s.occupe = false;
                match r {
                    Ok(v) => s.remplir_fiche(genre, id, &v, cx),
                    Err(e) => s.dire(e, true),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    fn remplir_fiche(&mut self, genre: Genre, id: i64, v: &serde_json::Value, cx: &mut Ctx) {
        let texte = |cle: &str| v[cle].as_str().unwrap_or_default().to_string();
        let liste = |cle: &str| -> Vec<String> {
            v[cle].as_array().map(|l| l.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default()
        };
        let (valeurs, mut choix, retenu) = if genre == Genre::Rappel {
            (vec![texte("titre"), donnees::date_fr(&texte("echeance"))], liste("listes"), texte("liste"))
        } else {
            let duree = v["duree"].as_i64().unwrap_or(60).to_string();
            (
                vec![texte("titre"), donnees::date_fr(&texte("date")), texte("heure"), duree, texte("lieu")],
                liste("calendriers"),
                texte("calendrier"),
            )
        };
        if !retenu.is_empty() && !choix.contains(&retenu) {
            choix.insert(0, retenu.clone());
        }
        for (c, val) in self.champs.iter().zip(&valeurs) {
            c.update(cx, |c, _| c.set_content(val));
        }
        let priorite = PRIORITES.iter().position(|(p, _)| *p == v["priorite"].as_i64().unwrap_or(0)).unwrap_or(0);
        self.fiche = Some(Fiche {
            genre,
            id,
            contexte: texte("dossier"),
            choix_sel: choix.iter().position(|c| *c == retenu).unwrap_or(0),
            choix,
            priorite,
            actif: 0,
        });
        self.fiche_focus(cx);
    }

    fn fiche_focus(&mut self, cx: &mut Ctx) {
        let Some(f) = &self.fiche else { return };
        self.focus_voulu = Some(match self.champs.get(f.actif).filter(|_| f.actif < f.libelles().len()) {
            Some(c) => c.focus_handle(cx),
            None => self.focus.clone(),
        });
    }

    fn fiche_bouger(&mut self, d: isize, cx: &mut Ctx) {
        if let Some(f) = self.fiche.as_mut() {
            let n = f.positions() as isize;
            f.actif = (f.actif as isize + d).rem_euclid(n) as usize;
        }
        self.fiche_focus(cx);
    }

    /// ← → sur la liste (ou le calendrier) et sur la priorité.
    fn fiche_choisir(&mut self, d: isize) {
        let Some(f) = self.fiche.as_mut() else { return };
        let n = f.libelles().len();
        if f.actif == n && !f.choix.is_empty() {
            f.choix_sel = (f.choix_sel as isize + d).rem_euclid(f.choix.len() as isize) as usize;
        } else if f.actif == n + 1 {
            f.priorite = (f.priorite as isize + d).clamp(0, 3) as usize;
        }
    }

    fn fiche_fermer(&mut self) {
        self.fiche = None;
        self.focus_voulu = Some(self.focus.clone());
    }

    /// ⏎ : contrôle la saisie, puis crée le rappel ou l'événement tout de suite.
    fn fiche_creer(&mut self, cx: &mut Ctx) {
        let Some(f) = &self.fiche else { return };
        let val: Vec<String> = self.champs.iter().map(|c| c.read(cx).content().trim().to_string()).collect();
        let choix = f.choix.get(f.choix_sel).cloned().unwrap_or_default();
        if val[0].is_empty() {
            return self.dire("Titre vide", true);
        }
        let date = if val[1].is_empty() { Some(String::new()) } else { donnees::date_iso(&val[1]) };
        let Some(date) = date else {
            return self.dire("Date attendue en JJ/MM/AAAA", true);
        };
        let (args, message) = if f.genre == Genre::Rappel {
            (
                vec![
                    "rappel".to_string(),
                    f.id.to_string(),
                    format!("--titre={}", val[0]),
                    format!("--liste={choix}"),
                    format!("--echeance={date}"),
                    format!("--priorite={}", PRIORITES[f.priorite].0),
                    "--cree".into(),
                ],
                format!("Rappel créé · {choix} · {}", val[0]),
            )
        } else {
            if date.is_empty() {
                return self.dire("Un rendez-vous demande une date", true);
            }
            let heure = if val[2].is_empty() { Some(String::new()) } else { donnees::heure_iso(&val[2]) };
            let Some(heure) = heure else {
                return self.dire("Heure attendue en HH:MM (vide pour la journée entière)", true);
            };
            let Ok(duree) = val[3].parse::<u32>() else {
                return self.dire("Durée attendue en minutes", true);
            };
            (
                vec![
                    "rdv".to_string(),
                    f.id.to_string(),
                    format!("--titre={}", val[0]),
                    format!("--date={date}"),
                    format!("--heure={heure}"),
                    format!("--duree={duree}"),
                    format!("--calendrier={choix}"),
                    format!("--lieu={}", val[4]),
                    "--cree".into(),
                ],
                format!("Au Calendrier · {choix} · {} · {}", donnees::date_fr(&date), val[0]),
            )
        };
        self.fiche_fermer();
        self.geste(args, message, cx);
    }

    fn touche_fiche(&mut self, ev: &KeyDownEvent, cx: &mut Ctx) {
        let Some(f) = &self.fiche else { return };
        let key = ev.keystroke.key.as_str();
        let car = ev.keystroke.key_char.as_deref().unwrap_or(key);
        let hors_texte = f.actif >= f.libelles().len();
        let sur_priorite = f.actif == f.libelles().len() + 1;
        match key {
            "tab" => self.fiche_bouger(if ev.keystroke.modifiers.shift { -1 } else { 1 }, cx),
            "left" if hors_texte => self.fiche_choisir(-1),
            "right" if hors_texte => self.fiche_choisir(1),
            "down" if hors_texte => self.fiche_bouger(1, cx),
            "up" if hors_texte => self.fiche_bouger(-1, cx),
            "enter" if hors_texte => self.fiche_creer(cx),
            "escape" if hors_texte => self.fiche_fermer(),
            _ if sur_priorite => match priorite_touche(key).or_else(|| priorite_touche(car)) {
                Some(p) => self.fiche.as_mut().unwrap().priorite = p,
                None => return,
            },
            _ => return,
        }
        cx.notify();
        cx.stop_propagation();
    }

    // ---- Réglages ---------------------------------------------------------

    /// Lit les réglages, ou en change un, puis applique l'apparence et recharge le référentiel.
    fn charger_reglages(&mut self, args: Vec<String>, message: Option<String>, cx: &mut Ctx) {
        let change = args.first().is_some_and(|a| a != "reglages");
        cx.spawn(async move |this, cx| {
            let r = cx.background_executor().spawn(async move { donnees::reglages(&args) }).await;
            this.update(cx, |s, cx| {
                match r {
                    Ok(r) => {
                        theme::set_apparence(&r.apparence);
                        s.reglages = Some(r);
                        if let Some(m) = message {
                            s.dire(m, false);
                        }
                        if change {
                            s.charger_referentiel(cx);
                        }
                    }
                    Err(e) => s.dire(format!("Réglages : {e}"), true),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
    }

    fn charger_listes(&mut self, cx: &mut Ctx) {
        cx.spawn(async move |this, cx| {
            let r = cx.background_executor().spawn(async { donnees::listes() }).await;
            this.update(cx, |s, cx| {
                if let Ok(l) = r {
                    s.listes_dispo = l;
                    cx.notify();
                }
            })
            .ok();
        })
        .detach();
    }

    fn regler(&mut self, args: Vec<String>, message: String, cx: &mut Ctx) {
        self.charger_reglages(args, Some(message), cx);
    }

    fn fermer_choix(&mut self) {
        self.saisie = None;
        self.attente = None;
        self.choix_liste = None;
        self.confirmer = None;
    }

    fn agir(&mut self, a: Act, cx: &mut Ctx) {
        self.fermer_choix();
        match a {
            Act::Regler(args, message) => self.regler(args, message, cx),
            Act::Editer(e, valeur) => {
                self.champ_reglage.update(cx, |c, _| c.set_content(&valeur));
                self.focus_voulu = Some(self.champ_reglage.focus_handle(cx));
                self.saisie = Some(e);
            }
            Act::Finder(but) => self.choisir_finder(but, cx),
            Act::Theme(at) => self.attente = Some(at),
            Act::Liste(c) => {
                self.choix_liste = Some(c);
                self.charger_listes(cx);
            }
            Act::Confirmer(libelle, args) => self.confirmer = Some((libelle, args)),
            Act::Scruter => self.scruter(cx),
        }
        cx.notify();
    }

    fn edition_valider(&mut self, cx: &mut Ctx) {
        let Some(e) = self.saisie.take() else { return };
        let valeur = self.champ_reglage.read(cx).content().trim().to_string();
        self.focus_voulu = Some(self.focus.clone());
        if e.puis_theme {
            if !valeur.is_empty() {
                self.attente = Some(Attente::NouveauDossier(valeur));
            }
            return;
        }
        let mut args = e.args;
        args.push(valeur);
        args.extend(e.suite);
        self.regler(args, format!("{} · enregistré", e.titre), cx);
    }

    fn edition_fermer(&mut self) {
        self.saisie = None;
        self.focus_voulu = Some(self.focus.clone());
    }

    /// Sélecteur de dossier macOS.
    fn choisir_finder(&mut self, but: But, cx: &mut Ctx) {
        let invite = match but {
            But::Source => "Scruter ce dossier",
            But::Racine => "Lire les dossiers de ce dossier",
            But::Connaissances => "Écrire les notes Markdown ici",
        };
        let choix = cx.prompt_for_paths(gpui::PathPromptOptions {
            files: false,
            directories: true,
            multiple: false,
            prompt: Some(invite.into()),
        });
        cx.spawn(async move |this, cx| {
            let Ok(Ok(Some(chemins))) = choix.await else { return };
            let Some(chemin) = chemins.into_iter().next() else { return };
            let chemin = chemin.display().to_string();
            this.update(cx, |s, cx| {
                match but {
                    But::Source => s.regler(
                        vec!["sources".into(), "--ajoute".into(), chemin.clone(), "--nature".into(), "mixte".into()],
                        format!("Dossier scruté · {}", donnees::abrege(&chemin)),
                        cx,
                    ),
                    But::Racine => s.attente = Some(Attente::Racine(chemin)),
                    But::Connaissances => s.regler(
                        vec!["regle".into(), "connaissances".into(), chemin.clone()],
                        format!("Notes Markdown · {}", donnees::abrege(&chemin)),
                        cx,
                    ),
                }
                cx.notify();
            })
            .ok();
        })
        .detach();
    }

    fn choisir_theme(&mut self, cle: String, cx: &mut Ctx) {
        let Some(at) = self.attente.take() else { return };
        let (args, message) = match at {
            Attente::Racine(ch) => (
                vec!["racines".into(), "--ajoute".into(), ch.clone(), "--theme".into(), cle],
                format!("Dossiers lus · {}", donnees::abrege(&ch)),
            ),
            Attente::NouveauDossier(nom) => (
                vec!["dossiers".into(), "ajoute".into(), nom.clone(), "--theme".into(), cle],
                format!("Dossier créé · {nom}"),
            ),
            Attente::ThemeDossier(code) => (
                vec!["dossiers".into(), "modifie".into(), code.clone(), "--theme".into(), cle],
                format!("Thème changé · {code}"),
            ),
        };
        self.regler(args, message, cx);
    }

    fn choisir_theme_rang(&mut self, i: usize, cx: &mut Ctx) {
        let cle = self.reglages.as_ref().and_then(|r| r.themes.get(i)).map(|t| t.cle.clone());
        if let Some(cle) = cle {
            self.choisir_theme(cle, cx);
        }
    }

    fn choisir_liste(&mut self, nom: String, cx: &mut Ctx) {
        let Some(c) = self.choix_liste.take() else { return };
        let args = match c {
            ChoixListe::Liste(cle) => vec!["themes".into(), "modifie".into(), cle, "--liste".into(), nom.clone()],
            ChoixListe::Calendrier(cle) => vec!["themes".into(), "modifie".into(), cle, "--calendrier".into(), nom.clone()],
            ChoixListe::Repli => vec!["regle".into(), "liste_repli".into(), nom.clone()],
        };
        let affiche = if nom.is_empty() { "par défaut".to_string() } else { nom };
        self.regler(args, format!("Choisi · {affiche}"), cx);
    }

    fn confirmer_oui(&mut self, cx: &mut Ctx) {
        if let Some((libelle, args)) = self.confirmer.take() {
            self.regler(args, format!("Retiré · {libelle}"), cx);
        }
    }

    /// Passage immédiat sur les dossiers scrutés, lecture et classement compris.
    fn scruter(&mut self, cx: &mut Ctx) {
        if self.scrutation {
            return;
        }
        self.scrutation = true;
        cx.spawn(async move |this, cx| {
            let args = vec!["tout".to_string()];
            let r = cx.background_executor().spawn(async move { donnees::geste(&args) }).await;
            this.update(cx, |s, cx| {
                s.scrutation = false;
                match r {
                    Ok(()) => s.dire("Scrutation terminée", false),
                    Err(e) => s.dire(e, true),
                }
                s.recharger();
                s.charger_reglages(vec!["reglages".into()], None, cx);
                cx.notify();
            })
            .ok();
        })
        .detach();
        cx.notify();
    }

    // ---- Palette ⌘K -----------------------------------------------------

    fn ouvrir_palette(&mut self, window: &mut Window, cx: &mut Ctx) {
        if self.courant().is_none() {
            return;
        }
        self.palette = Some(0);
        self.champ_palette.update(cx, |c, _| c.reset());
        window.focus(&self.champ_palette.focus_handle(cx));
        cx.notify();
    }

    fn fermer_palette(&mut self) {
        self.palette = None;
        self.focus_voulu = Some(self.focus.clone());
    }

    /// (axe, valeur, libellé) filtrés par la saisie, thèmes puis dossiers.
    fn choix_palette(&self, cx: &App) -> Vec<(&'static str, String, String)> {
        let q = sans_accents(self.champ_palette.read(cx).content());
        let mots: Vec<&str> = q.split_whitespace().collect();
        let garde = |l: &str| {
            let l = sans_accents(l);
            mots.iter().all(|m| l.contains(m))
        };
        let mut out: Vec<(&'static str, String, String)> = vec![];
        for (k, l) in &self.themes_ref {
            if garde(&format!("thème {l}")) {
                out.push(("theme", k.clone(), format!("Thème · {l}")));
            }
        }
        if garde("hors dossier aucun") {
            out.push(("dossier", "aucun".into(), "Hors dossier".into()));
        }
        for (c, l) in &self.dossiers_ref {
            if garde(l) {
                out.push(("dossier", c.clone(), l.clone()));
            }
            if out.len() >= 40 {
                break;
            }
        }
        if garde("modifier le texte corriger") {
            out.push(("commande", "modifier".into(), "Modifier le texte · M".into()));
        }
        if self.courant().is_some_and(|f| f.texte_lu.is_some()) && garde("rendre la lecture d'origine retablir") {
            out.push(("commande", "retablir".into(), "Rendre la lecture d'origine · ⇧M".into()));
        }
        out
    }

    fn palette_bouger(&mut self, d: isize) {
        if let Some(i) = self.palette.as_mut() {
            *i = (*i as isize + d).max(0) as usize;
        }
    }

    fn palette_valider(&mut self, cx: &mut Ctx) {
        let choix = self.choix_palette(cx);
        let Some(i) = self.palette else { return };
        if let Some((axe, v, l)) = choix.get(i.min(choix.len().saturating_sub(1))).cloned() {
            self.fermer_palette();
            match (axe, v.as_str()) {
                ("commande", "modifier") => self.ouvrir_edition(cx),
                ("commande", _) => self.retablir_texte(cx),
                _ => self.etiqueter(axe, v, l, cx),
            }
        }
    }

    // ---- Clavier ---------------------------------------------------------

    fn touche(&mut self, ev: &KeyDownEvent, window: &mut Window, cx: &mut Ctx) {
        let m = ev.keystroke.modifiers;
        let key = ev.keystroke.key.as_str();
        let car = ev.keystroke.key_char.as_deref().unwrap_or(key);

        // Pendant une édition, toutes les touches reviennent à la zone de texte.
        if self.edition.is_some() {
            return;
        }
        if self.fiche.is_some() {
            return self.touche_fiche(ev, cx);
        }
        if m.platform && !m.control && !m.alt {
            let traite = match key {
                "k" => {
                    self.ouvrir_palette(window, cx);
                    true
                }
                "f" => {
                    self.changer_vue(Vue::Recherche, window, cx);
                    true
                }
                "," => {
                    self.changer_vue(Vue::Reglages, window, cx);
                    true
                }
                "r" => {
                    self.recharger();
                    self.dire("Rechargé", false);
                    true
                }
                _ => match chiffre(key).or_else(|| chiffre(car)) {
                    Some(i) if i < Vue::ONGLETS.len() => {
                        // ⌘2 garde l'axe déjà choisi dans Notes.
                        let v = if i == 1 && self.vue.notes() { self.vue } else { Vue::ONGLETS[i] };
                        self.changer_vue(v, window, cx);
                        true
                    }
                    _ => false,
                },
            };
            if traite {
                cx.notify();
                cx.stop_propagation();
            }
            return;
        }
        if !self.focus.is_focused(window) || self.palette.is_some() || m.control || m.alt || m.function {
            return;
        }
        let groupes = self.vue.notes();
        match key {
            "tab" if groupes => {
                let v = if self.vue == Vue::Dossiers { Vue::Themes } else { Vue::Dossiers };
                self.changer_vue(v, window, cx);
            }
            "enter" if m.shift && self.vue == Vue::ATrier => self.valider_page(cx),
            "enter" if m.shift && self.vue == Vue::AFaire => self.taches_rafale("validee", cx),
            "backspace" if m.shift && self.vue == Vue::AFaire => self.taches_rafale("rejetee", cx),
            "o" if self.vue == Vue::AFaire => self.basculer_anciennes(),
            "j" | "down" => self.bouger(1),
            "k" | "up" => self.bouger(-1),
            "left" if groupes => self.bouger_groupe(-1),
            "right" if groupes => self.bouger_groupe(1),
            "h" if groupes => self.bouger_groupe(-1),
            "l" if groupes => self.bouger_groupe(1),
            "escape" if self.vue == Vue::Reglages => self.fermer_choix(),
            "enter" if self.confirmer.is_some() => self.confirmer_oui(cx),
            _ if self.attente.is_some() => match chiffre(key).or_else(|| chiffre(car)) {
                Some(i) => self.choisir_theme_rang(i, cx),
                None => return,
            },
            "s" if self.vue == Vue::Reglages => self.choisir_finder(But::Source, cx),
            "d" if self.vue == Vue::Reglages => self.choisir_finder(But::Racine, cx),
            "enter" if self.vue == Vue::Reglages => self.scruter(cx),
            _ if self.vue == Vue::Reglages => return,
            "m" if m.shift && self.courant().is_some() => self.retablir_texte(cx),
            "m" if self.courant().is_some() => self.ouvrir_edition(cx),
            "r" => self.rappel_courant(cx),
            "v" => self.rdv_courant(cx),
            "enter" if self.vue == Vue::AFaire => self.tache_etat("validee", cx),
            "x" if self.vue == Vue::AFaire => self.tache_etat("faite", cx),
            "backspace" if self.vue == Vue::AFaire => self.tache_etat("rejetee", cx),
            "enter" => self.valider(cx),
            "t" => self.taches_du_fragment(cx),
            _ => {
                if let Some(i) = LETTRES_DOSSIER.iter().position(|l| *l == key) {
                    self.choisir("dossier", i, cx);
                } else if let Some(i) = LETTRES_THEME.iter().position(|l| *l == key) {
                    self.choisir("theme", i, cx);
                } else {
                    return;
                }
            }
        }
        cx.notify();
        cx.stop_propagation();
    }

    /// Recette scriptée (TRIFOLD_RECETTE="vue:dossiers,bas,palette,…") pour les captures.
    fn recette(&mut self, etape: &str, cx: &mut Ctx) {
        match etape {
            "bas" => self.bouger(1),
            "groupe" => self.bouger_groupe(1),
            "axe" => {
                self.vue = if self.vue == Vue::Dossiers { Vue::Themes } else { Vue::Dossiers };
                self.recharger();
            }
            "anciennes" => self.basculer_anciennes(),
            "palette" => {
                if self.courant().is_some() {
                    self.palette = Some(0);
                }
            }
            "fermer" => {
                self.palette = None;
                self.fiche = None;
            }
            "rappel" => self.rappel_courant(cx),
            "rdv" => self.rdv_courant(cx),
            "suivant" => self.fiche_bouger(1, cx),
            "creer" => self.fiche_creer(cx),
            "racine" => self.attente = Some(Attente::Racine("/Users/Shared/Projets".into())),
            "nouveau-theme" => {
                let e = Edition { titre: "Nouveau thème".into(), args: vec!["themes".into(), "ajoute".into()], suite: vec![], puis_theme: false };
                self.agir(Act::Editer(e, "Voyages".into()), cx);
            }
            "edition" => self.ouvrir_edition(cx),
            "enregistre" => self.edition_enregistrer(cx),
            "abandonne" => self.edition_abandonner(cx),
            "retablit" => self.retablir_texte(cx),
            e if e.starts_with("tape:") => {
                // tape:texte, à la place de la sélection (\n donne un retour à la ligne).
                let texte = e[5..].replace("\\n", "\n");
                self.zone.update(cx, |z, cx| z.inserer(&texte, cx));
            }
            e if e.starts_with("vue:") => {
                let v = match &e[4..] {
                    "dossiers" | "notes" => Vue::Dossiers,
                    "themes" => Vue::Themes,
                    "afaire" => Vue::AFaire,
                    "recherche" => Vue::Recherche,
                    "reglages" => Vue::Reglages,
                    _ => Vue::ATrier,
                };
                self.vue = v;
                self.sel = 0;
                self.groupe_sel = 0;
                self.recharger();
            }
            e if e.starts_with("source:") => {
                // source:/chemin, même geste que le sélecteur de dossier.
                let chemin = e[7..].to_string();
                let args = vec!["sources".into(), "--ajoute".into(), chemin.clone(), "--nature".into(), "mixte".into()];
                self.regler(args, format!("Dossier scruté · {}", donnees::abrege(&chemin)), cx);
            }
            e if e.starts_with("apparence:") => {
                let v = e[10..].to_string();
                self.regler(vec!["regle".into(), "apparence".into(), v.clone()], format!("Apparence · {v}"), cx);
            }
            e if e.starts_with("cherche:") => {
                let q = e[8..].to_string();
                self.recherche.update(cx, |c, _| c.set_content(&q));
                self.requete = q;
                self.recharger_liste();
            }
            _ => {}
        }
        cx.notify();
    }

    // ---- Rendu -------------------------------------------------------------

    fn barre_titre(&self) -> Div {
        let t = theme::current();
        let n = match self.vue {
            Vue::ATrier => pluriel(self.compte.a_trier as usize, "fragment"),
            Vue::AFaire => format!("{} · {}", pluriel(self.taches.len(), "tâche"), pluriel(self.rdvs.len(), "rendez-vous")),
            _ => pluriel(self.fragments.len(), "fragment"),
        };
        div()
            .h(px(38.))
            .flex_none()
            .flex()
            .items_center()
            .pl(px(84.))
            .pr_4()
            .gap_2()
            .border_b_1()
            .border_color(rgb(t.line))
            .bg(rgb(t.sidebar))
            .text_size(px(12.))
            .text_color(rgb(t.muted))
            .child(div().font_weight(FontWeight::SEMIBOLD).text_color(rgb(t.ink)).child("Trifold"))
            .child(if self.vue == Vue::Reglages { format!("· {}", self.vue.nom()) } else { format!("· {} · {n}", self.vue.nom()) })
            .child(div().flex_1())
            .when(self.occupe, |d| d.child("enregistrement…"))
            .when(self.scrutation, |d| d.child("scrutation en cours…"))
            .when(self.compte.a_lire > 0, |d| {
                d.child(format!("{} pages en attente de lecture", self.compte.a_lire))
            })
    }

    fn nav(&self, cx: &mut Ctx) -> impl IntoElement {
        let t = theme::current();
        let item = |id: &str, nom: &str, compte: Option<i64>, raccourci: &str, actif: bool, v: Vue, cx: &mut Ctx| {
            div()
                .id(SharedString::from(id.to_string()))
                .flex()
                .items_center()
                .px_3()
                .py(px(6.))
                .rounded(px(7.))
                .cursor_pointer()
                .when(actif, |d| d.bg(rgb(t.sel)).text_color(rgb(t.sel_ink)).font_weight(FontWeight::SEMIBOLD))
                .when(!actif, |d| d.text_color(rgb(t.ink)).hover(move |d| d.bg(rgb(t.hover))))
                .child(div().flex_1().child(nom.to_string()))
                .children(compte.filter(|n| *n > 0).map(|n| {
                    div().text_size(px(12.)).text_color(rgb(if actif { t.sel_ink } else { t.muted })).child(n.to_string())
                }))
                .child(touche_ui(raccourci).ml_2())
                .on_click(cx.listener(move |s, _: &ClickEvent, w, cx| {
                    let v = if v == Vue::Dossiers && s.vue.notes() { s.vue } else { v };
                    s.changer_vue(v, w, cx)
                }))
        };
        let mut col = div()
            .w(px(210.))
            .flex_none()
            .flex()
            .flex_col()
            .gap(px(2.))
            .p_2()
            .bg(rgb(t.sidebar))
            .border_r_1()
            .border_color(rgb(t.line))
            .text_size(px(13.));
        for (i, v) in Vue::ONGLETS.iter().enumerate() {
            let compte = match v {
                Vue::ATrier => Some(self.compte.a_trier),
                Vue::AFaire => Some(self.compte.taches),
                _ => Some(self.compte.classes),
            };
            let actif = v.onglet() == self.vue.onglet();
            col = col.child(item(&format!("nav{i}"), v.onglet(), compte, &format!("⌘{}", i + 1), actif, *v, cx));
        }
        col.child(div().flex_1())
            .child(item("nav-recherche", "Recherche", None, "⌘F", self.vue == Vue::Recherche, Vue::Recherche, cx))
            .child(item("nav-reglages", "Réglages", None, "⌘,", self.vue == Vue::Reglages, Vue::Reglages, cx))
            .child(
                div()
                    .p_2()
                    .text_size(px(11.))
                    .text_color(rgb(t.muted))
                    .child(format!("Base · {}", donnees::abrege(&donnees::dossier_donnees().display().to_string()))),
            )
    }

    fn page(&self, f: Option<&Fragment>) -> AnyElement {
        let t = theme::current();
        let corps = div()
            .flex_1()
            .min_w_0()
            .h_full()
            .p_4()
            .bg(rgb(t.hover))
            .border_r_1()
            .border_color(rgb(t.line))
            .flex()
            .items_center()
            .justify_center();
        match f.and_then(|f| f.image.clone()).filter(|p| p.exists()) {
            Some(p) => corps.child(img(p).size_full().object_fit(ObjectFit::Contain)).into_any_element(),
            None => corps
                .text_color(rgb(t.muted))
                .child("Image de la page indisponible")
                .into_any_element(),
        }
    }

    /// La zone d'édition, à la place du texte du fragment.
    fn zone_ui(&self) -> Div {
        let t = theme::current();
        div()
            .p_2()
            .rounded(px(8.))
            .border_1()
            .border_color(rgb(t.accent))
            .bg(rgb(t.page))
            .text_color(rgb(t.ink))
            .child(self.zone.clone())
    }

    fn en_edition(&self, f: &Fragment) -> bool {
        self.edition.as_ref().is_some_and(|e| e.id == f.id)
    }

    fn transcription(&self, f: &Fragment, cx: &mut Ctx) -> impl IntoElement {
        let t = theme::current();
        div()
            .id("transcription")
            .flex_1()
            .min_w_0()
            .h_full()
            .overflow_y_scroll()
            .px_5()
            .py_4()
            .border_r_1()
            .border_color(rgb(t.line))
            .flex()
            .flex_col()
            .gap_3()
            .child(
                div()
                    .flex()
                    .flex_wrap()
                    .items_center()
                    .gap_2()
                    .text_size(px(12.))
                    .text_color(rgb(t.muted))
                    .child(pastille(nature_nom(&f.nature), f.nature == "information"))
                    .when(f.texte_lu.is_some(), |d| d.child(pastille("modifié", false)))
                    .child(format!("{} · {} · p. {} · {}", f.source, f.document.trim(), f.numero, f.quand)),
            )
            .children(f.sujet.as_ref().map(|s| div().font_weight(FontWeight::SEMIBOLD).child(s.clone())))
            .child(if self.en_edition(f) {
                self.zone_ui().into_any_element()
            } else {
                div()
                    .id("texte")
                    .pl_3()
                    .border_l_2()
                    .border_color(rgb(t.accent))
                    .flex()
                    .flex_col()
                    .gap_1()
                    .text_size(px(14.))
                    .children(f.texte.lines().map(|l| div().child(texte_ui(l))))
                    .on_click(cx.listener(|s, ev: &ClickEvent, _, cx| {
                        if ev.click_count() >= 2 {
                            s.ouvrir_edition(cx);
                        }
                    }))
                    .into_any_element()
            })
            .when(!f.taches.is_empty(), |d| {
                d.child(etiquette_section("Tâches")).children(f.taches.iter().map(|tc| {
                    div()
                        .flex()
                        .gap_2()
                        .text_size(px(13.))
                        .child(div().text_color(rgb(if tc.etat == "proposee" { t.muted } else { t.ok })).child(
                            if tc.etat == "proposee" { "☐" } else { "☑" },
                        ))
                        .child(div().flex_1().child(tc.action.clone()))
                        .children(tc.echeance.as_ref().map(|e| div().text_color(rgb(t.warn)).child(donnees::date_fr(e))))
                        .when(tc.rappel, |d| d.child(pastille("rappel", false)))
                }))
            })
            .when(!f.rdvs.is_empty(), |d| {
                d.child(etiquette_section("Rendez-vous")).children(f.rdvs.iter().map(|r| {
                    div()
                        .flex()
                        .gap_2()
                        .text_size(px(13.))
                        .child(div().text_color(rgb(if r.au_calendrier { t.ok } else { t.muted })).child("◷"))
                        .child(div().flex_1().child(r.objet.clone()))
                        .child(div().text_color(rgb(t.warn)).child(quand_rdv(r)))
                        .when(r.au_calendrier, |d| d.child(pastille("agenda", false)))
                }))
            })
    }

    fn propositions(&self, f: &Fragment) -> impl IntoElement {
        let t = theme::current();
        let bloc = |titre: &str, props: &[Prop], lettres: [&str; 3], etiq: &Option<donnees::Etiquette>| {
            let mut d = div().flex().flex_col().gap(px(6.)).child(etiquette_section(titre));
            if let Some(e) = etiq.as_ref().filter(|e| e.par_utilisateur) {
                d = d.child(
                    div().text_size(px(12.)).text_color(rgb(t.ok)).child(format!("Retenu · {}", e.libelle)),
                );
            }
            for (i, p) in props.iter().take(3).enumerate() {
                let on = etiq.as_ref().map(|e| e.valeur == p.valeur).unwrap_or(i == 0);
                d = d.child(
                    div()
                        .flex()
                        .items_center()
                        .gap_2()
                        .px_2()
                        .py(px(7.))
                        .rounded(px(8.))
                        .border_1()
                        .border_color(rgb(if on { t.accent } else { t.line }))
                        .when(on, |d| d.bg(rgb(t.bandeau)))
                        .child(touche_ui(&lettres[i].to_uppercase()))
                        .child(div().flex_1().min_w_0().text_size(px(13.)).child(p.libelle.clone()))
                        .child(barre(p.score)),
                );
            }
            d
        };
        let pourquoi = f.dossier.first().map(|p| p.pourquoi.clone()).unwrap_or_default();
        div()
            .id("propositions")
            .w(px(320.))
            .flex_none()
            .h_full()
            .overflow_y_scroll()
            .p_4()
            .flex()
            .flex_col()
            .gap_4()
            .child(bloc("Dossier", &f.dossier, LETTRES_DOSSIER, &f.etiq_dossier))
            .child(bloc("Thème", &f.theme, LETTRES_THEME, &f.etiq_theme))
            .when(!pourquoi.is_empty(), |d| {
                d.child(
                    div()
                        .pt_3()
                        .border_t_1()
                        .border_color(rgb(t.line))
                        .flex()
                        .flex_wrap()
                        .gap_1()
                        .text_size(px(12.))
                        .text_color(rgb(t.muted))
                        .child(div().mr_1().child("Pourquoi"))
                        .children(pourquoi.into_iter().map(|p| {
                            div().px(px(6.)).rounded(px(5.)).bg(rgb(t.hover)).child(p)
                        })),
                )
            })
            .child(div().flex_1())
            .child(
                div()
                    .text_size(px(12.))
                    .text_color(rgb(t.muted))
                    .child(format!("Fragment {} sur {}", self.sel + 1, self.fragments.len())),
            )
    }

    fn vue_a_trier(&self, cx: &mut Ctx) -> AnyElement {
        match self.fragments.get(self.sel) {
            None => vide("Rien à trier. Les nouvelles notes arrivent toutes les 30 minutes."),
            Some(f) => div()
                .flex_1()
                .min_h_0()
                .flex()
                .child(self.page(Some(f)))
                .child(self.transcription(f, cx))
                .child(self.propositions(f))
                .into_any_element(),
        }
    }

    fn liste_fragments(&self, cx: &mut Ctx) -> impl IntoElement {
        let t = theme::current();
        let axe_autre = if self.vue == Vue::Themes { "dossier" } else { "theme" };
        div()
            .id("fragments")
            .flex_1()
            .min_w_0()
            .h_full()
            .overflow_y_scroll()
            .border_r_1()
            .border_color(rgb(t.line))
            .children(self.fragments.iter().enumerate().map(|(i, f)| {
                let on = i == self.sel;
                div()
                    .id(("frag", f.id as u64))
                    .px_4()
                    .py_3()
                    .border_b_1()
                    .border_color(rgb(t.line))
                    .cursor_pointer()
                    .when(on, |d| d.bg(rgb(t.bandeau)))
                    .flex()
                    .flex_col()
                    .gap_1()
                    .child(
                        div()
                            .flex()
                            .gap_2()
                            .text_size(px(12.))
                            .text_color(rgb(t.muted))
                            .child(f.quand.clone())
                            .child(format!("· {} · p. {}", f.source, f.numero))
                            .child(div().flex_1())
                            .when(f.texte_lu.is_some(), |d| d.child(pastille("modifié", false)))
                            .children(f.retenu(axe_autre).map(|l| pastille(&l, f.etat == "a_trier"))),
                    )
                    .child(if self.en_edition(f) {
                        // La ligne en édition s'ouvre à pleine hauteur.
                        self.zone_ui()
                    } else {
                        div()
                            .text_size(px(13.))
                            .max_h(px(58.))
                            .overflow_hidden()
                            .child(texte_ui(&f.texte.replace('\n', " · ")))
                    })
                    .on_click(cx.listener(move |s, ev: &ClickEvent, _, cx| {
                        if s.edition.is_some() {
                            return;
                        }
                        s.sel = i;
                        if ev.click_count() >= 2 {
                            s.ouvrir_edition(cx);
                        }
                        cx.notify();
                    }))
            }))
    }

    fn vue_groupes(&self, cx: &mut Ctx) -> AnyElement {
        let t = theme::current();
        if self.groupes.is_empty() {
            return vide("Aucun fragment classé pour l'instant.");
        }
        let jeton = |nom: &str, on: bool| {
            div()
                .flex_1()
                .flex()
                .justify_center()
                .py(px(3.))
                .rounded(px(6.))
                .when(on, |d| d.bg(rgb(t.page)).text_color(rgb(t.ink)).font_weight(FontWeight::SEMIBOLD))
                .when(!on, |d| d.text_color(rgb(t.muted)))
                .child(nom.to_string())
        };
        let axe = div()
            .id("axe")
            .flex()
            .items_center()
            .gap_1()
            .mb_2()
            .p(px(3.))
            .rounded(px(8.))
            .bg(rgb(t.hover))
            .text_size(px(12.))
            .cursor_pointer()
            .child(jeton("Par dossier", self.vue == Vue::Dossiers))
            .child(jeton("Par thème", self.vue == Vue::Themes))
            .child(touche_ui("⇥"))
            .on_click(cx.listener(|s, _: &ClickEvent, w, cx| {
                let v = if s.vue == Vue::Dossiers { Vue::Themes } else { Vue::Dossiers };
                s.changer_vue(v, w, cx)
            }));
        let groupes = div()
            .id("groupes")
            .w(px(280.))
            .flex_none()
            .h_full()
            .overflow_y_scroll()
            .border_r_1()
            .border_color(rgb(t.line))
            .p_2()
            .text_size(px(13.))
            .child(axe)
            .children(self.groupes.iter().enumerate().map(|(i, g)| {
                let on = i == self.groupe_sel;
                div()
                    .id(("groupe", i))
                    .flex()
                    .gap_2()
                    .px_3()
                    .py(px(6.))
                    .rounded(px(7.))
                    .cursor_pointer()
                    .when(on, |d| d.bg(rgb(t.sel)).text_color(rgb(t.sel_ink)))
                    .child(div().flex_1().min_w_0().overflow_hidden().child(g.libelle.clone()))
                    .child(div().text_color(rgb(if on { t.sel_ink } else { t.muted })).child(g.n.to_string()))
                    .on_click(cx.listener(move |s, _: &ClickEvent, _, cx| {
                        if s.edition_en_cours() {
                            return cx.notify();
                        }
                        s.groupe_sel = i;
                        s.sel = 0;
                        s.recharger_liste();
                        cx.notify();
                    }))
            }));
        div()
            .flex_1()
            .min_h_0()
            .flex()
            .child(groupes)
            .child(self.liste_fragments(cx))
            .child(div().w(px(360.)).flex_none().h_full().flex().child(self.page(self.fragments.get(self.sel))))
            .into_any_element()
    }

    fn vue_recherche(&self, cx: &mut Ctx) -> AnyElement {
        let t = theme::current();
        div()
            .flex_1()
            .min_h_0()
            .flex()
            .flex_col()
            .child(
                div()
                    .flex_none()
                    .px_4()
                    .py_3()
                    .border_b_1()
                    .border_color(rgb(t.line))
                    .child(
                        div()
                            .px_3()
                            .py_2()
                            .rounded(px(8.))
                            .border_1()
                            .border_color(rgb(t.line))
                            .bg(rgb(t.page))
                            .child(self.recherche.clone()),
                    ),
            )
            .child(if self.fragments.is_empty() {
                vide("Saisir un mot. La recherche porte sur toutes les transcriptions, scans et photos.")
            } else {
                div()
                    .flex_1()
                    .min_h_0()
                    .flex()
                    .child(self.liste_fragments(cx))
                    .child(div().w(px(380.)).flex_none().h_full().flex().child(self.page(self.fragments.get(self.sel))))
                    .into_any_element()
            })
            .into_any_element()
    }

    fn vue_a_faire(&self, cx: &mut Ctx) -> AnyElement {
        let t = theme::current();
        if self.taches.is_empty() && self.rdvs.is_empty() {
            return vide("Aucune tâche ouverte, aucun rendez-vous à enregistrer.");
        }
        let ligne = |i: usize, id: SharedString, cx: &mut Ctx| {
            div()
                .id(id)
                .flex()
                .items_center()
                .gap_3()
                .px_5()
                .py_3()
                .border_b_1()
                .border_color(rgb(t.line))
                .cursor_pointer()
                .when(i == self.tache_sel, |d| d.bg(rgb(t.bandeau)))
                .on_click(cx.listener(move |s, _: &ClickEvent, _, cx| {
                    s.tache_sel = i;
                    cx.notify();
                }))
        };
        let entete = |titre: &str, n: usize| {
            div()
                .flex()
                .items_center()
                .gap_2()
                .px_5()
                .pt_4()
                .pb_2()
                .border_b_1()
                .border_color(rgb(t.line))
                .child(etiquette_section(titre))
                .child(div().text_size(px(11.)).text_color(rgb(t.muted)).child(n.to_string()))
        };
        let etat_ui = |texte: &str| div().w(px(80.)).text_size(px(12.)).text_color(rgb(t.muted)).child(texte.to_string());
        let mut col = div().id("taches").flex_1().min_h_0().overflow_y_scroll();
        if !self.taches.is_empty() {
            col = col.child(entete("Tâches", self.taches.len()));
        }
        for (i, tc) in self.taches.iter().enumerate() {
            let (proposee, faite) = (tc.etat == "proposee", tc.etat == "faite");
            let signe = if faite { "☑" } else if proposee { "☐" } else { "◉" };
            col = col.child(
                ligne(i, SharedString::from(format!("tache{}", tc.id)), cx)
                    .child(div().text_color(rgb(if faite { t.ok } else if proposee { t.muted } else { t.accent })).child(signe))
                    .child(
                        div()
                            .flex_1()
                            .min_w_0()
                            .text_size(px(14.))
                            .when(faite, |d| d.text_color(rgb(t.muted)))
                            .child(tc.action.clone()),
                    )
                    .child(pastille(&tc.dossier, proposee || faite))
                    .children(tc.echeance.as_ref().map(|e| {
                        div().text_size(px(12.)).text_color(rgb(t.warn)).child(donnees::date_fr(e))
                    }))
                    .when(tc.rappel, |d| {
                        d.child(pastille(&format!("rappel · {}", tc.liste.as_deref().unwrap_or("Rappels")), faite))
                    })
                    .child(etat_ui(if faite { "fait" } else if proposee { "proposée" } else { "retenue" })),
            );
        }
        if self.n_anciennes > 0 {
            let plie = !self.anciennes;
            col = col.child(
                div()
                    .id("anciennes")
                    .flex()
                    .items_center()
                    .gap_2()
                    .px_5()
                    .py_2()
                    .border_b_1()
                    .border_color(rgb(t.line))
                    .cursor_pointer()
                    .hover(move |d| d.bg(rgb(t.hover)))
                    .text_size(px(12.))
                    .text_color(rgb(t.muted))
                    .child(if plie { "▸" } else { "▾" })
                    .child(format!("Plus anciennes · {} (notes de plus de 30 jours)", self.n_anciennes))
                    .child(div().flex_1())
                    .child(touche_ui("O"))
                    .on_click(cx.listener(|s, _: &ClickEvent, _, cx| {
                        s.basculer_anciennes();
                        cx.notify();
                    })),
            );
        }
        if !self.rdvs.is_empty() {
            col = col.child(entete("Rendez-vous", self.rdvs.len()));
        }
        for (k, r) in self.rdvs.iter().enumerate() {
            col = col.child(
                ligne(self.taches.len() + k, SharedString::from(format!("rdv{}", r.id)), cx)
                    .child(div().text_color(rgb(if r.au_calendrier { t.ok } else { t.muted })).child("◷"))
                    .child(div().flex_1().min_w_0().text_size(px(14.)).child(r.objet.clone()))
                    .child(pastille(&r.dossier, !r.au_calendrier))
                    .child(div().text_size(px(12.)).text_color(rgb(t.warn)).child(quand_rdv(r)))
                    .when(r.au_calendrier, |d| {
                        d.child(pastille(&format!("agenda · {}", r.calendrier.as_deref().unwrap_or("Calendrier")), false))
                    })
                    .child(etat_ui(if r.etat == "propose" { "proposé" } else { "enregistré" })),
            );
        }
        col.into_any_element()
    }

    /// Lien cliquable qui déclenche un geste de réglage.
    fn lien(&self, id: String, texte: &str, a: Act, cx: &mut Ctx) -> gpui::Stateful<Div> {
        lien_ui(texte)
            .id(SharedString::from(id))
            .on_click(cx.listener(move |s, _: &ClickEvent, _, cx| s.agir(a.clone(), cx)))
    }

    fn segment(&self, id: String, texte: &str, actif: bool, a: Act, cx: &mut Ctx) -> gpui::Stateful<Div> {
        segment_ui(texte, actif)
            .id(SharedString::from(id))
            .on_click(cx.listener(move |s, _: &ClickEvent, _, cx| s.agir(a.clone(), cx)))
    }

    /// Bandeau au-dessus des réglages : saisie, choix d'un thème ou d'une liste, confirmation.
    fn bandeau_reglages(&self, r: &Reglages, cx: &mut Ctx) -> Option<Div> {
        let t = theme::current();
        let cadre = || {
            div()
                .flex()
                .flex_col()
                .gap_2()
                .mx_6()
                .mt_4()
                .p_4()
                .max_w(px(860.))
                .rounded(px(10.))
                .border_1()
                .border_color(rgb(t.accent))
                .bg(rgb(t.bandeau))
                .text_size(px(13.))
        };
        let aide = |texte: &str| div().text_size(px(12.)).text_color(rgb(t.muted)).child(texte.to_string());
        if let Some(e) = &self.saisie {
            return Some(
                cadre()
                    .child(div().font_weight(FontWeight::SEMIBOLD).child(e.titre.clone()))
                    .child(
                        div()
                            .px_3()
                            .py_2()
                            .rounded(px(7.))
                            .border_1()
                            .border_color(rgb(t.line))
                            .bg(rgb(t.page))
                            .child(self.champ_reglage.clone()),
                    )
                    .child(aide("⏎ enregistre · Échap annule")),
            );
        }
        if let Some(at) = &self.attente {
            let titre = match at {
                Attente::Racine(ch) => format!("Thème des dossiers de {} ?", donnees::abrege(ch)),
                Attente::NouveauDossier(nom) => format!("Thème du dossier « {nom} » ?"),
                Attente::ThemeDossier(code) => format!("Nouveau thème du dossier {code} ?"),
            };
            let mut choix = div().flex().flex_wrap().gap_2();
            for (i, th) in r.themes.iter().enumerate() {
                let cle = th.cle.clone();
                choix = choix.child(
                    bouton(&th.nom, &(i + 1).to_string())
                        .id(SharedString::from(format!("bandeau-theme-{cle}")))
                        .on_click(cx.listener(move |s, _: &ClickEvent, _, cx| {
                            s.choisir_theme(cle.clone(), cx);
                            cx.notify();
                        })),
                );
            }
            return Some(cadre().child(titre).child(choix).child(aide("Échap annule")));
        }
        if let Some(c) = &self.choix_liste {
            let (titre, noms) = match c {
                ChoixListe::Calendrier(_) => ("Calendrier ?", &self.listes_dispo.1),
                ChoixListe::Liste(_) => ("Liste de Rappels ?", &self.listes_dispo.0),
                ChoixListe::Repli => ("Liste de Rappels par défaut ?", &self.listes_dispo.0),
            };
            let mut choix = div().flex().flex_wrap().gap_2();
            for (i, nom) in std::iter::once(String::new()).chain(noms.iter().cloned()).enumerate() {
                let libelle = if nom.is_empty() { "Par défaut".to_string() } else { nom.clone() };
                choix = choix.child(
                    segment_ui(&libelle, false)
                        .id(SharedString::from(format!("bandeau-liste-{i}")))
                        .on_click(cx.listener(move |s, _: &ClickEvent, _, cx| {
                            s.choisir_liste(nom.clone(), cx);
                            cx.notify();
                        })),
                );
            }
            let note = if noms.is_empty() {
                "Aucune liste lue. Autoriser Trifold dans Réglages Système › Confidentialité et sécurité."
            } else {
                "Échap annule"
            };
            return Some(cadre().child(titre).child(choix).child(aide(note)));
        }
        if let Some((libelle, _)) = &self.confirmer {
            return Some(
                cadre()
                    .border_color(rgb(t.danger))
                    .child(format!("Retirer {libelle} ?"))
                    .child(
                        div()
                            .flex()
                            .gap_2()
                            .child(
                                bouton("Retirer", "⏎")
                                    .id("confirmer-oui")
                                    .on_click(cx.listener(|s, _: &ClickEvent, _, cx| {
                                        s.confirmer_oui(cx);
                                        cx.notify();
                                    })),
                            )
                            .child(
                                bouton("Annuler", "Échap")
                                    .id("confirmer-non")
                                    .on_click(cx.listener(|s, _: &ClickEvent, _, cx| {
                                        s.fermer_choix();
                                        cx.notify();
                                    })),
                            ),
                    )
                    .child(aide("Rien n'est effacé sur le disque, seul le réglage est retiré.")),
            );
        }
        None
    }

    fn vue_reglages(&self, cx: &mut Ctx) -> AnyElement {
        let t = theme::current();
        let Some(r) = self.reglages.clone() else {
            return vide("Lecture des réglages…");
        };
        let section = |titre: &str, aide: &str| {
            div()
                .pt_5()
                .flex()
                .flex_col()
                .gap_1()
                .child(etiquette_section(titre))
                .child(div().text_size(px(12.)).text_color(rgb(t.muted)).child(aide.to_string()))
        };
        let rangee = |titre: &str, valeur: String| {
            div()
                .flex()
                .items_center()
                .gap_3()
                .min_h(px(26.))
                .text_size(px(13.))
                .child(div().w(px(170.)).flex_none().text_color(rgb(t.muted)).child(titre.to_string()))
                .child(div().flex_1().min_w_0().overflow_hidden().child(valeur))
        };
        let carte = || {
            div()
                .flex()
                .flex_col()
                .gap_1()
                .p_4()
                .rounded(px(10.))
                .border_1()
                .border_color(rgb(t.line))
        };
        let s = |v: &[&str]| v.iter().map(|x| x.to_string()).collect::<Vec<String>>();
        let edit = |titre: &str, args: Vec<String>, suite: Vec<String>| Edition {
            titre: titre.to_string(),
            args,
            suite,
            puis_theme: false,
        };
        let nom_theme = |cle: &str| {
            r.themes.iter().find(|x| x.cle == cle).map(|x| x.nom.clone()).unwrap_or_else(|| cle.to_string())
        };
        let lieu = |p: &Option<Position>| match p {
            Some(p) if !p.adresse.is_empty() => format!("{} · rayon {} km", p.adresse, p.rayon_km),
            Some(p) => format!("position actuelle · rayon {} km", p.rayon_km),
            None => "aucun".to_string(),
        };
        let ou = |v: &str, defaut: &str| if v.is_empty() { defaut.to_string() } else { v.to_string() };

        let mut col = div()
            .id("reglages")
            .flex_1()
            .min_h_0()
            .overflow_y_scroll()
            .px_6()
            .pb_8()
            .flex()
            .flex_col()
            .gap_2()
            .max_w(px(908.));

        // Dossiers scrutés
        col = col.child(section(
            "Dossiers scrutés",
            "Trifold lit les scans et les photos déposés ici. Les originaux restent en place, rien n'y est écrit.",
        ));
        if r.sources.is_empty() {
            col = col.child(div().text_size(px(13.)).text_color(rgb(t.muted)).child("Aucun dossier scruté."));
        }
        for (i, src) in r.sources.iter().enumerate() {
            let etat = if !src.existe {
                "introuvable".into()
            } else if src.fichiers > 1 {
                format!("{} fichiers lisibles", src.fichiers)
            } else {
                format!("{} fichier lisible", src.fichiers)
            };
            let nature = |n: &str| match n {
                "scans" => "Scans",
                "photos" => "Photos",
                _ => "Scans et photos",
            };
            let mut natures = div().flex().gap_1();
            for n in ["mixte", "scans", "photos"] {
                natures = natures.child(self.segment(
                    format!("nature-{i}-{n}"),
                    nature(n),
                    src.nature == n,
                    Act::Regler(
                        vec!["sources".into(), "--ajoute".into(), src.chemin.clone(), "--nature".into(), n.into()],
                        format!("Nature · {}", nature(n)),
                    ),
                    cx,
                ));
            }
            col = col.child(
                carte()
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .gap_3()
                            .text_size(px(13.))
                            .child(div().flex_1().min_w_0().overflow_hidden().child(donnees::abrege(&src.chemin)))
                            .child(
                                div()
                                    .text_size(px(12.))
                                    .text_color(rgb(if src.existe { t.ok } else { t.danger }))
                                    .child(etat),
                            )
                            .child(self.lien(
                                format!("retirer-source-{i}"),
                                "Retirer",
                                Act::Confirmer(
                                    format!("le dossier scruté {}", donnees::abrege(&src.chemin)),
                                    vec!["sources".into(), "--retire".into(), src.chemin.clone()],
                                ),
                                cx,
                            )),
                    )
                    .child(natures),
            );
        }
        col = col.child(
            div()
                .flex()
                .gap_2()
                .child(
                    bouton("Ajouter un dossier scruté…", "S")
                        .id("ajouter-source")
                        .on_click(cx.listener(|s, _: &ClickEvent, _, cx| s.agir(Act::Finder(But::Source), cx))),
                )
                .child(
                    bouton(if self.scrutation { "Scrutation en cours…" } else { "Scruter maintenant" }, "⏎")
                        .id("scruter")
                        .on_click(cx.listener(|s, _: &ClickEvent, _, cx| s.agir(Act::Scruter, cx))),
                ),
        );

        // Lecture
        col = col.child(section(
            "Lecture",
            "Vision lit l'écriture sur le Mac. Claude relit les pages douteuses et propose dossier, thème et tâches, sauf si les IA locales sont imposées ; Apple Intelligence prend alors le relais, sans rien envoyer hors du Mac.",
        ));
        let moteurs = [
            ("mixte", "Mixte", "Moteur · Vision, puis Claude si la lecture reste douteuse"),
            ("apple", "Apple seul", "Moteur · Vision et Apple Intelligence"),
            ("claude", "Claude", "Moteur · Claude pour chaque page"),
            ("vision", "Vision seul", "Moteur · Vision seul, sans modèle de langue"),
        ];
        let mut segments = div().flex().gap_1();
        for (cle, nom, message) in moteurs {
            segments = segments.child(self.segment(
                format!("moteur-{cle}"),
                nom,
                r.moteur == cle,
                Act::Regler(s(&["regle", "moteur", cle]), message.into()),
                cx,
            ));
        }
        let claude_etat = if r.ia_locale {
            "écarté (IA locales uniquement)".to_string()
        } else if !r.claude_installe {
            "non installé, lecture locale".to_string()
        } else {
            format!("disponible · modèle {}", ou(&r.modele, "par défaut"))
        };
        col = col.child(
            carte()
                .child(
                    rangee("IA locales uniquement", String::new()).child(
                        div()
                            .flex()
                            .gap_1()
                            .child(self.segment(
                                "ia-locale-oui".into(),
                                "Oui",
                                r.ia_locale,
                                Act::Regler(s(&["regle", "ia_locale", "oui"]), "IA locales uniquement · aucune page ne quitte le Mac".into()),
                                cx,
                            ))
                            .child(self.segment(
                                "ia-locale-non".into(),
                                "Non",
                                !r.ia_locale,
                                Act::Regler(s(&["regle", "ia_locale", "non"]), "IA locales uniquement · désactivé, Claude permis".into()),
                                cx,
                            )),
                    ),
                )
                .child(rangee("Moteur", String::new()).child(segments))
                .when(r.moteur_effectif != r.moteur && !r.moteur_effectif.is_empty(), |d| {
                    d.child(rangee(
                        "Moteur appliqué",
                        match r.moteur_effectif.as_str() {
                            "apple" => "Apple seul (IA locales)".to_string(),
                            "vision" => "Vision seul".to_string(),
                            "claude" => "Claude".to_string(),
                            autre => autre.to_string(),
                        },
                    ))
                })
                .child(rangee("Claude", claude_etat))
                .child(rangee("Apple Intelligence", ou(&r.apple_intelligence, "état inconnu")))
                .child(rangee("Profil", ou(&r.profil, "—")).child(self.lien(
                    "profil".into(),
                    "Modifier",
                    Act::Editer(
                        edit("Qui écrit ces notes (métier, sigles usuels), une phrase", s(&["regle", "profil"]), vec![]),
                        r.profil.clone(),
                    ),
                    cx,
                )))
                .child(rangee("Seuil de classement", format!("{:.2}", r.seuil)).child(self.lien(
                    "seuil".into(),
                    "Modifier",
                    Act::Editer(edit("Seuil de classement (0 à 1)", s(&["regle", "seuil"]), vec![]), format!("{:.2}", r.seuil)),
                    cx,
                ))),
        );

        // Thèmes
        col = col.child(section(
            "Thèmes",
            "Chaque thème a sa description, ses mots-clés, sa liste de Rappels, son calendrier et, au besoin, un lieu.",
        ));
        for th in &r.themes {
            let c = th.cle.clone();
            let modif = |champ: &str| s(&["themes", "modifie", &c, champ]);
            col = col.child(
                carte()
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .gap_3()
                            .child(div().flex_1().font_weight(FontWeight::SEMIBOLD).child(th.nom.clone()))
                            .child(pastille(&pluriel(th.dossiers as usize, "dossier"), true))
                            .child(self.lien(
                                format!("theme-nom-{c}"),
                                "Renommer",
                                Act::Editer(edit("Nom du thème", modif("--nom"), vec![]), th.nom.clone()),
                                cx,
                            ))
                            .child(self.lien(
                                format!("theme-retire-{c}"),
                                "Retirer",
                                Act::Confirmer(format!("le thème {}", th.nom), s(&["themes", "retire", &c])),
                                cx,
                            )),
                    )
                    .child(rangee("Description", ou(&th.description, "—")).child(self.lien(
                        format!("theme-desc-{c}"),
                        "Modifier",
                        Act::Editer(edit("Description du thème", modif("--description"), vec![]), th.description.clone()),
                        cx,
                    )))
                    .child(rangee("Mots-clés", ou(&th.mots, "—")).child(self.lien(
                        format!("theme-mots-{c}"),
                        "Modifier",
                        Act::Editer(edit("Mots-clés, séparés par des virgules", modif("--mots"), vec![]), th.mots.clone()),
                        cx,
                    )))
                    .child(rangee("Liste de Rappels", ou(&th.liste, "par défaut")).child(self.lien(
                        format!("theme-liste-{c}"),
                        "Choisir",
                        Act::Liste(ChoixListe::Liste(c.clone())),
                        cx,
                    )))
                    .child(rangee("Calendrier", ou(&th.calendrier, "par défaut")).child(self.lien(
                        format!("theme-cal-{c}"),
                        "Choisir",
                        Act::Liste(ChoixListe::Calendrier(c.clone())),
                        cx,
                    )))
                    .child(
                        rangee("Lieu", lieu(&th.position))
                            .child(self.lien(
                                format!("theme-adr-{c}"),
                                "Adresse",
                                Act::Editer(
                                    edit("Adresse du thème", s(&["position", "theme", &c, "--adresse"]), vec![]),
                                    th.position.as_ref().map(|p| p.adresse.clone()).unwrap_or_default(),
                                ),
                                cx,
                            ))
                            .child(self.lien(
                                format!("theme-ici-{c}"),
                                "Ici",
                                Act::Regler(s(&["position", "theme", &c, "--ici"]), format!("Lieu · {}", th.nom)),
                                cx,
                            ))
                            .when(th.position.is_some(), |d| {
                                d.child(self.lien(
                                    format!("theme-eff-{c}"),
                                    "Effacer",
                                    Act::Regler(s(&["position", "theme", &c, "--efface"]), format!("Lieu effacé · {}", th.nom)),
                                    cx,
                                ))
                            }),
                    ),
            );
        }
        col = col.child(
            div().flex().child(
                bouton("Ajouter un thème…", "")
                    .id("ajouter-theme")
                    .on_click(cx.listener(|s, _: &ClickEvent, _, cx| {
                        let e = Edition {
                            titre: "Nom du nouveau thème".into(),
                            args: vec!["themes".into(), "ajoute".into()],
                            suite: vec![],
                            puis_theme: false,
                        };
                        s.agir(Act::Editer(e, String::new()), cx)
                    })),
            ),
        );

        // Dossiers
        let manuels: Vec<_> = r.dossiers.iter().filter(|d| !d.finder).collect();
        let du_finder = r.dossiers.len() - manuels.len();
        col = col.child(section(
            "Dossiers",
            "Un dossier se crée ici ou vient d'une racine du Finder. Chaque sous-dossier d'une racine compte pour un dossier.",
        ));
        for (i, d) in manuels.iter().enumerate() {
            let code = d.code.clone();
            let modif = |champ: &str| s(&["dossiers", "modifie", &code, champ]);
            col = col.child(
                carte()
                    .child(
                        div()
                            .flex()
                            .items_center()
                            .gap_3()
                            .child(div().flex_1().min_w_0().font_weight(FontWeight::SEMIBOLD).child(d.nom.clone()))
                            .child(pastille(&nom_theme(&d.theme), false))
                            .child(self.lien(
                                format!("dossier-nom-{i}"),
                                "Renommer",
                                Act::Editer(edit("Nom du dossier", modif("--nom"), vec![]), d.nom.clone()),
                                cx,
                            ))
                            .child(self.lien(
                                format!("dossier-theme-{i}"),
                                "Thème",
                                Act::Theme(Attente::ThemeDossier(code.clone())),
                                cx,
                            ))
                            .child(self.lien(
                                format!("dossier-retire-{i}"),
                                "Retirer",
                                Act::Confirmer(format!("le dossier {}", d.nom), s(&["dossiers", "retire", &code])),
                                cx,
                            )),
                    )
                    .child(rangee("Mots-clés", ou(&d.mots, "—")).child(self.lien(
                        format!("dossier-mots-{i}"),
                        "Modifier",
                        Act::Editer(edit("Mots-clés, séparés par des virgules", modif("--mots"), vec![]), d.mots.clone()),
                        cx,
                    )))
                    .child(
                        rangee("Lieu", lieu(&d.position))
                            .child(self.lien(
                                format!("dossier-adr-{i}"),
                                "Adresse",
                                Act::Editer(
                                    edit("Adresse du dossier", s(&["position", "dossier", &code, "--adresse"]), vec![]),
                                    d.position.as_ref().map(|p| p.adresse.clone()).unwrap_or_default(),
                                ),
                                cx,
                            ))
                            .child(self.lien(
                                format!("dossier-ici-{i}"),
                                "Ici",
                                Act::Regler(s(&["position", "dossier", &code, "--ici"]), format!("Lieu · {}", d.nom)),
                                cx,
                            ))
                            .when(d.position.is_some(), |x| {
                                x.child(self.lien(
                                    format!("dossier-eff-{i}"),
                                    "Effacer",
                                    Act::Regler(s(&["position", "dossier", &code, "--efface"]), format!("Lieu effacé · {}", d.nom)),
                                    cx,
                                ))
                            }),
                    ),
            );
        }
        col = col.child(
            div().flex().child(
                bouton("Créer un dossier…", "")
                    .id("ajouter-dossier")
                    .on_click(cx.listener(|s, _: &ClickEvent, _, cx| {
                        let e = Edition { titre: "Nom du nouveau dossier".into(), args: vec![], suite: vec![], puis_theme: true };
                        s.agir(Act::Editer(e, String::new()), cx)
                    })),
            ),
        );

        // Racines du Finder
        col = col.child(section(
            "Racines de dossiers du Finder",
            &format!("{} lus dans ces racines. Rien n'y est écrit.", pluriel(du_finder, "dossier")),
        ));
        for (i, rac) in r.racines.iter().enumerate() {
            col = col.child(
                div()
                    .flex()
                    .items_center()
                    .gap_3()
                    .px_4()
                    .py_2()
                    .rounded(px(10.))
                    .border_1()
                    .border_color(rgb(t.line))
                    .text_size(px(13.))
                    .child(div().flex_1().min_w_0().overflow_hidden().child(donnees::abrege(&rac.chemin)))
                    .child(pastille(&nom_theme(&rac.theme), false))
                    .child(
                        div()
                            .w(px(110.))
                            .text_size(px(12.))
                            .text_color(rgb(if rac.existe { t.ok } else { t.danger }))
                            .child(if rac.existe { pluriel(rac.dossiers as usize, "dossier") } else { "introuvable".into() }),
                    )
                    .child(self.lien(
                        format!("retirer-racine-{i}"),
                        "Retirer",
                        Act::Confirmer(format!("la racine {}", donnees::abrege(&rac.chemin)), vec!["racines".into(), "--retire".into(), rac.chemin.clone()]),
                        cx,
                    )),
            );
        }
        col = col.child(
            div().flex().child(
                bouton("Ajouter une racine du Finder…", "D")
                    .id("ajouter-racine")
                    .on_click(cx.listener(|s, _: &ClickEvent, _, cx| s.agir(Act::Finder(But::Racine), cx))),
            ),
        );

        // Rappels et Calendrier
        col = col.child(section(
            "Rappels et Calendrier",
            "Valeurs par défaut quand le thème n'a pas sa propre liste ou son propre calendrier.",
        ));
        let mut prio = div().flex().gap_1();
        for (v, nom) in PRIORITES {
            prio = prio.child(self.segment(
                format!("prio-{v}"),
                nom,
                r.priorite == v,
                Act::Regler(vec!["regle".into(), "priorite".into(), v.to_string()], format!("Priorité · {nom}")),
                cx,
            ));
        }
        col = col.child(
            carte()
                .child(rangee("Liste par défaut", ou(&r.liste_repli, "liste par défaut de Rappels")).child(self.lien(
                    "liste-repli".into(),
                    "Choisir",
                    Act::Liste(ChoixListe::Repli),
                    cx,
                )))
                .child(rangee("Priorité des rappels", String::new()).child(prio))
                .child(rangee("Durée d'un rendez-vous", format!("{} min", r.duree_rdv)).child(self.lien(
                    "duree-rdv".into(),
                    "Modifier",
                    Act::Editer(edit("Durée d'un rendez-vous, en minutes", s(&["regle", "duree_rdv"]), vec![]), r.duree_rdv.to_string()),
                    cx,
                ))),
        );

        // Notes Markdown
        col = col.child(section(
            "Notes Markdown",
            "Trifold écrit une note Markdown par dossier dans ce dossier du Finder, lisible par toute app de notes.",
        ));
        col = col.child(
            carte()
                .child(rangee("Dossier", ou(&donnees::abrege(&r.connaissances), "non choisi")).child(self.lien(
                    "connaissances".into(),
                    "Choisir…",
                    Act::Finder(But::Connaissances),
                    cx,
                )))
                .child(
                    rangee("Écriture", String::new()).child(
                        div()
                            .flex()
                            .gap_1()
                            .child(self.segment(
                                "conn-oui".into(),
                                "Active",
                                r.connaissances_actives,
                                Act::Regler(s(&["regle", "connaissances_actives", "oui"]), "Notes Markdown · actives".into()),
                                cx,
                            ))
                            .child(self.segment(
                                "conn-non".into(),
                                "Coupée",
                                !r.connaissances_actives,
                                Act::Regler(s(&["regle", "connaissances_actives", "non"]), "Notes Markdown · coupées".into()),
                                cx,
                            )),
                    ),
                ),
        );

        // Apparence
        col = col.child(section("Apparence", "Suivre le système, ou forcer le thème clair ou sombre."));
        let mut app = div().flex().gap_1();
        for (v, nom) in [("auto", "Système"), ("clair", "Clair"), ("sombre", "Sombre")] {
            let actif = r.apparence == v || (v == "auto" && !matches!(r.apparence.as_str(), "clair" | "sombre"));
            app = app.child(self.segment(
                format!("apparence-{v}"),
                nom,
                actif,
                Act::Regler(vec!["regle".into(), "apparence".into(), v.into()], format!("Apparence · {nom}")),
                cx,
            ));
        }
        col = col.child(carte().child(rangee("Thème de l'app", String::new()).child(app)));

        // Passage de fond
        col = col.child(section(
            "Passage de fond",
            "Lecture et classement automatiques, même app fermée. Coupé par défaut.",
        ));
        col = col.child(
            carte()
                .child(
                    rangee("Passage automatique", String::new()).child(
                        div()
                            .flex()
                            .gap_1()
                            .child(self.segment(
                                "fond-oui".into(),
                                "Actif",
                                r.fond_actif,
                                Act::Regler(s(&["fond", "--active"]), "Passage de fond activé".into()),
                                cx,
                            ))
                            .child(self.segment(
                                "fond-non".into(),
                                "Coupé",
                                !r.fond_actif,
                                Act::Regler(s(&["fond", "--coupe"]), "Passage de fond coupé".into()),
                                cx,
                            )),
                    ),
                )
                .child(rangee("Intervalle", format!("{} min", r.fond_minutes)).child(self.lien(
                    "fond-minutes".into(),
                    "Modifier",
                    Act::Editer(edit("Intervalle du passage, en minutes", s(&["regle", "fond_minutes"]), vec![]), r.fond_minutes.to_string()),
                    cx,
                ))),
        );

        // Données
        col = col.child(section("Données", "Base, fragments et réglages de Trifold, sur ce Mac seulement."));
        col = col.child(carte().child(rangee("Dossier", r.donnees.clone())));

        div()
            .flex_1()
            .min_h_0()
            .flex()
            .flex_col()
            .children(self.bandeau_reglages(&r, cx))
            .child(col)
            .into_any_element()
    }

    fn fiche_ui(&self) -> Option<impl IntoElement> {
        let t = theme::current();
        let f = self.fiche.as_ref()?;
        let n = f.libelles().len();
        let rangee = |titre: &str, actif: bool, contenu: AnyElement| {
            div()
                .flex()
                .items_center()
                .gap_3()
                .child(
                    div()
                        .w(px(96.))
                        .flex_none()
                        .text_size(px(12.))
                        .text_color(rgb(if actif { t.accent } else { t.muted }))
                        .child(titre.to_string()),
                )
                .child(contenu)
        };
        let jeton = |texte: &str, on: bool, actif: bool| {
            div()
                .px_2()
                .py(px(3.))
                .rounded(px(6.))
                .border_1()
                .border_color(rgb(if on && actif { t.accent } else { t.line }))
                .when(on, |d| d.bg(rgb(t.sel)).text_color(rgb(t.sel_ink)))
                .text_size(px(12.))
                .child(texte.to_string())
        };
        let mut corps = div().flex().flex_col().gap_3().p_4();
        for (i, l) in f.libelles().iter().enumerate() {
            let actif = f.actif == i;
            corps = corps.child(rangee(
                l,
                actif,
                div()
                    .flex_1()
                    .min_w_0()
                    .px_3()
                    .py(px(6.))
                    .rounded(px(8.))
                    .border_1()
                    .border_color(rgb(if actif { t.accent } else { t.line }))
                    .child(self.champs[i].clone())
                    .into_any_element(),
            ));
        }
        let sur_choix = f.actif == n;
        corps = corps.child(rangee(
            if f.genre == Genre::Rappel { "Liste" } else { "Calendrier" },
            sur_choix,
            div()
                .flex_1()
                .min_w_0()
                .flex()
                .flex_wrap()
                .gap_1()
                .children(f.choix.iter().enumerate().map(|(i, c)| jeton(c, i == f.choix_sel, sur_choix)))
                .into_any_element(),
        ));
        if f.genre == Genre::Rappel {
            let sur_prio = f.actif == n + 1;
            corps = corps.child(rangee(
                "Priorité",
                sur_prio,
                div()
                    .flex()
                    .gap_1()
                    .children(PRIORITES.iter().enumerate().map(|(i, (_, l))| jeton(&format!("{i} {l}"), i == f.priorite, sur_prio)))
                    .into_any_element(),
            ));
        }
        let (titre, verbe) =
            if f.genre == Genre::Rappel { ("Nouveau rappel", "créer le rappel") } else { ("Nouveau rendez-vous", "enregistrer au Calendrier") };
        Some(
            div()
                .absolute()
                .top_0()
                .left_0()
                .size_full()
                .flex()
                .justify_center()
                .items_start()
                .pt(px(110.))
                .bg(gpui::rgba(0x0000_0040))
                .child(
                    div()
                        .w(px(620.))
                        .flex()
                        .flex_col()
                        .rounded(px(12.))
                        .border_1()
                        .border_color(rgb(t.line))
                        .bg(rgb(t.page))
                        .shadow_lg()
                        .overflow_hidden()
                        .child(
                            div()
                                .flex()
                                .items_center()
                                .gap_2()
                                .px_4()
                                .py_3()
                                .border_b_1()
                                .border_color(rgb(t.line))
                                .child(div().font_weight(FontWeight::SEMIBOLD).child(titre))
                                .child(div().flex_1())
                                .when(!f.contexte.is_empty(), |d| d.child(pastille(&f.contexte, false))),
                        )
                        .child(corps)
                        .child(
                            div()
                                .px_4()
                                .py_2()
                                .border_t_1()
                                .border_color(rgb(t.line))
                                .text_size(px(12.))
                                .text_color(rgb(t.muted))
                                .child(format!("⇥ champ suivant · ← → choisir · ⏎ {verbe} · Échap fermer")),
                        ),
                ),
        )
    }

    fn pied(&self) -> impl IntoElement {
        let t = theme::current();
        let aides: &[(&str, &str)] = match self.vue {
            Vue::ATrier => &[
                ("⏎", "valider"),
                ("⇧⏎", "la page"),
                ("A Z E", "autre dossier"),
                ("Q S D", "autre thème"),
                ("⌘K", "chercher"),
                ("J K", "suivant"),
                ("T", "retenir la tâche"),
                ("R V", "rappel, rendez-vous"),
                ("C", "copier au dossier"),
            ],
            Vue::AFaire => &[
                ("⏎", "retenir"),
                ("⌫", "écarter"),
                ("⇧⏎ ⇧⌫", "tout le fragment"),
                ("X", "faite"),
                ("R", "rappel"),
                ("V", "rendez-vous"),
                ("O", "plus anciennes"),
                ("J K", "suivante"),
            ],
            Vue::Dossiers | Vue::Themes => &[
                ("⇥", "dossier ou thème"),
                ("← →", "groupe"),
                ("J K", "fragment"),
                ("⌘K", "reclasser"),
                ("A Z E", "autre dossier"),
                ("⏎", "valider"),
            ],
            Vue::Reglages => &[
                ("S", "ajouter un dossier scruté"),
                ("D", "ajouter une racine de dossiers"),
                ("⏎", "scruter maintenant"),
                ("Échap", "annuler"),
            ],
            Vue::Recherche => &[("⌘F", "chercher"), ("⏎", "aller aux résultats"), ("J K", "résultat"), ("⌘K", "reclasser")],
        };
        let mut aides = aides.to_vec();
        if self.edition.is_some() {
            aides = vec![
                ("⌘⏎", "enregistrer"),
                ("Échap", "abandonner"),
                ("⏎", "nouvelle ligne"),
                ("⇥", "mot douteux suivant"),
                ("⌘Z", "annuler la frappe"),
            ];
        } else if let Some(f) = self.courant() {
            // Dans Trier, la touche se montre tôt et en peu de mots : le pied y est déjà long.
            let trier = self.vue == Vue::ATrier;
            let place = if trier { 2 } else { aides.len() };
            if f.texte_lu.is_some() {
                aides.insert(place, ("⇧M", if trier { "origine" } else { "lecture d'origine" }));
            }
            aides.insert(place, ("M", if trier { "modifier" } else { "modifier le texte" }));
        }
        let mut d = div()
            .h(px(32.))
            .flex_none()
            .flex()
            .items_center()
            .gap_4()
            .px_4()
            .border_t_1()
            .border_color(rgb(t.line))
            .bg(rgb(t.sidebar))
            .text_size(px(12.))
            .text_color(rgb(t.muted));
        for (k, l) in aides {
            d = d.child(div().flex().flex_none().items_center().gap_1().child(touche_ui(k)).child(l.to_string()));
        }
        d
    }

    fn palette_ui(&self, cx: &mut Ctx) -> Option<impl IntoElement> {
        let t = theme::current();
        let i = self.palette?;
        let choix = self.choix_palette(cx);
        let i = i.min(choix.len().saturating_sub(1));
        Some(
            div()
                .absolute()
                .top_0()
                .left_0()
                .size_full()
                .flex()
                .justify_center()
                .pt(px(110.))
                .bg(gpui::rgba(0x0000_0040))
                .child(
                    div()
                        .w(px(560.))
                        .max_h(px(440.))
                        .flex()
                        .flex_col()
                        .rounded(px(12.))
                        .border_1()
                        .border_color(rgb(t.line))
                        .bg(rgb(t.page))
                        .shadow_lg()
                        .overflow_hidden()
                        .child(
                            div()
                                .px_4()
                                .py_3()
                                .border_b_1()
                                .border_color(rgb(t.line))
                                .child(self.champ_palette.clone()),
                        )
                        .child(
                            div()
                                .id("choix")
                                .flex_1()
                                .overflow_y_scroll()
                                .py_1()
                                .text_size(px(13.))
                                .children(choix.into_iter().take(12).enumerate().map(|(j, (_, _, l))| {
                                    div()
                                        .px_4()
                                        .py(px(6.))
                                        .when(j == i, |d| d.bg(rgb(t.sel)).text_color(rgb(t.sel_ink)))
                                        .child(l)
                                })),
                        )
                        .child(
                            div()
                                .px_4()
                                .py_2()
                                .border_t_1()
                                .border_color(rgb(t.line))
                                .text_size(px(12.))
                                .text_color(rgb(t.muted))
                                .child("↑ ↓ choisir · ⏎ classer · Échap fermer"),
                        ),
                ),
        )
    }

    fn toast_ui(&self) -> Option<impl IntoElement> {
        let t = theme::current();
        let toast = self.toast.as_ref()?;
        Some(
            div()
                .absolute()
                .bottom(px(44.))
                .right(px(16.))
                .max_w(px(520.))
                .px_4()
                .py_2()
                .rounded(px(8.))
                .border_1()
                .border_color(rgb(if toast.erreur { t.danger } else { t.line }))
                .bg(rgb(t.page))
                .shadow_md()
                .text_size(px(13.))
                .text_color(rgb(if toast.erreur { t.danger } else { t.ink }))
                .child(toast.texte.clone()),
        )
    }
}

impl Focusable for Trifold {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus.clone()
    }
}

impl Render for Trifold {
    fn render(&mut self, window: &mut Window, cx: &mut Ctx) -> impl IntoElement {
        if let Some(f) = self.focus_voulu.take() {
            window.focus(&f);
        }
        if let Some(id) = self.edition.as_ref().map(|e| e.id) {
            if self.courant().is_some_and(|f| f.id == id) {
                let zone = self.zone.focus_handle(cx);
                if !zone.is_focused(window) {
                    window.focus(&zone);
                }
            } else {
                // Le fragment a quitté l'écran : le texte saisi part au presse-papiers.
                cx.write_to_clipboard(ClipboardItem::new_string(self.zone.read(cx).contenu().to_string()));
                self.edition = None;
                window.focus(&self.focus);
                self.dire("Fragment disparu pendant l'édition · texte saisi copié dans le presse-papiers", true);
            }
        }
        let t = theme::current();
        let contenu = match &self.base {
            Err(e) => vide(&format!("{e}. Lancer `trifold tout` une première fois.")),
            Ok(_) => match self.vue {
                Vue::ATrier => self.vue_a_trier(cx),
                Vue::Dossiers | Vue::Themes => self.vue_groupes(cx),
                Vue::AFaire => self.vue_a_faire(cx),
                Vue::Recherche => self.vue_recherche(cx),
                Vue::Reglages => self.vue_reglages(cx),
            },
        };
        div()
            .size_full()
            .relative()
            .flex()
            .flex_col()
            .bg(rgb(t.page))
            .text_color(rgb(t.ink))
            .font_family(".SystemUIFont")
            .track_focus(&self.focus)
            .key_context("Trifold")
            .on_key_down(cx.listener(Self::touche))
            .on_action(cx.listener(|s, _: &OuvrirReglages, window, cx| s.changer_vue(Vue::Reglages, window, cx)))
            .on_action(cx.listener(|s, _: &AjouterSource, window, cx| {
                s.changer_vue(Vue::Reglages, window, cx);
                s.choisir_finder(But::Source, cx);
            }))
            .on_action(cx.listener(|s, _: &AjouterRacine, window, cx| {
                s.changer_vue(Vue::Reglages, window, cx);
                s.choisir_finder(But::Racine, cx);
            }))
            .child(self.barre_titre())
            .child(
                div()
                    .flex_1()
                    .min_h_0()
                    .flex()
                    .child(self.nav(cx))
                    .child(div().flex_1().min_w_0().flex().flex_col().child(contenu)),
            )
            .child(self.pied())
            .children(self.palette_ui(cx))
            .children(self.fiche_ui())
            .children(self.toast_ui())
    }
}

// ---- Petits éléments ------------------------------------------------------

/// Texte d'une transcription, les mots douteux `[?]` en couleur d'alerte.
fn texte_ui(texte: &str) -> StyledText {
    let couleur = Some(rgb(theme::current().warn).into());
    let doutes = zone_texte::doutes(texte).into_iter().map(|r| (r, HighlightStyle { color: couleur, ..Default::default() }));
    StyledText::new(texte.to_string()).with_highlights(doutes)
}

fn touche_ui(texte: &str) -> Div {
    let t = theme::current();
    div()
        .px(px(5.))
        .min_w(px(18.))
        .flex()
        .justify_center()
        .rounded(px(4.))
        .border_1()
        .border_color(rgb(t.line))
        .bg(rgb(t.page))
        .text_size(px(11.))
        .text_color(rgb(t.muted))
        .child(texte.to_string())
}

fn bouton(texte: &str, touche: &str) -> Div {
    let t = theme::current();
    div()
        .flex_none()
        .flex()
        .items_center()
        .gap_2()
        .px_3()
        .py(px(6.))
        .rounded(px(7.))
        .border_1()
        .border_color(rgb(t.line))
        .bg(rgb(t.page))
        .cursor_pointer()
        .hover(move |d| d.bg(rgb(t.hover)))
        .text_size(px(13.))
        .child(texte.to_string())
        .when(!touche.is_empty(), |d| d.child(touche_ui(touche)))
}

fn lien_ui(texte: &str) -> Div {
    let t = theme::current();
    div()
        .flex_none()
        .px_2()
        .rounded(px(6.))
        .cursor_pointer()
        .text_size(px(12.))
        .text_color(rgb(t.accent))
        .hover(move |d| d.bg(rgb(t.hover)))
        .child(texte.to_string())
}

fn segment_ui(texte: &str, actif: bool) -> Div {
    let t = theme::current();
    div()
        .flex_none()
        .px_3()
        .py(px(4.))
        .rounded(px(7.))
        .border_1()
        .border_color(rgb(if actif { t.accent } else { t.line }))
        .when(actif, |d| d.bg(rgb(t.sel)).text_color(rgb(t.sel_ink)))
        .cursor_pointer()
        .hover(move |d| d.bg(rgb(t.hover)))
        .text_size(px(12.))
        .child(texte.to_string())
}

fn etiquette_section(titre: &str) -> Div {
    let t = theme::current();
    div()
        .text_size(px(11.))
        .font_weight(FontWeight::SEMIBOLD)
        .text_color(rgb(t.muted))
        .child(titre.to_uppercase())
}

fn pastille(texte: &str, proposee: bool) -> Div {
    let t = theme::current();
    div()
        .px_2()
        .rounded(px(10.))
        .border_1()
        .border_color(rgb(if proposee { t.line } else { t.accent }))
        .text_size(px(11.))
        .text_color(rgb(if proposee { t.muted } else { t.accent }))
        .max_w(px(260.))
        .flex_none()
        .whitespace_nowrap()
        .overflow_hidden()
        .child(texte.to_string())
}

fn barre(score: f64) -> Div {
    let t = theme::current();
    div()
        .w(px(46.))
        .h(px(4.))
        .rounded(px(2.))
        .bg(rgb(t.line))
        .child(div().h_full().rounded(px(2.)).bg(rgb(t.accent)).w(px((score.clamp(0., 1.) * 46.) as f32)))
}

fn vide(texte: &str) -> AnyElement {
    let t = theme::current();
    div()
        .flex_1()
        .flex()
        .items_center()
        .justify_center()
        .p_8()
        .text_color(rgb(t.muted))
        .child(texte.to_string())
        .into_any_element()
}

fn pluriel(n: usize, mot: &str) -> String {
    format!("{n} {mot}{}", if n > 1 && !mot.ends_with('s') { "s" } else { "" })
}

fn nature_nom(nature: &str) -> &'static str {
    match nature {
        "tache" => "Tâche",
        "rdv" => "Rendez-vous",
        _ => "Information",
    }
}

fn quand_rdv(r: &Rdv) -> String {
    let date = r.date.as_deref().map(donnees::date_fr).unwrap_or_else(|| "sans date".into());
    match &r.heure {
        Some(h) if !h.is_empty() => format!("{date} · {h}"),
        _ => date,
    }
}

/// Touches 0 à 3 de la priorité, AZERTY compris.
fn priorite_touche(k: &str) -> Option<usize> {
    Some(match k {
        "0" | "à" => 0,
        "1" | "&" => 1,
        "2" | "é" => 2,
        "3" | "\"" => 3,
        _ => return None,
    })
}

fn sans_accents(s: &str) -> String {
    use unicode_normalization::UnicodeNormalization;
    s.nfd().filter(|c| c.is_ascii()).collect::<String>().to_lowercase()
}

/// Rangée des chiffres, AZERTY compris (sans Maj, la touche rend le symbole).
fn chiffre(k: &str) -> Option<usize> {
    Some(match k {
        "1" | "&" => 0,
        "2" | "é" => 1,
        "3" | "\"" => 2,
        "4" | "'" => 3,
        "5" | "(" => 4,
        "6" | "§" => 5,
        _ => return None,
    })
}

fn sombre(window: &Window) -> bool {
    std::env::var_os("TRIFOLD_SOMBRE").is_some()
        || (std::env::var_os("TRIFOLD_CLAIR").is_none()
            && matches!(window.appearance(), gpui::WindowAppearance::Dark | gpui::WindowAppearance::VibrantDark))
}

fn main() {
    let _ = std::fs::create_dir_all(donnees::dossier_donnees());
    let verrou_chemin: PathBuf = donnees::dossier_donnees().join(".app.lock");
    let verrou = std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(&verrou_chemin)
        .ok();
    if let Some(v) = &verrou
        && v.try_lock().is_err()
    {
        eprintln!("Trifold est déjà ouvert.");
        std::process::exit(0);
    }

    Application::new().run(move |cx: &mut App| {
        cx.bind_keys(input::bindings());
        cx.bind_keys(zone_texte::bindings());
        cx.bind_keys([KeyBinding::new("cmd-q", Quitter, None), KeyBinding::new("cmd-,", OuvrirReglages, None)]);
        cx.on_action(|_: &Quitter, cx| cx.quit());
        let bounds = Bounds::centered(None, size(px(1320.), px(840.)), cx);
        // En recette, la fenêtre est un panneau flottant qui ne prend pas le clavier : la frappe de l'utilisateur
        // reste dans son app, et gpui continue de dessiner (une fenêtre masquée n'est plus dessinée).
        let recette = std::env::var_os("TRIFOLD_RECETTE").is_some();
        let window = cx
            .open_window(
                WindowOptions {
                    window_bounds: Some(WindowBounds::Windowed(bounds)),
                    app_id: Some("trifold".into()),
                    titlebar: Some(gpui::TitlebarOptions {
                        title: Some("Trifold".into()),
                        appears_transparent: true,
                        traffic_light_position: Some(gpui::point(px(14.), px(12.))),
                    }),
                    window_min_size: Some(size(px(1040.), px(620.))),
                    focus: !recette,
                    kind: if recette { gpui::WindowKind::PopUp } else { gpui::WindowKind::Normal },
                    ..Default::default()
                },
                |window, cx| {
                    theme::set_dark(sombre(window));
                    cx.new(|cx| {
                        cx.observe_window_appearance(window, |_, window, cx| {
                            theme::set_dark(sombre(window));
                            cx.notify();
                        })
                        .detach();
                        Trifold::new(window, cx)
                    })
                },
            )
            .expect("fenêtre");
        cx.on_window_closed(|cx| cx.quit()).detach();
        window
            .update(cx, |s, window, cx| {
                window.focus(&s.focus);
                if !recette {
                    cx.activate(true);
                }
                cx.set_menus(vec![
                    gpui::Menu {
                        name: "Trifold".into(),
                        items: vec![
                            gpui::MenuItem::action("Réglages…", OuvrirReglages),
                            gpui::MenuItem::separator(),
                            gpui::MenuItem::action("Quitter Trifold", Quitter),
                        ],
                    },
                    gpui::Menu {
                        name: "Fichier".into(),
                        items: vec![
                            gpui::MenuItem::action("Ajouter un dossier scruté…", AjouterSource),
                            gpui::MenuItem::action("Ajouter une racine de dossiers…", AjouterRacine),
                        ],
                    },
                ]);
            })
            .ok();
        std::mem::forget(verrou);
    });
}
