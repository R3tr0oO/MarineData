"""Validation d'emprise et de date partagée par les endpoints géographiques."""
import re
from datetime import datetime

from fastapi import HTTPException


def check_bbox(s: float, n: float, w: float, e: float) -> None:
    """Valide une emprise lat/lon et explique précisément ce qui cloche.

    L'antiméridien (180°) mérite son propre message : une vue à cheval dessus
    donne w > e, ce qui est géographiquement légitime mais n'est pas pris en
    charge (il faudrait découper la requête en deux et recoudre les images).
    """
    if not (-90 <= s <= 90) or not (-90 <= n <= 90):
        raise HTTPException(400, "Latitude hors limites (-90 à 90)")
    if s >= n:
        raise HTTPException(400, "Emprise invalide : le sud doit être inférieur au nord")
    if w > e:
        raise HTTPException(
            422,
            "Zone à cheval sur l'antiméridien (180°) — non pris en charge. "
            "Déplacez la carte pour rester d'un seul côté de la ligne de "
            "changement de date, puis relancez.",
        )
    if not (-180 <= w <= 180) or not (-180 <= e <= 180):
        raise HTTPException(400, "Longitude hors limites (-180 à 180)")
    if w == e:
        raise HTTPException(400, "Emprise invalide : largeur nulle")


# Format ISO attendu par les services NCSS et ERDDAP : YYYY-MM-DDTHH:MM:SSZ
_ISO_INSTANT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def check_instant(time: str, champ: str = "time") -> str:
    """Valide une date-heure avant de la transmettre à un service distant.

    Sans ce contrôle, une saisie fautive part telle quelle vers HYCOM ou
    ERDDAP, qui répondent par une erreur de transport : l'utilisateur lit
    « service injoignable » là où le problème est sa propre date.
    """
    if not isinstance(time, str) or not _ISO_INSTANT.match(time):
        raise HTTPException(
            400, f"{champ} : date attendue au format YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.strptime(time, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise HTTPException(400, f"{champ} : date inexistante ({time})") from exc
    return time
