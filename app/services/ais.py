"""Suivi de navires via Open Waters AIS (https://openwaters.io/ais/).

L'API REST fonctionne sans jeton : la limite anonyme est de 100 degrés carrés
par requête et 120 requêtes par minute et par adresse. Un jeton personnel,
obtenu en un clic sans compte ni e-mail, porte l'emprise à 400 degrés carrés ;
il se renseigne par la variable d'environnement ``OPENWATERS_TOKEN``.

Attribution : chaque position porte un champ ``source`` qui doit être conservé,
et la réponse de l'API porte une mention ``attribution`` à afficher. Les deux
sont transmis tels quels au client.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from fastapi import HTTPException

from ..config import (
    AIS_MAX_AREA_ANON,
    AIS_MAX_AREA_TOKEN,
    OPENWATERS_AIS,
    OPENWATERS_TOKEN,
    USER_AGENT,
)

# Catégories ITU de l'AIS, regroupées pour la légende. Les codes 0 et 90-99
# couvrent les engins non classés : on les range dans « autre ».
TYPE_GROUPS: list[tuple[str, str, range]] = [
    ("pêche", "fishing", range(30, 31)),
    ("remorquage", "towing", range(31, 33)),
    ("service", "service", range(33, 36)),
    ("plaisance", "pleasure", range(36, 38)),
    ("passagers", "passenger", range(60, 70)),
    ("cargo", "cargo", range(70, 80)),
    ("pétrolier", "tanker", range(80, 90)),
]
GROUP_OTHER = ("autre", "other")

#: Valeurs acceptées par le paramètre ``kind`` de l'API.
KINDS = ("vessel", "aton", "base", "sar", "gear")


def group_of(type_code: int | None) -> tuple[str, str]:
    """Catégorie (libellé français, clé stable) d'un code de type ITU."""
    if type_code is None:
        return GROUP_OTHER
    for label, key, rng in TYPE_GROUPS:
        if type_code in rng:
            return label, key
    return GROUP_OTHER


def clamp_bbox(south: float, north: float, west: float, east: float
               ) -> tuple[float, float, float, float, bool]:
    """Réduit l'emprise autour de son centre pour tenir dans le quota.

    La vue par défaut de la carte dépasse largement les 100 degrés carrés
    autorisés : plutôt que de refuser, on interroge le plus grand rectangle
    centré qui passe, et on signale la réduction au client, qui la dessine.
    """
    plafond = AIS_MAX_AREA_TOKEN if OPENWATERS_TOKEN else AIS_MAX_AREA_ANON
    h, w = north - south, east - west
    aire = h * w
    if aire <= plafond:
        return south, north, west, east, False
    k = (plafond / aire) ** 0.5          # même facteur sur les deux axes
    clat, clon = (south + north) / 2, (west + east) / 2
    h2, w2 = h * k / 2, w * k / 2
    s2, n2 = max(-90.0, clat - h2), min(90.0, clat + h2)
    o2, e2 = max(-180.0, clon - w2), min(180.0, clon + w2)
    return s2, n2, o2, e2, True


def check_area(south: float, north: float, west: float, east: float) -> float:
    """Surface de l'emprise en degrés carrés, refusée si elle dépasse le quota.

    Le garde-fou est côté serveur pour renvoyer un message compréhensible
    plutôt que de laisser l'API répondre 400 sans explication.
    """
    if not (-90 <= south < north <= 90):
        raise HTTPException(400, "Latitudes invalides")
    if not (-180 <= west < east <= 180):
        raise HTTPException(
            400, "Longitudes invalides (l'antiméridien n'est pas pris en charge)")
    aire = (north - south) * (east - west)
    plafond = AIS_MAX_AREA_TOKEN if OPENWATERS_TOKEN else AIS_MAX_AREA_ANON
    if aire > plafond:
        detail = (
            f"Emprise de {aire:.0f} degrés carrés : l'API AIS en accepte "
            f"{plafond:.0f} au maximum. Zoomez sur la zone qui vous intéresse"
        )
        if not OPENWATERS_TOKEN:
            detail += (" ou renseignez OPENWATERS_TOKEN (jeton gratuit, "
                       "sans compte, sur openwaters.io/ais) pour monter à 400")
        raise HTTPException(422, detail + ".")
    return aire


def _headers() -> dict[str, str]:
    h = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if OPENWATERS_TOKEN:
        h["Authorization"] = f"Bearer {OPENWATERS_TOKEN}"
    return h


