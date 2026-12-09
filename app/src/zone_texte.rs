//! Zone de texte sur plusieurs lignes (plan 1447), bâtie sur le modèle de `input.rs`.
//!
//! Le texte passe par `EntityInputHandler`, donc par l'IME de macOS (touches mortes de l'AZERTY).
//! Le rendu replie les lignes à la largeur donnée. Une « ligne visible » est une ligne à l'écran,
//! un paragraphe en donne une ou plusieurs. Les calculs de déplacement sont des fonctions pures,
//! testées en bas du fichier.

use std::ops::Range;

use gpui::{
    App, AvailableSpace, Bounds, ClipboardItem, Context, CursorStyle, ElementId, ElementInputHandler,
    Entity, EntityInputHandler, EventEmitter, FocusHandle, Focusable, GlobalElementId, KeyBinding,
    LayoutId, MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, PaintQuad, Pixels, Point,
    SharedString, Style, TextAlign, TextRun, UTF16Selection, UnderlineStyle, Window, WrappedLine,
    actions, div, fill, point, prelude::*, px, relative, rgb, rgba, size,
};
use unicode_segmentation::UnicodeSegmentation;

/// Marque d'un mot que la lecture n'a pas su lire.
pub const DOUTE: &str = "[?]";
const TAILLE: f32 = 14.;
const INTERLIGNE: f32 = 21.;
const PAS_MAX: usize = 200;

actions!(
    zone_texte,
    [
        Retour,
        Suppr,
        Gauche,
        Droite,
        SelGauche,
        SelDroite,
        Haut,
        Bas,
        SelHaut,
        SelBas,
        DebutTexte,
        FinTexte,
        SelDebutTexte,
        SelFinTexte,
        DebutLigne,
        FinLigne,
        SelDebutLigne,
        SelFinLigne,
        MotGauche,
        MotDroite,
        SelMotGauche,
        SelMotDroite,
        RetourMot,
        RetourLigne,
        ToutSelectionner,
        Copier,
        Couper,
        Coller,
        Annuler,
        Retablir,
        NouvelleLigne,
        Enregistrer,
        Abandonner,
        DouteSuivant,
        DoutePrecedent,
        Caracteres,
    ]
);

pub enum ZoneEvent {
    Enregistrer,
    Abandonner,
    Change,
}

// ---- Calculs purs ----------------------------------------------------------

/// Une ligne à l'écran. `debut` et `fin` sont des octets du contenu, la fin est exclue
/// et ne compte pas le retour à la ligne.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Ligne {
    pub debut: usize,
    pub fin: usize,
    pub para: usize,
    pub debut_para: usize,
    /// La ligne finit sur un repli, sans retour à la ligne dans le texte.
    pub douce: bool,
}

/// Lignes visibles du contenu. `coupes[p]` donne les replis du paragraphe `p`, en octets du paragraphe.
pub fn lignes_visibles(contenu: &str, coupes: &[Vec<usize>]) -> Vec<Ligne> {
    let mut out = vec![];
    let mut debut_para = 0;
    for (para, texte) in contenu.split('\n').enumerate() {
        let mut debut = 0;
        for &coupe in coupes.get(para).map(Vec::as_slice).unwrap_or_default() {
            if coupe > debut && coupe < texte.len() {
                out.push(Ligne { debut: debut_para + debut, fin: debut_para + coupe, para, debut_para, douce: true });
                debut = coupe;
            }
        }
        out.push(Ligne { debut: debut_para + debut, fin: debut_para + texte.len(), para, debut_para, douce: false });
        debut_para += texte.len() + 1;
    }
    out
}

/// Rang de la ligne visible qui porte l'index. Un index posé sur un repli appartient à la ligne suivante.
pub fn ligne_de(lignes: &[Ligne], index: usize) -> usize {
    lignes.iter().rposition(|l| l.debut <= index).unwrap_or(0)
}

/// Début du graphème précédent.
pub fn avant(contenu: &str, index: usize) -> usize {
    contenu.grapheme_indices(true).rev().find_map(|(i, _)| (i < index).then_some(i)).unwrap_or(0)
}

/// Début du graphème suivant.
pub fn apres(contenu: &str, index: usize) -> usize {
    contenu.grapheme_indices(true).find_map(|(i, _)| (i > index).then_some(i)).unwrap_or(contenu.len())
}

/// Garde l'index dans la ligne. Sur un repli, la fin de la ligne appartient à la suivante.
pub fn borner(contenu: &str, l: &Ligne, index: usize) -> usize {
    let i = index.clamp(l.debut, l.fin);
    if l.douce && i >= l.fin && l.fin > l.debut { avant(contenu, l.fin).max(l.debut) } else { i }
}

/// Index visé sur la ligne voisine (`d` vaut -1 ou 1). `None` au-delà du texte.
pub fn voisine(
    contenu: &str,
    lignes: &[Ligne],
    index: usize,
    d: isize,
    index_a: impl Fn(&Ligne) -> usize,
) -> Option<usize> {
    let rang = usize::try_from(ligne_de(lignes, index) as isize + d).ok()?;
    let cible = lignes.get(rang)?;
    Some(borner(contenu, cible, index_a(cible)))
}

fn est_mot(s: &str) -> bool {
    s.chars().any(char::is_alphanumeric)
}

/// Début du mot à gauche de l'index.
pub fn mot_precedent(contenu: &str, index: usize) -> usize {
    contenu
        .split_word_bound_indices()
        .rev()
        .find(|(i, m)| *i < index && est_mot(m))
        .map(|(i, _)| i)
        .unwrap_or(0)
}

/// Fin du mot à droite de l'index.
pub fn mot_suivant(contenu: &str, index: usize) -> usize {
    contenu
        .split_word_bound_indices()
        .find(|(i, m)| i + m.len() > index && est_mot(m))
        .map(|(i, m)| i + m.len())
        .unwrap_or(contenu.len())
}

