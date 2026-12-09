"""Scans et photos de notes papier.

Chaque fichier déposé est copié dans `originaux/` (ditto), jamais déplacé ni modifié
à sa place d'origine. Le traitement porte sur la copie.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from ..pages import enregistrer_page

log = logging.getLogger("trifold.papier")

EXT_IMAGES = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff"}
EXT_PDF = {".pdf"}
SEUIL_VIDE = 0.002  # part de pixels d'encre sous laquelle une page est blanche


# --- Lecture du fichier ----------------------------------------------------------

def sha(fichier: Path) -> str:
    h = hashlib.sha256()
    with open(fichier, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def stable(fichier: Path, age_min: float = 5.0) -> bool:
    """Fichier entièrement écrit (taille stable, dernière écriture ancienne de quelques secondes)."""
    try:
        s1 = fichier.stat()
        if time.time() - s1.st_mtime < age_min:
            return False
        time.sleep(0.5)
        return fichier.stat().st_size == s1.st_size and s1.st_size > 0
    except FileNotFoundError:
        return False


def ouvrir_image(fichier: Path) -> Image.Image:
    if fichier.suffix.lower() in {".heic", ".heif"}:
        with tempfile.TemporaryDirectory() as t:
            sortie = Path(t) / "img.jpg"
            subprocess.run(["sips", "-s", "format", "jpeg", str(fichier), "--out", str(sortie)],
                           capture_output=True, check=True, timeout=60)
            img = Image.open(sortie)
            img.load()
            exif = _exif_brut(fichier)
            img.info["trifold_exif"] = exif
            return img
    img = Image.open(fichier)
    img.load()
    img.info["trifold_exif"] = _exif_pil(img)
    return img


def _exif_pil(img: Image.Image) -> dict:
    try:
        ex = img.getexif()
    except Exception:
        return {}
    sortie = {}
    sub = ex.get_ifd(0x8769) if ex else {}
    date = sub.get(0x9003) or ex.get(0x0132)
    if date:
        sortie["date"] = str(date)
    gps = ex.get_ifd(0x8825) if ex else {}
    if gps and 2 in gps and 4 in gps:
        def deg(v):
            d, m, s = (float(x) for x in v)
            return d + m / 60 + s / 3600
        lat, lon = deg(gps[2]), deg(gps[4])
        if gps.get(1) == "S":
            lat = -lat
        if gps.get(3) == "W":
            lon = -lon
        sortie["lat"], sortie["lon"] = lat, lon
    return sortie


def _exif_brut(fichier: Path) -> dict:
    """HEIC, lu par mdls (métadonnées Spotlight), faute de lecteur HEIC dans Pillow."""
    r = subprocess.run(["mdls", "-name", "kMDItemContentCreationDate", "-name", "kMDItemLatitude",
                        "-name", "kMDItemLongitude", str(fichier)], capture_output=True, text=True, timeout=30)
    sortie = {}
    for ligne in r.stdout.splitlines():
        cle, _, val = ligne.partition("=")
        val = val.strip()
        if val in ("(null)", ""):
            continue
        if "CreationDate" in cle:
            sortie["date"] = val[:19].replace("-", ":", 2)
        elif "Latitude" in cle:
            sortie["lat"] = float(val)
        elif "Longitude" in cle:
            sortie["lon"] = float(val)
    return sortie


def date_exif(exif: dict) -> float | None:
    d = exif.get("date")
    if not d:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(d[:19], fmt).timestamp()
        except ValueError:
            continue
    return None


def pages_pdf(fichier: Path) -> list[Image.Image]:
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(["pdftoppm", "-png", "-r", "200", str(fichier), f"{t}/p"],
                       capture_output=True, check=True, timeout=600)
        return [Image.open(p).copy() for p in sorted(Path(t).glob("p*.png"))]


# --- Traitement d'image ----------------------------------------------------------

def _ordonner(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype("float32")
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def _redresser(bgr: np.ndarray, quad: np.ndarray) -> np.ndarray:
    hg, hd, bd, bg = quad
    larg = int(max(np.linalg.norm(bd - bg), np.linalg.norm(hd - hg)))
    haut = int(max(np.linalg.norm(hd - bd), np.linalg.norm(hg - bg)))
    dst = np.array([[0, 0], [larg - 1, 0], [larg - 1, haut - 1], [0, haut - 1]], dtype="float32")
    m = cv2.getPerspectiveTransform(quad, dst)
    return cv2.warpPerspective(bgr, m, (larg, haut))


def feuilles(img: Image.Image) -> list[Image.Image]:
    """Trouve les feuilles posées sur une photo et les redresse. Rend l'image entière si aucune feuille nette."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    bgr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]
    echelle = 1000 / max(h, w)
    petit = cv2.resize(bgr, (int(w * echelle), int(h * echelle)))
    gris = cv2.GaussianBlur(cv2.cvtColor(petit, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    bords = cv2.dilate(cv2.Canny(gris, 50, 150), np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(bords, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    aire_img = petit.shape[0] * petit.shape[1]
    quads = []
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:8]:
        aire = cv2.contourArea(c)
        if aire < 0.08 * aire_img:
            break
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(approx) == 4 and cv2.isContourConvex(approx):
            quads.append(approx)
    # Une feuille qui couvre presque toute l'image (scan) n'a pas besoin d'être redressée.
    if not quads or (len(quads) == 1 and cv2.contourArea(quads[0]) > 0.92 * aire_img):
        return [img]
    sortie = []
    for q in sorted(quads, key=lambda q: (q[:, 0, 1].min(), q[:, 0, 0].min())):
        redresse = _redresser(bgr, _ordonner(q / echelle))
        sortie.append(Image.fromarray(cv2.cvtColor(redresse, cv2.COLOR_BGR2RGB)))
    return sortie


def ameliorer(img: Image.Image) -> Image.Image:
    """Fond blanc, encre foncée, sans détruire les couleurs de stylo."""
    rgb = np.asarray(img.convert("RGB"))
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    l, a, b = cv2.split(lab)
    fond = cv2.medianBlur(cv2.resize(l, (max(1, l.shape[1] // 8), max(1, l.shape[0] // 8))), 21)
    fond = cv2.resize(fond, (l.shape[1], l.shape[0]))
    l = cv2.divide(l, fond, scale=255)
    l = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge([l, a, b]), cv2.COLOR_LAB2RGB)
    img = Image.fromarray(out)
    if max(img.size) > 2400:
        img.thumbnail((2400, 2400))
    return img


def est_vide(img: Image.Image) -> bool:
    g = np.asarray(img.convert("L").resize((600, int(600 * img.height / max(1, img.width)))))
    encre = (g < 140).mean()
    return encre < SEUIL_VIDE


# --- Ajout ------------------------------------------------------------------------

def ajouter(cfg, cx, fichier: Path, source: str | None = None) -> dict:
    """Ajoute un scan ou une photo. Rend {document, pages, vides, doublons} ou {deja: True}."""
    from .. import db

    fichier = Path(fichier).expanduser().resolve()
    ext = fichier.suffix.lower()
    if ext not in EXT_IMAGES | EXT_PDF:
        raise ValueError(f"format non pris en charge : {fichier.name}")
    empreinte = sha(fichier)
    if source is None:
        source = "scan" if ext in EXT_PDF else "photo"
    doc_id = f"{source}:{empreinte[:16]}"
    if cx.execute("SELECT 1 FROM documents WHERE id=?", (doc_id,)).fetchone():
        return {"document": doc_id, "deja": True}

    copie = cfg.originaux / f"{empreinte[:16]}{ext}"
    if not copie.exists():
        subprocess.run(["ditto", str(fichier), str(copie)], check=True, timeout=120)

    stats = {"document": doc_id, "pages": 0, "vides": 0, "doublons": 0}
    if ext in EXT_PDF:
        images = [(im, {}) for im in pages_pdf(copie)]
        quand, fiable = fichier.stat().st_mtime, False
    else:
        brute = ouvrir_image(copie)
        exif = brute.info.get("trifold_exif", {})
        images = [(f, exif) for f in feuilles(brute)]
        quand = date_exif(exif)
        fiable = quand is not None
        if quand is None:
            quand = fichier.stat().st_mtime

    cx.execute("INSERT INTO documents(id, source, nom, chemin, dossier_tablette, version, maj) VALUES (?,?,?,?,?,?,?)",
               (doc_id, source, fichier.name, str(fichier), fichier.parent.name, empreinte, time.time()))
    n = 0
    for im, exif in images:
        im = ameliorer(im)
        if est_vide(im):
            stats["vides"] += 1
            continue
        n += 1
        enregistrer_page(cfg, cx, doc_id, n, im, ecrite_le=quand, heure_fiable=fiable,
                         lat=exif.get("lat"), lon=exif.get("lon"), controle_doublon=True)
        etat = cx.execute("SELECT etat FROM pages WHERE id=?", (f"{doc_id}:{n}",)).fetchone()["etat"]
        if etat == "doublon":
            stats["doublons"] += 1
        else:
            stats["pages"] += 1
    db.journal(cx, "ajout_" + source, json.dumps({"fichier": str(fichier), **stats}, ensure_ascii=False))
    cx.commit()
    return stats


def compter(dossier: Path) -> int:
    """Nombre de scans et photos lisibles dans un dossier scruté."""
    return sum(1 for f in dossier.rglob("*")
               if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in EXT_IMAGES | EXT_PDF)


def surveiller(cfg, cx) -> list[dict]:
    """Un passage sur les dossiers scrutés. Les originaux restent en place."""
    sortie = []
    for s in cfg.sources:
        dossier = Path(s["chemin"]).expanduser()
        source = {"scans": "scan", "photos": "photo"}.get(s.get("nature"))  # mixte : selon l'extension
        if not dossier.is_dir():
            continue
        for f in sorted(dossier.rglob("*")):
            if not f.is_file() or f.name.startswith(".") or f.suffix.lower() not in EXT_IMAGES | EXT_PDF:
                continue
            if not stable(f):
                continue
            try:
                r = ajouter(cfg, cx, f, source=source)
            except Exception as e:
                log.warning("%s : %s", f, e)
                r = {"fichier": str(f), "erreur": str(e)}
            if not r.get("deja"):
                sortie.append(r)
    return sortie
