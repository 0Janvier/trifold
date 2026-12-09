"""Appels à l'aide Swift `trifold-outils` (Vision, EventKit, Foundation Models, CoreLocation).

Chaque commande écrit un JSON sur stdout. En cas d'échec, `AideIndisponible` porte un message en français.
"""

from __future__ import annotations

import json
import subprocess


class AideIndisponible(RuntimeError):
    pass


def appeler(cfg, *args: str, entree: str | dict | None = None, timeout: float = 120):
    if not cfg.outils.exists():
        raise AideIndisponible(f"aide Swift absente : {cfg.outils}")
    if isinstance(entree, dict):
        entree = json.dumps(entree, ensure_ascii=False)
    try:
        r = subprocess.run([str(cfg.outils), *args], input=entree, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise AideIndisponible(f"{args[0]} : délai de {int(timeout)} s dépassé")
    if r.returncode != 0:
        raise AideIndisponible((r.stderr or r.stdout or f"{args[0]} : échec").strip()[:300])
    try:
        return json.loads(r.stdout or "null")
    except json.JSONDecodeError:
        raise AideIndisponible(f"{args[0]} : sortie illisible")


def utilisable(cfg) -> bool:
    """Apple Intelligence n'est sollicitée qu'en vrai passage, jamais sur une base d'essai."""
    return cfg.projections_actives and cfg.moteur != "vision" and cfg.outils.exists()


def modele_texte(cfg) -> str | None:
    """Modèle qui arbitre et rédige : Claude s'il est permis, sinon Apple Intelligence, sinon aucun."""
    if not cfg.projections_actives or cfg.moteur == "vision":
        return None
    if cfg.claude_permis:
        return "claude"
    return "apple" if utilisable(cfg) else None