/// Le mot (ou l'espace) qui porte l'index.
pub fn mot_autour(contenu: &str, index: usize) -> Range<usize> {
    contenu
        .split_word_bound_indices()
        .find(|(i, m)| *i <= index && index < i + m.len())
        .map(|(i, m)| i..i + m.len())
        .unwrap_or(index..index)
}

/// Le `[?]` suivant à partir de l'index, en repartant du début s'il n'y en a plus.
pub fn doute_suivant(contenu: &str, depuis: usize) -> Option<Range<usize>> {
    let depuis = depuis.min(contenu.len());
    contenu[depuis..]
        .find(DOUTE)
        .map(|i| depuis + i)
        .or_else(|| contenu.find(DOUTE))
        .map(|i| i..i + DOUTE.len())
}

/// Le `[?]` précédent avant l'index, en repartant de la fin s'il n'y en a plus.
pub fn doute_precedent(contenu: &str, jusque: usize) -> Option<Range<usize>> {
    contenu[..jusque.min(contenu.len())]
        .rfind(DOUTE)
        .or_else(|| contenu.rfind(DOUTE))
        .map(|i| i..i + DOUTE.len())
}

/// Plages des `[?]` d'un texte.
pub fn doutes(texte: &str) -> Vec<Range<usize>> {
    texte.match_indices(DOUTE).map(|(i, _)| i..i + DOUTE.len()).collect()
}

/// Tranches (longueur, doute, composition en cours) qui couvrent le contenu en entier.
pub fn tranches(contenu: &str, marque: Option<&Range<usize>>) -> Vec<(usize, bool, bool)> {
    let n = contenu.len();
    let d = doutes(contenu);
    let mut bornes = vec![0, n];
    for r in &d {
        bornes.extend([r.start, r.end]);
    }
    if let Some(m) = marque {
        bornes.extend([m.start.min(n), m.end.min(n)]);
    }
    bornes.sort_unstable();
    bornes.dedup();
    bornes
        .windows(2)
        .map(|w| {
            let dans = |r: &Range<usize>| r.start <= w[0] && w[1] <= r.end;
            (w[1] - w[0], d.iter().any(dans), marque.is_some_and(dans))
        })
        .collect()
}

pub fn vers_utf16(s: &str, octet: usize) -> usize {
    s.char_indices().take_while(|(i, _)| *i < octet).map(|(_, c)| c.len_utf16()).sum()
}

pub fn depuis_utf16(s: &str, utf16: usize) -> usize {
    let mut vu = 0;
    for (i, c) in s.char_indices() {
        if vu >= utf16 {
            return i;
        }
        vu += c.len_utf16();
    }
    s.len()
}

#[derive(Clone, Debug, PartialEq)]
pub struct Etat {
    pub contenu: String,
    pub sel: Range<usize>,
}

/// Annuler et rétablir. Les frappes qui se suivent forment un seul pas, coupé à chaque espace.
#[derive(Default)]
pub struct Historique {
    passes: Vec<Etat>,
    futurs: Vec<Etat>,
    suite: Option<usize>,
}

impl Historique {
    /// À appeler avant chaque changement. `frappe` donne la place et le texte d'une insertion simple.
    pub fn noter(&mut self, avant: Etat, frappe: Option<(usize, &str)>) {
        let groupe = match (frappe, self.suite) {
            (Some((place, texte)), Some(suite)) => place == suite && !texte.chars().any(char::is_whitespace),
            _ => false,
        };
        if !groupe {
            self.passes.push(avant);
            if self.passes.len() > PAS_MAX {
                self.passes.remove(0);
            }
        }
        self.futurs.clear();
        self.suite = frappe.map(|(place, texte)| place + texte.len());
    }

    /// Fin d'une composition (touche morte), la frappe suivante la prolonge.
    pub fn prolonger(&mut self, fin: usize) {
        self.suite = Some(fin);
    }

    /// Un déplacement du curseur ferme le pas en cours.
    pub fn couper(&mut self) {
        self.suite = None;
    }

    pub fn annuler(&mut self, courant: Etat) -> Option<Etat> {
        let e = self.passes.pop()?;
        self.futurs.push(courant);
        self.suite = None;
        Some(e)
    }

    pub fn retablir(&mut self, courant: Etat) -> Option<Etat> {
        let e = self.futurs.pop()?;
        self.passes.push(courant);
        self.suite = None;
        Some(e)
    }
}

// ---- Entité ------------------------------------------------------------------

/// Dernière mise en forme peinte, lue par les déplacements et la souris.
struct Forme {
    lignes: Vec<WrappedLine>,
    visibles: Vec<Ligne>,
    bornes: Bounds<Pixels>,
    hauteur: Pixels,
}

impl Forme {
    fn x(&self, l: &Ligne, index: usize) -> Pixels {
        let Some(p) = self.lignes.get(l.para) else {
            return px(0.);
        };
        let u = &p.unwrapped_layout;
        u.x_for_index(index.saturating_sub(l.debut_para)) - u.x_for_index(l.debut.saturating_sub(l.debut_para))
    }

    fn index_a(&self, l: &Ligne, x: Pixels) -> usize {
        let Some(p) = self.lignes.get(l.para) else {
            return l.debut;
        };
        let u = &p.unwrapped_layout;
        l.debut_para + u.closest_index_for_x(x + u.x_for_index(l.debut.saturating_sub(l.debut_para)))
    }

    fn haut(&self, rang: usize) -> Pixels {
        self.bornes.top() + self.hauteur * rang as f32
    }
}

pub struct ZoneTexte {
    focus: FocusHandle,
    contenu: String,
    sel: Range<usize>,
    inverse: bool,
    marque: Option<Range<usize>>,
    forme: Option<Forme>,
    glisse: bool,
    /// Abscisse gardée pendant une suite de ↑ et de ↓.
    colonne: Option<Pixels>,
    historique: Historique,
}

impl EventEmitter<ZoneEvent> for ZoneTexte {}

