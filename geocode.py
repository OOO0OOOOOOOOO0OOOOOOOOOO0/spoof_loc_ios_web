# -*- coding: utf-8 -*-
"""
geocode.py — Autocomplétion géographique (portage de Geocode.kt).
Essaie Photon (Komoot) puis bascule sur Nominatim (OSM) si vide / erreur.
"""

import json
import urllib.parse
import urllib.request

UA = "SpoofLocIOS/1.0"
TIMEOUT = 6  # s


def _http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", "replace")


def _photon(q: str, lat, lon, lang: str):
    params = {"q": q, "limit": "6", "lang": lang if lang in ("fr", "en", "de") else "en"}
    if lat is not None and lon is not None:
        params["lat"] = str(lat)
        params["lon"] = str(lon)
    url = "https://photon.komoot.io/api/?" + urllib.parse.urlencode(params)
    data = json.loads(_http_get(url))
    out = []
    for f in data.get("features", []):
        geom = f.get("geometry") or {}
        coords = geom.get("coordinates") or []
        if len(coords) < 2:
            continue
        p_lon, p_lat = coords[0], coords[1]
        props = f.get("properties") or {}
        name = props.get("name") or props.get("street") or ""
        sub_parts = [x for x in (props.get("city"), props.get("state"), props.get("country")) if x]
        label = name or (sub_parts[0] if sub_parts else "Lieu")
        out.append({"label": label, "sub": ", ".join(sub_parts), "lat": p_lat, "lon": p_lon})
    return out


def _nominatim(q: str, lang: str):
    url = ("https://nominatim.openstreetmap.org/search?"
           + urllib.parse.urlencode({
               "q": q, "format": "json", "addressdetails": "1",
               "limit": "6", "accept-language": lang,
           }))
    arr = json.loads(_http_get(url))
    out = []
    for o in arr:
        try:
            lat = float(o.get("lat"))
            lon = float(o.get("lon"))
        except (TypeError, ValueError):
            continue
        display = o.get("display_name", "")
        parts = [p.strip() for p in display.split(",")]
        label = parts[0] if parts else display
        sub = ", ".join(parts[1:])
        out.append({"label": label, "sub": sub, "lat": lat, "lon": lon})
    return out


def autocomplete(query: str, bias_lat=None, bias_lon=None, lang="fr"):
    q = (query or "").strip()
    if not q:
        return []
    try:
        res = _photon(q, bias_lat, bias_lon, lang)
        if res:
            return res
        return _nominatim(q, lang)
    except Exception:  # noqa: BLE001
        try:
            return _nominatim(q, lang)
        except Exception:  # noqa: BLE001
            return []
