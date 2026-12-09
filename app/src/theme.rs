//! Palette claire et sombre de l'app, accent bleu unique, rouge réservé aux alertes.

use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Theme {
    pub page: u32,
    pub sidebar: u32,
    pub hover: u32,
    pub line: u32,
    pub muted: u32,
    pub ink: u32,
    pub accent: u32,
    pub on_accent: u32,
    pub danger: u32,
    pub warn: u32,
    pub ok: u32,
    pub sel: u32,
    pub sel_ink: u32,
    pub bandeau: u32,
    pub bandeau_line: u32,
}

pub const CLAIR: Theme = Theme {
    page: 0xffffff,
    sidebar: 0xeef1f5,
    hover: 0xf1f3f7,
    line: 0xe3e5ea,
    muted: 0x666a73,
    ink: 0x1d1d1f,
    accent: 0x2f6fed,
    on_accent: 0xffffff,
    danger: 0xd93a2f,
    warn: 0xa85a00,
    ok: 0x2f6f2b,
    sel: 0xdbe7ff,
    sel_ink: 0x12336f,
    bandeau: 0xf2f6ff,
    bandeau_line: 0xcfdcf7,
};

pub const SOMBRE: Theme = Theme {
    page: 0x16181d,
    sidebar: 0x1c1f26,
    hover: 0x23262e,
    line: 0x2c303a,
    muted: 0x9a9ea8,
    ink: 0xeceef2,
    accent: 0x6f9cf5,
    on_accent: 0x16181d,
    danger: 0xf0736a,
    warn: 0xff9f0a,
    ok: 0x7fbf7a,
    sel: 0x26375c,
    sel_ink: 0xdbe7ff,
    bandeau: 0x1b2233,
    bandeau_line: 0x2c3a5c,
};

static SOMBRE_SYSTEME: AtomicBool = AtomicBool::new(false);
/// 0 = suit le système, 1 = clair, 2 = sombre.
static APPARENCE: AtomicU8 = AtomicU8::new(0);

pub fn set_dark(dark: bool) {
    SOMBRE_SYSTEME.store(dark, Ordering::Relaxed);
}

pub fn set_apparence(nom: &str) {
    let v = match nom {
        "clair" => 1,
        "sombre" => 2,
        _ => 0,
    };
    APPARENCE.store(v, Ordering::Relaxed);
}

pub fn current() -> Theme {
    let sombre = match APPARENCE.load(Ordering::Relaxed) {
        1 => false,
        2 => true,
        _ => SOMBRE_SYSTEME.load(Ordering::Relaxed),
    };
    if sombre { SOMBRE } else { CLAIR }
}