impl ZoneTexte {
    pub fn new(cx: &mut Context<Self>) -> Self {
        ZoneTexte {
            focus: cx.focus_handle(),
            contenu: String::new(),
            sel: 0..0,
            inverse: false,
            marque: None,
            forme: None,
            glisse: false,
            colonne: None,
            historique: Historique::default(),
        }
    }

    pub fn contenu(&self) -> &str {
        &self.contenu
    }

    /// Charge un texte. Le premier `[?]` est sélectionné, sinon le curseur va à la fin.
    pub fn ouvrir(&mut self, texte: &str) {
        self.contenu = texte.replace("\r\n", "\n").replace('\r', "\n");
        self.sel = doute_suivant(&self.contenu, 0).unwrap_or(self.contenu.len()..self.contenu.len());
        self.inverse = false;
        self.marque = None;
        self.forme = None;
        self.glisse = false;
        self.colonne = None;
        self.historique = Historique::default();
    }

    /// Remplace la sélection par un texte (collage, recette).
    pub fn inserer(&mut self, texte: &str, cx: &mut Context<Self>) {
        let texte = texte.replace("\r\n", "\n").replace('\r', "\n");
        self.remplacer(self.sel.clone(), &texte, cx);
    }

    fn etat(&self) -> Etat {
        Etat { contenu: self.contenu.clone(), sel: self.sel.clone() }
    }

    fn curseur(&self) -> usize {
        if self.inverse { self.sel.start } else { self.sel.end }
    }

    fn sur_borne(&self, index: usize) -> usize {
        let mut i = index.min(self.contenu.len());
        while !self.contenu.is_char_boundary(i) {
            i -= 1;
        }
        i
    }

    fn aller(&mut self, index: usize, etend: bool, cx: &mut Context<Self>) {
        let i = self.sur_borne(index);
        if etend {
            if self.inverse { self.sel.start = i } else { self.sel.end = i }
            if self.sel.end < self.sel.start {
                self.inverse = !self.inverse;
                self.sel = self.sel.end..self.sel.start;
            }
        } else {
            self.sel = i..i;
            self.inverse = false;
        }
        self.colonne = None;
        self.historique.couper();
        cx.notify();
    }

    fn choisir(&mut self, plage: Range<usize>, cx: &mut Context<Self>) {
        self.sel = self.sur_borne(plage.start)..self.sur_borne(plage.end);
        self.inverse = false;
        self.colonne = None;
        self.historique.couper();
        cx.notify();
    }

    fn remplacer(&mut self, plage: Range<usize>, texte: &str, cx: &mut Context<Self>) {
        let plage = self.sur_borne(plage.start)..self.sur_borne(plage.end);
        if plage.is_empty() && texte.is_empty() {
            return;
        }
        let frappe = (plage.is_empty() && !texte.is_empty()).then_some((plage.start, texte));
        self.historique.noter(self.etat(), frappe);
        self.contenu.replace_range(plage.clone(), texte);
        let fin = plage.start + texte.len();
        self.sel = fin..fin;
        self.inverse = false;
        self.marque = None;
        self.colonne = None;
        cx.emit(ZoneEvent::Change);
        cx.notify();
    }

    fn reprendre(&mut self, e: Etat, cx: &mut Context<Self>) {
        self.contenu = e.contenu;
        self.sel = self.sur_borne(e.sel.start)..self.sur_borne(e.sel.end);
        self.inverse = false;
        self.marque = None;
        self.colonne = None;
        cx.emit(ZoneEvent::Change);
        cx.notify();
    }

    /// Ligne visible du curseur, d'après la dernière mise en forme.
    fn ligne_courante(&self) -> Option<Ligne> {
        let f = self.forme.as_ref()?;
        f.visibles.get(ligne_de(&f.visibles, self.curseur())).copied()
    }

    fn vertical(&mut self, d: isize, etend: bool, cx: &mut Context<Self>) {
        let c = self.curseur();
        let Some((x, cible)) = self.forme.as_ref().and_then(|f| {
            let l = f.visibles.get(ligne_de(&f.visibles, c))?;
            let x = self.colonne.unwrap_or_else(|| f.x(l, c));
            let cible = voisine(&self.contenu, &f.visibles, c, d, |l| f.index_a(l, x));
            Some((x, cible.unwrap_or(if d < 0 { 0 } else { self.contenu.len() })))
        }) else {
            return;
        };
        self.aller(cible, etend, cx);
        self.colonne = Some(x);
    }

    fn bord_de_ligne(&mut self, fin: bool, etend: bool, cx: &mut Context<Self>) {
        let cible = match self.ligne_courante() {
            Some(l) if fin => borner(&self.contenu, &l, l.fin),
            Some(l) => l.debut,
            None if fin => self.contenu.len(),
            None => 0,
        };
        self.aller(cible, etend, cx);
    }

    fn index_a_la_position(&self, p: Point<Pixels>) -> usize {
        let Some(f) = self.forme.as_ref().filter(|f| !f.visibles.is_empty()) else {
            return self.contenu.len();
        };
        let y = (p.y - f.bornes.top()).max(px(0.));
        let rang = ((y / f.hauteur) as usize).min(f.visibles.len() - 1);
        let l = &f.visibles[rang];
        self.sur_borne(borner(&self.contenu, l, f.index_a(l, p.x - f.bornes.left())))
    }

    fn runs(&self, window: &Window) -> Vec<TextRun> {
        let style = window.text_style();
        let t = crate::theme::current();
        tranches(&self.contenu, self.marque.as_ref())
            .into_iter()
            .map(|(len, doute, marque)| TextRun {
                len,
                font: style.font(),
                color: if doute { rgb(t.warn).into() } else { style.color },
                background_color: None,
                underline: marque.then(|| UnderlineStyle { color: Some(style.color), thickness: px(1.), wavy: false }),
                strikethrough: None,
            })
            .collect()
    }

    // ---- Actions -----------------------------------------------------------

    fn retour(&mut self, _: &Retour, _: &mut Window, cx: &mut Context<Self>) {
        let plage = if self.sel.is_empty() { avant(&self.contenu, self.sel.start)..self.sel.start } else { self.sel.clone() };
        self.remplacer(plage, "", cx);
    }