def _explain(status: int, body: str) -> str:
    """Traduit les codes documentés par Open Waters en message lisible."""
    if status == 401:
        return ("Jeton AIS refusé : vérifiez OPENWATERS_TOKEN, ou retirez-le "
                "pour revenir en accès anonyme.")
    if status == 403:
        return "Cette requête AIS demande un jeton de niveau supérieur."
    if status == 429:
        return ("Trop de requêtes AIS (120 par minute en anonyme). "
                "Patientez une minute.")
    if status == 503:
        return "Le service AIS ne reçoit plus de données pour le moment."
    if status == 400:
        return f"Requête AIS refusée : {body[:160]}"
    return f"Le service AIS a répondu {status}."


async def _get(path: str, params: dict[str, Any], timeout: int = 30) -> Any:
    url = OPENWATERS_AIS.rstrip("/") + path
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=_headers(),
                                     follow_redirects=True) as client:
            r = await client.get(url, params=params)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Service AIS injoignable : {e}") from e
    if r.status_code >= 400:
        raise HTTPException(r.status_code if r.status_code != 400 else 422,
                            _explain(r.status_code, r.text))
    try:
        return r.json()
    except json.JSONDecodeError as e:
        raise HTTPException(502, "Réponse AIS illisible (JSON attendu).") from e


async def fetch_vessels(south: float, north: float, west: float, east: float,
                        max_age: str = "1h", kind: str = "vessel",
                        min_sog: float | None = None,
                        clamp: bool = True) -> dict[str, Any]:
    """Positions des navires de l'emprise, en GeoJSON enrichi.

    Ajoute à chaque entité une propriété ``group`` (catégorie de la légende) et
    complète la collection d'un décompte par catégorie, pour que le client
    n'ait pas à reclasser les codes ITU lui-même.
    """
    reduit = False
    if clamp:
        south, north, west, east, reduit = clamp_bbox(south, north, west, east)
    check_area(south, north, west, east)
    if kind not in KINDS:
        raise HTTPException(400, f"kind inconnu : {kind}")
    params: dict[str, Any] = {
        "bbox": f"{south},{west},{north},{east}",
        "max_age": max_age,
        "kind": kind,
    }
    if min_sog is not None and min_sog > 0:
        params["min_sog"] = min_sog

    fc = await _get("/v1/vessels", params)
    if not isinstance(fc, dict) or fc.get("type") != "FeatureCollection":
        raise HTTPException(502, "Réponse AIS inattendue (FeatureCollection attendue).")

    compte: dict[str, int] = {}
    entites = fc.get("features") or []
    for f in entites:
        props = f.setdefault("properties", {})
        code = props.get("type")
        label, key = group_of(code if isinstance(code, int) else None)
        props["group"] = key
        props["group_label"] = label
        compte[key] = compte.get(key, 0) + 1

    fc["count"] = len(entites)
    fc["groups"] = compte
    fc["bbox_used"] = [south, west, north, east]
    fc["clamped"] = reduit
    fc.setdefault("attribution", "Open Waters AIS")
    return fc


async def fetch_track(mmsi: str, hours: int = 24, interval: str = "5m",
                      limit: int = 1000) -> dict[str, Any]:
    """Trace d'un navire sur les ``hours`` dernières heures, en GeoJSON.

    L'API remonte jusqu'à 366 jours ; au-delà elle refuse la requête, donc on
    borne ici pour renvoyer un message clair plutôt qu'un 400.
    """
    if not (mmsi.isdigit() and len(mmsi) == 9):
        raise HTTPException(400, "MMSI attendu : 9 chiffres.")
    if not (1 <= hours <= 366 * 24):
        raise HTTPException(422, "Durée hors bornes (1 h à 366 jours).")
    # L'API attend des dates RFC 3339 ; « from » par défaut vaut 24 h avant « to ».
    fin = datetime.now(timezone.utc)
    debut = fin - timedelta(hours=hours)
    params = {
        "from": debut.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": fin.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "interval": interval,
        "limit": limit,
        "format": "geojson",
    }
    gj = await _get(f"/v1/vessels/{mmsi}/track", params, timeout=45)
    if not isinstance(gj, dict):
        raise HTTPException(502, "Réponse AIS inattendue pour la trace.")
    geom = gj.get("geometry")
    if not geom or not geom.get("coordinates"):
        raise HTTPException(404, f"Aucune position connue pour le MMSI {mmsi} "
                                 f"sur les {hours} dernières heures.")
    return gj


async def fetch_stats() -> dict[str, Any]:
    """État du réseau : nombre de stations, de navires et de sources."""
    return await _get("/v1/stats", {}, timeout=15)
