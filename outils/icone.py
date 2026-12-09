"""Dessine l'icône de Trifold (spirale dorée sur fond d'encre) et produit app/icons/icon.icns."""
import math, subprocess, sys, tempfile
from pathlib import Path
from PIL import Image, ImageDraw

def dessiner(n: int) -> Image.Image:
    s = 4  # suréchantillonnage
    N = n * s
    im = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    m = int(N * 0.08)
    d.rounded_rectangle([m, m, N - m, N - m], radius=int(N * 0.2), fill=(22, 33, 52, 255))
    # Lignes de cahier
    for k in range(1, 6):
        y = m + (N - 2 * m) * k / 6
        d.line([(m + N * 0.1, y), (N - m - N * 0.1, y)], fill=(48, 64, 92, 255), width=max(1, N // 160))
    # Spirale logarithmique, coquille du nautile, cloisons sur le dernier tour
    cx, cy, b, r0, tmax = N * 0.56, N * 0.53, 0.2, N * 0.05, 3 * math.pi
    r = lambda t: r0 * math.exp(b * t)
    pt = lambda t: (cx + r(t) * math.cos(t), cy - r(t) * math.sin(t))
    w = N * 0.02
    for i in range(4001):
        x, y = pt(tmax * i / 4000)
        d.ellipse([x - w, y - w, x + w, y + w], fill=(222, 184, 104, 255))
    t = 2 * math.pi + 0.3
    while t < tmax:
        d.line([pt(t), pt(t - 2 * math.pi)], fill=(222, 184, 104, 200), width=int(N * 0.016))
        t += 0.42
    return im.resize((n, n), Image.LANCZOS)

def main(sortie: Path) -> None:
    with tempfile.TemporaryDirectory() as t:
        jeu = Path(t) / "icon.iconset"
        jeu.mkdir()
        for base in (16, 32, 128, 256, 512):
            dessiner(base).save(jeu / f"icon_{base}x{base}.png")
            dessiner(base * 2).save(jeu / f"icon_{base}x{base}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(jeu), "-o", str(sortie)], check=True)
    dessiner(512).save(sortie.with_suffix(".png"))

if __name__ == "__main__":
    main(Path(sys.argv[1]))