    fn suppr(&mut self, _: &Suppr, _: &mut Window, cx: &mut Context<Self>) {
        let plage = if self.sel.is_empty() { self.sel.start..apres(&self.contenu, self.sel.start) } else { self.sel.clone() };
        self.remplacer(plage, "", cx);
    }

    fn retour_mot(&mut self, _: &RetourMot, _: &mut Window, cx: &mut Context<Self>) {
        let plage = if self.sel.is_empty() { mot_precedent(&self.contenu, self.sel.start)..self.sel.start } else { self.sel.clone() };
        self.remplacer(plage, "", cx);
    }

    fn retour_ligne(&mut self, _: &RetourLigne, _: &mut Window, cx: &mut Context<Self>) {
        let debut = self.ligne_courante().map(|l| l.debut).unwrap_or(0);
        let plage = if self.sel.is_empty() { debut.min(self.sel.start)..self.sel.start } else { self.sel.clone() };
        self.remplacer(plage, "", cx);
    }

    fn gauche(&mut self, _: &Gauche, _: &mut Window, cx: &mut Context<Self>) {
        let i = if self.sel.is_empty() { avant(&self.contenu, self.sel.start) } else { self.sel.start };
        self.aller(i, false, cx);
    }

    fn droite(&mut self, _: &Droite, _: &mut Window, cx: &mut Context<Self>) {
        let i = if self.sel.is_empty() { apres(&self.contenu, self.sel.end) } else { self.sel.end };
        self.aller(i, false, cx);
    }

    fn sel_gauche(&mut self, _: &SelGauche, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(avant(&self.contenu, self.curseur()), true, cx);
    }

    fn sel_droite(&mut self, _: &SelDroite, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(apres(&self.contenu, self.curseur()), true, cx);
    }

    fn haut(&mut self, _: &Haut, _: &mut Window, cx: &mut Context<Self>) {
        self.vertical(-1, false, cx);
    }

    fn bas(&mut self, _: &Bas, _: &mut Window, cx: &mut Context<Self>) {
        self.vertical(1, false, cx);
    }

    fn sel_haut(&mut self, _: &SelHaut, _: &mut Window, cx: &mut Context<Self>) {
        self.vertical(-1, true, cx);
    }

    fn sel_bas(&mut self, _: &SelBas, _: &mut Window, cx: &mut Context<Self>) {
        self.vertical(1, true, cx);
    }

    fn debut_texte(&mut self, _: &DebutTexte, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(0, false, cx);
    }

    fn fin_texte(&mut self, _: &FinTexte, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(self.contenu.len(), false, cx);
    }

    fn sel_debut_texte(&mut self, _: &SelDebutTexte, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(0, true, cx);
    }

    fn sel_fin_texte(&mut self, _: &SelFinTexte, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(self.contenu.len(), true, cx);
    }

    fn debut_ligne(&mut self, _: &DebutLigne, _: &mut Window, cx: &mut Context<Self>) {
        self.bord_de_ligne(false, false, cx);
    }

    fn fin_ligne(&mut self, _: &FinLigne, _: &mut Window, cx: &mut Context<Self>) {
        self.bord_de_ligne(true, false, cx);
    }

    fn sel_debut_ligne(&mut self, _: &SelDebutLigne, _: &mut Window, cx: &mut Context<Self>) {
        self.bord_de_ligne(false, true, cx);
    }

    fn sel_fin_ligne(&mut self, _: &SelFinLigne, _: &mut Window, cx: &mut Context<Self>) {
        self.bord_de_ligne(true, true, cx);
    }

    fn mot_gauche(&mut self, _: &MotGauche, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(mot_precedent(&self.contenu, self.curseur()), false, cx);
    }

    fn mot_droite(&mut self, _: &MotDroite, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(mot_suivant(&self.contenu, self.curseur()), false, cx);
    }

    fn sel_mot_gauche(&mut self, _: &SelMotGauche, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(mot_precedent(&self.contenu, self.curseur()), true, cx);
    }

    fn sel_mot_droite(&mut self, _: &SelMotDroite, _: &mut Window, cx: &mut Context<Self>) {
        self.aller(mot_suivant(&self.contenu, self.curseur()), true, cx);
    }

    fn tout_selectionner(&mut self, _: &ToutSelectionner, _: &mut Window, cx: &mut Context<Self>) {
        self.choisir(0..self.contenu.len(), cx);
    }

    fn copier(&mut self, _: &Copier, _: &mut Window, cx: &mut Context<Self>) {
        if !self.sel.is_empty() {
            cx.write_to_clipboard(ClipboardItem::new_string(self.contenu[self.sel.clone()].to_string()));
        }
    }

    fn couper(&mut self, _: &Couper, _: &mut Window, cx: &mut Context<Self>) {
        if !self.sel.is_empty() {
            cx.write_to_clipboard(ClipboardItem::new_string(self.contenu[self.sel.clone()].to_string()));
            self.remplacer(self.sel.clone(), "", cx);
        }
    }

    fn coller(&mut self, _: &Coller, _: &mut Window, cx: &mut Context<Self>) {
        if let Some(texte) = cx.read_from_clipboard().and_then(|p| p.text()) {
            self.inserer(&texte, cx);
        }
    }

    fn annuler(&mut self, _: &Annuler, _: &mut Window, cx: &mut Context<Self>) {
        if let Some(e) = self.historique.annuler(self.etat()) {
            self.reprendre(e, cx);
        }
    }

    fn retablir(&mut self, _: &Retablir, _: &mut Window, cx: &mut Context<Self>) {
        if let Some(e) = self.historique.retablir(self.etat()) {
            self.reprendre(e, cx);
        }
    }

    fn nouvelle_ligne(&mut self, _: &NouvelleLigne, _: &mut Window, cx: &mut Context<Self>) {
        self.remplacer(self.sel.clone(), "\n", cx);
    }

    fn enregistrer(&mut self, _: &Enregistrer, _: &mut Window, cx: &mut Context<Self>) {
        cx.emit(ZoneEvent::Enregistrer);
    }

    fn abandonner(&mut self, _: &Abandonner, _: &mut Window, cx: &mut Context<Self>) {
        cx.emit(ZoneEvent::Abandonner);
    }

    fn doute_suivant(&mut self, _: &DouteSuivant, _: &mut Window, cx: &mut Context<Self>) {
        if let Some(r) = doute_suivant(&self.contenu, self.sel.end) {
            self.choisir(r, cx);
        }
    }

    fn doute_precedent(&mut self, _: &DoutePrecedent, _: &mut Window, cx: &mut Context<Self>) {
        if let Some(r) = doute_precedent(&self.contenu, self.sel.start) {
            self.choisir(r, cx);
        }
    }

    fn caracteres(&mut self, _: &Caracteres, window: &mut Window, _: &mut Context<Self>) {
        window.show_character_palette();
    }

    fn souris_bas(&mut self, ev: &MouseDownEvent, _: &mut Window, cx: &mut Context<Self>) {
        let i = self.index_a_la_position(ev.position);
        if ev.click_count >= 2 {
            self.choisir(mot_autour(&self.contenu, i), cx);
            return;
        }
        self.glisse = true;
        self.aller(i, ev.modifiers.shift, cx);
    }

    fn souris_haut(&mut self, _: &MouseUpEvent, _: &mut Window, _: &mut Context<Self>) {
        self.glisse = false;
    }

    fn souris_bouge(&mut self, ev: &MouseMoveEvent, _: &mut Window, cx: &mut Context<Self>) {
        if self.glisse {
            self.aller(self.index_a_la_position(ev.position), true, cx);
        }
    }

    fn plage_depuis_utf16(&self, r: &Range<usize>) -> Range<usize> {
        depuis_utf16(&self.contenu, r.start)..depuis_utf16(&self.contenu, r.end)
    }

    fn plage_vers_utf16(&self, r: &Range<usize>) -> Range<usize> {
        vers_utf16(&self.contenu, r.start)..vers_utf16(&self.contenu, r.end)
    }
}

impl EntityInputHandler for ZoneTexte {
    fn text_for_range(
        &mut self,
        range_utf16: Range<usize>,
        actual_range: &mut Option<Range<usize>>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<String> {
        let plage = self.plage_depuis_utf16(&range_utf16);
        actual_range.replace(self.plage_vers_utf16(&plage));
        Some(self.contenu[plage].to_string())
    }

    fn selected_text_range(&mut self, _: bool, _: &mut Window, _: &mut Context<Self>) -> Option<UTF16Selection> {
        Some(UTF16Selection { range: self.plage_vers_utf16(&self.sel), reversed: self.inverse })
    }

    fn marked_text_range(&self, _: &mut Window, _: &mut Context<Self>) -> Option<Range<usize>> {
        self.marque.as_ref().map(|r| self.plage_vers_utf16(r))
    }

    fn unmark_text(&mut self, _: &mut Window, _: &mut Context<Self>) {
        self.marque = None;
    }

    fn replace_text_in_range(
        &mut self,
        range_utf16: Option<Range<usize>>,
        texte: &str,
        _: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let plage = range_utf16
            .as_ref()
            .map(|r| self.plage_depuis_utf16(r))
            .or(self.marque.clone())
            .unwrap_or(self.sel.clone());
        if self.marque.is_none() {
            return self.remplacer(plage, texte, cx);
        }
        // Fin d'une composition : l'état d'avant a été noté à son début.
        self.contenu.replace_range(plage.clone(), texte);
        let fin = plage.start + texte.len();
        self.sel = fin..fin;
        self.inverse = false;
        self.marque = None;
        self.colonne = None;
        self.historique.prolonger(fin);
        cx.emit(ZoneEvent::Change);
        cx.notify();
    }

    fn replace_and_mark_text_in_range(
        &mut self,
        range_utf16: Option<Range<usize>>,
        texte: &str,
        sel_utf16: Option<Range<usize>>,
        _: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let plage = range_utf16
            .as_ref()
            .map(|r| self.plage_depuis_utf16(r))
            .or(self.marque.clone())
            .unwrap_or(self.sel.clone());
        if self.marque.is_none() {
            self.historique.noter(self.etat(), None);
        }
        self.contenu.replace_range(plage.clone(), texte);
        let fin = plage.start + texte.len();
        self.marque = (!texte.is_empty()).then_some(plage.start..fin);
        self.sel = sel_utf16
            .map(|r| plage.start + depuis_utf16(texte, r.start)..plage.start + depuis_utf16(texte, r.end))
            .unwrap_or(fin..fin);
        self.inverse = false;
        self.colonne = None;
        cx.emit(ZoneEvent::Change);
        cx.notify();
    }

    fn bounds_for_range(
        &mut self,
        range_utf16: Range<usize>,
        _: Bounds<Pixels>,
        _: &mut Window,
        _: &mut Context<Self>,
    ) -> Option<Bounds<Pixels>> {
        let plage = self.plage_depuis_utf16(&range_utf16);
        let f = self.forme.as_ref()?;
        let rang = ligne_de(&f.visibles, plage.start);
        let l = f.visibles.get(rang)?;
        let x = f.bornes.left() + f.x(l, plage.start);
        let largeur = (f.x(l, plage.end.min(l.fin)) - f.x(l, plage.start)).max(px(2.));
        Some(Bounds::new(point(x, f.haut(rang)), size(largeur, f.hauteur)))
    }

    fn character_index_for_point(&mut self, p: Point<Pixels>, _: &mut Window, _: &mut Context<Self>) -> Option<usize> {
        Some(vers_utf16(&self.contenu, self.index_a_la_position(p)))
    }
}

// ---- Élément -------------------------------------------------------------------

struct ZoneElement {
    zone: Entity<ZoneTexte>,
}

struct Peinture {
    forme: Forme,
    selection: Vec<PaintQuad>,
    curseur: Option<PaintQuad>,
}

impl IntoElement for ZoneElement {
    type Element = Self;

    fn into_element(self) -> Self::Element {
        self
    }
}

impl Element for ZoneElement {
    type RequestLayoutState = ();
    type PrepaintState = Option<Peinture>;

    fn id(&self) -> Option<ElementId> {
        None
    }

    fn source_location(&self) -> Option<&'static core::panic::Location<'static>> {
        None
    }

    fn request_layout(
        &mut self,
        _: Option<&GlobalElementId>,
        _: Option<&gpui::InspectorElementId>,
        window: &mut Window,
        cx: &mut App,
    ) -> (LayoutId, Self::RequestLayoutState) {
        let zone = self.zone.read(cx);
        let texte: SharedString = zone.contenu.clone().into();
        let runs = zone.runs(window);
        let taille = window.text_style().font_size.to_pixels(window.rem_size());
        let hauteur = window.line_height();
        let mut style = Style::default();
        style.size.width = relative(1.).into();
        // La hauteur dépend de la largeur : une ligne visible par repli, plus une par paragraphe.
        let id = window.request_measured_layout(style, move |connu, dispo, window, _| {
            let largeur = connu.width.or(match dispo.width {
                AvailableSpace::Definite(l) => Some(l),
                _ => None,
            });
            let n = window
                .text_system()
                .shape_text(texte.clone(), taille, &runs, largeur, None)
                .map(|ls| ls.iter().map(|l| l.wrap_boundaries().len() + 1).sum::<usize>())
                .unwrap_or(1);
            size(largeur.unwrap_or(px(0.)), hauteur * n.max(1) as f32)
        });
        (id, ())
    }

    fn prepaint(
        &mut self,
        _: Option<&GlobalElementId>,
        _: Option<&gpui::InspectorElementId>,
        bounds: Bounds<Pixels>,
        _: &mut Self::RequestLayoutState,
        window: &mut Window,
        cx: &mut App,
    ) -> Self::PrepaintState {
        let zone = self.zone.read(cx);
        let runs = zone.runs(window);
        let taille = window.text_style().font_size.to_pixels(window.rem_size());
        let hauteur = window.line_height();
        let lignes: Vec<WrappedLine> = window
            .text_system()
            .shape_text(zone.contenu.clone().into(), taille, &runs, Some(bounds.size.width), None)
            .ok()?
            .into_vec();
        let coupes: Vec<Vec<usize>> = lignes
            .iter()
            .map(|l| {
                l.wrap_boundaries()
                    .iter()
                    .filter_map(|b| l.runs().get(b.run_ix)?.glyphs.get(b.glyph_ix).map(|g| g.index))
                    .collect()
            })
            .collect();
        let forme = Forme { visibles: lignes_visibles(&zone.contenu, &coupes), lignes, bornes: bounds, hauteur };

        let accent = crate::theme::current().accent;
        let sel = zone.sel.clone();
        let mut selection = vec![];
        if !sel.is_empty() {
            for (rang, l) in forme.visibles.iter().enumerate() {
                if sel.start > l.fin || sel.end < l.debut || (l.douce && sel.start >= l.fin) {
                    continue;
                }
                let x1 = forme.x(l, sel.start.max(l.debut));
                // Un retour à la ligne pris dans la sélection se voit par un petit débord.
                let x2 = forme.x(l, sel.end.min(l.fin)) + if sel.end > l.fin && !l.douce { px(6.) } else { px(0.) };
                if x2 > x1 {
                    selection.push(fill(
                        Bounds::new(point(bounds.left() + x1, forme.haut(rang)), size(x2 - x1, hauteur)),
                        rgba((accent << 8) | 0x40),
                    ));
                }
            }
        }
        let c = zone.curseur();
        let rang = ligne_de(&forme.visibles, c);
        let curseur = forme.visibles.get(rang).filter(|_| sel.is_empty()).map(|l| {
            fill(
                Bounds::new(point(bounds.left() + forme.x(l, c), forme.haut(rang)), size(px(2.), hauteur)),
                rgb(accent),
            )
        });
        Some(Peinture { forme, selection, curseur })
    }

    fn paint(
        &mut self,
        _: Option<&GlobalElementId>,
        _: Option<&gpui::InspectorElementId>,
        bounds: Bounds<Pixels>,
        _: &mut Self::RequestLayoutState,
        prepaint: &mut Self::PrepaintState,
        window: &mut Window,
        cx: &mut App,
    ) {
        let focus = self.zone.read(cx).focus.clone();
        window.handle_input(&focus, ElementInputHandler::new(bounds, self.zone.clone()), cx);
        let Some(Peinture { forme, selection, curseur }) = prepaint.take() else {
            return;
        };
        for q in selection {
            window.paint_quad(q);
        }
        let mut y = bounds.top();
        for l in &forme.lignes {
            let _ = l.paint(point(bounds.left(), y), forme.hauteur, TextAlign::Left, None, window, cx);
            y += forme.hauteur * (l.wrap_boundaries().len() + 1) as f32;
        }
        if focus.is_focused(window)
            && let Some(q) = curseur
        {
            window.paint_quad(q);
        }
        self.zone.update(cx, |z, _| z.forme = Some(forme));
    }
}

impl Render for ZoneTexte {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        div()
            .w_full()
            .key_context("ZoneTexte")
            .track_focus(&self.focus)
            .cursor(CursorStyle::IBeam)
            .on_action(cx.listener(Self::retour))
            .on_action(cx.listener(Self::suppr))
            .on_action(cx.listener(Self::retour_mot))
            .on_action(cx.listener(Self::retour_ligne))
            .on_action(cx.listener(Self::gauche))
            .on_action(cx.listener(Self::droite))
            .on_action(cx.listener(Self::sel_gauche))
            .on_action(cx.listener(Self::sel_droite))
            .on_action(cx.listener(Self::haut))
            .on_action(cx.listener(Self::bas))
            .on_action(cx.listener(Self::sel_haut))
            .on_action(cx.listener(Self::sel_bas))
            .on_action(cx.listener(Self::debut_texte))
            .on_action(cx.listener(Self::fin_texte))
            .on_action(cx.listener(Self::sel_debut_texte))
            .on_action(cx.listener(Self::sel_fin_texte))
            .on_action(cx.listener(Self::debut_ligne))
            .on_action(cx.listener(Self::fin_ligne))
            .on_action(cx.listener(Self::sel_debut_ligne))
            .on_action(cx.listener(Self::sel_fin_ligne))
            .on_action(cx.listener(Self::mot_gauche))
            .on_action(cx.listener(Self::mot_droite))
            .on_action(cx.listener(Self::sel_mot_gauche))
            .on_action(cx.listener(Self::sel_mot_droite))
            .on_action(cx.listener(Self::tout_selectionner))
            .on_action(cx.listener(Self::copier))
            .on_action(cx.listener(Self::couper))
            .on_action(cx.listener(Self::coller))
            .on_action(cx.listener(Self::annuler))
            .on_action(cx.listener(Self::retablir))
            .on_action(cx.listener(Self::nouvelle_ligne))
            .on_action(cx.listener(Self::enregistrer))
            .on_action(cx.listener(Self::abandonner))
            .on_action(cx.listener(Self::doute_suivant))
            .on_action(cx.listener(Self::doute_precedent))
            .on_action(cx.listener(Self::caracteres))
            .on_mouse_down(MouseButton::Left, cx.listener(Self::souris_bas))
            .on_mouse_up(MouseButton::Left, cx.listener(Self::souris_haut))
            .on_mouse_up_out(MouseButton::Left, cx.listener(Self::souris_haut))
            .on_mouse_move(cx.listener(Self::souris_bouge))
            .text_size(px(TAILLE))
            .line_height(px(INTERLIGNE))
            .child(ZoneElement { zone: cx.entity() })
    }
}

impl Focusable for ZoneTexte {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus.clone()
    }
}

pub fn bindings() -> Vec<KeyBinding> {
    let c = Some("ZoneTexte");
    vec![
        KeyBinding::new("backspace", Retour, c),
        KeyBinding::new("shift-backspace", Retour, c),
        KeyBinding::new("delete", Suppr, c),
        KeyBinding::new("alt-backspace", RetourMot, c),
        KeyBinding::new("cmd-backspace", RetourLigne, c),
        KeyBinding::new("left", Gauche, c),
        KeyBinding::new("right", Droite, c),
        KeyBinding::new("shift-left", SelGauche, c),
        KeyBinding::new("shift-right", SelDroite, c),
        KeyBinding::new("up", Haut, c),
        KeyBinding::new("down", Bas, c),
        KeyBinding::new("shift-up", SelHaut, c),
        KeyBinding::new("shift-down", SelBas, c),
        KeyBinding::new("cmd-up", DebutTexte, c),
        KeyBinding::new("cmd-down", FinTexte, c),
        KeyBinding::new("cmd-shift-up", SelDebutTexte, c),
        KeyBinding::new("cmd-shift-down", SelFinTexte, c),
        KeyBinding::new("cmd-left", DebutLigne, c),
        KeyBinding::new("cmd-right", FinLigne, c),
        KeyBinding::new("home", DebutLigne, c),
        KeyBinding::new("end", FinLigne, c),
        KeyBinding::new("cmd-shift-left", SelDebutLigne, c),
        KeyBinding::new("cmd-shift-right", SelFinLigne, c),
        KeyBinding::new("shift-home", SelDebutLigne, c),
        KeyBinding::new("shift-end", SelFinLigne, c),
        KeyBinding::new("alt-left", MotGauche, c),
        KeyBinding::new("alt-right", MotDroite, c),
        KeyBinding::new("alt-shift-left", SelMotGauche, c),
        KeyBinding::new("alt-shift-right", SelMotDroite, c),
        KeyBinding::new("cmd-a", ToutSelectionner, c),
        KeyBinding::new("cmd-c", Copier, c),
        KeyBinding::new("cmd-x", Couper, c),
        KeyBinding::new("cmd-v", Coller, c),
        KeyBinding::new("cmd-z", Annuler, c),
        KeyBinding::new("cmd-shift-z", Retablir, c),
        KeyBinding::new("enter", NouvelleLigne, c),
        KeyBinding::new("shift-enter", NouvelleLigne, c),
        KeyBinding::new("cmd-enter", Enregistrer, c),
        KeyBinding::new("escape", Abandonner, c),
        KeyBinding::new("tab", DouteSuivant, c),
        KeyBinding::new("shift-tab", DoutePrecedent, c),
        KeyBinding::new("ctrl-cmd-space", Caracteres, c),
    ]
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Lignes d'un texte replié tous les `largeur` octets (chasse fixe, texte ASCII).
    fn replie(contenu: &str, largeur: usize) -> Vec<Ligne> {
        let coupes: Vec<Vec<usize>> =
            contenu.split('\n').map(|p| (1..).map(|k| k * largeur).take_while(|c| *c < p.len()).collect()).collect();
        lignes_visibles(contenu, &coupes)
    }

    fn colonne(lignes: &[Ligne], index: usize) -> usize {
        index - lignes[ligne_de(lignes, index)].debut
    }

    fn bouge(contenu: &str, lignes: &[Ligne], index: usize, d: isize) -> Option<usize> {
        let col = colonne(lignes, index);
        voisine(contenu, lignes, index, d, |l| l.debut + col)
    }

    #[test]
    fn lignes_sans_repli() {
        let l = lignes_visibles("ab\n\ncde", &[]);
        assert_eq!(l.len(), 3);
        assert_eq!((l[0].debut, l[0].fin), (0, 2));
        assert_eq!((l[1].debut, l[1].fin), (3, 3));
        assert_eq!((l[2].debut, l[2].fin, l[2].debut_para), (4, 7, 4));
        assert!(l.iter().all(|l| !l.douce));
    }

    #[test]
    fn lignes_avec_replis() {
        let l = replie("abcdefgh\nij", 3);
        let plages: Vec<(usize, usize, bool)> = l.iter().map(|l| (l.debut, l.fin, l.douce)).collect();
        assert_eq!(plages, vec![(0, 3, true), (3, 6, true), (6, 8, false), (9, 11, false)]);
        assert_eq!(l[3].para, 1);
    }

    #[test]
    fn texte_vide_et_retour_final() {
        assert_eq!(lignes_visibles("", &[]).len(), 1);
        let l = lignes_visibles("ab\n", &[]);
        assert_eq!((l[1].debut, l[1].fin), (3, 3));
    }

    #[test]
    fn index_sur_un_repli_va_a_la_ligne_suivante() {
        let l = replie("abcdefgh", 3);
        assert_eq!(ligne_de(&l, 2), 0);
        assert_eq!(ligne_de(&l, 3), 1);
        assert_eq!(ligne_de(&l, 8), 2);
        // Un retour à la ligne garde sa fin sur la ligne qui le porte.
        let l = lignes_visibles("ab\ncd", &[]);
        assert_eq!(ligne_de(&l, 2), 0);
        assert_eq!(ligne_de(&l, 3), 1);
    }

    #[test]
    fn monter_et_descendre() {
        let texte = "abcdefgh\nij";
        let l = replie(texte, 3);
        assert_eq!(bouge(texte, &l, 1, 1), Some(4));
        assert_eq!(bouge(texte, &l, 4, 1), Some(7));
        assert_eq!(bouge(texte, &l, 7, 1), Some(10));
        assert_eq!(bouge(texte, &l, 10, -1), Some(7));
        assert_eq!(bouge(texte, &l, 1, -1), None);
        assert_eq!(bouge(texte, &l, 10, 1), None);
    }

    #[test]
    fn ligne_voisine_plus_courte() {
        let texte = "abcdef\ngh\nijklmn";
        let l = lignes_visibles(texte, &[]);
        assert_eq!(bouge(texte, &l, 5, 1), Some(9));
        // La fin d'une ligne repliée reste sur cette ligne.
        let l = replie("abcdef", 3);
        assert_eq!(voisine("abcdef", &l, 5, -1, |l| l.fin), Some(2));
    }

    #[test]
    fn mots_avec_accents() {
        let t = "Rappeler Me Durand, réf. P-104";
        assert_eq!(mot_suivant(t, 0), 8);
        assert_eq!(mot_suivant(t, 8), 11);
        assert_eq!(mot_precedent(t, 11), 9);
        assert_eq!(mot_precedent(t, t.len()), t.len() - 3);
        assert_eq!(mot_precedent(t, 0), 0);
        assert_eq!(mot_suivant(t, t.len()), t.len());
        let r = mot_autour(t, 21);
        assert_eq!(&t[r], "réf");
    }

    #[test]
    fn graphemes() {
        let t = "été";
        assert_eq!(apres(t, 0), 2);
        assert_eq!(avant(t, 2), 0);
        assert_eq!(avant(t, 0), 0);
        assert_eq!(apres(t, t.len()), t.len());
    }

    #[test]
    fn doutes_en_boucle() {
        let t = "voir [?] avant le [?] mars";
        assert_eq!(doute_suivant(t, 0), Some(5..8));
        assert_eq!(doute_suivant(t, 8), Some(18..21));
        assert_eq!(doute_suivant(t, 21), Some(5..8));
        assert_eq!(doute_precedent(t, 18), Some(5..8));
        assert_eq!(doute_precedent(t, 5), Some(18..21));
        assert_eq!(doute_suivant("rien", 0), None);
    }

    #[test]
    fn tranches_couvrent_le_contenu() {
        let t = "é [?]\nfin";
        let tr = tranches(t, None);
        assert_eq!(tr.iter().map(|t| t.0).sum::<usize>(), t.len());
        assert_eq!(tr, vec![(3, false, false), (3, true, false), (4, false, false)]);
        let tr = tranches("abc", Some(&(1..2)));
        assert_eq!(tr, vec![(1, false, false), (1, false, true), (1, false, false)]);
        assert!(tranches("", None).is_empty());
    }

    #[test]
    fn utf16() {
        let t = "é😀a";
        assert_eq!(vers_utf16(t, 2), 1);
        assert_eq!(vers_utf16(t, 6), 3);
        assert_eq!(depuis_utf16(t, 1), 2);
        assert_eq!(depuis_utf16(t, 3), 6);
        assert_eq!(depuis_utf16(t, 99), t.len());
    }

    #[test]
    fn historique_groupe_les_frappes() {
        let e = |s: &str| Etat { contenu: s.into(), sel: s.len()..s.len() };
        let mut h = Historique::default();
        h.noter(e(""), Some((0, "a")));
        h.noter(e("a"), Some((1, "b")));
        h.noter(e("ab"), Some((2, " ")));
        h.noter(e("ab "), Some((3, "c")));
        assert_eq!(h.annuler(e("ab c")), Some(e("ab")));
        assert_eq!(h.annuler(e("ab")), Some(e("")));
        assert_eq!(h.annuler(e("")), None);
        assert_eq!(h.retablir(e("")), Some(e("ab")));
        assert_eq!(h.retablir(e("ab")), Some(e("ab c")));
        assert_eq!(h.retablir(e("ab c")), None);
    }

    #[test]
    fn historique_coupe_au_deplacement() {
        let e = |s: &str| Etat { contenu: s.into(), sel: 0..0 };
        let mut h = Historique::default();
        h.noter(e(""), Some((0, "a")));
        h.couper();
        h.noter(e("a"), Some((1, "b")));
        assert_eq!(h.annuler(e("ab")), Some(e("a")));
        // Une suppression forme toujours son propre pas.
        h.noter(e("a"), None);
        assert_eq!(h.retablir(e("")), None);
    }
}
