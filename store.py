# -*- coding: utf-8 -*-
"""
store.py — Persistance JSON de l'historique et des favoris (portage de Store.kt).
Fichier data.json à côté du script.
"""

import json
import os
import threading

MAX_HISTORY = 15

BUILTIN_FAVORITES = [
    {"label": "Paris", "sub": "France", "lat": 48.8566, "lon": 2.3522, "builtin": True},
    {"label": "New York", "sub": "États-Unis", "lat": 40.7128, "lon": -74.0060, "builtin": True},
    {"label": "Londres", "sub": "Royaume-Uni", "lat": 51.5074, "lon": -0.1278, "builtin": True},
    {"label": "Tokyo", "sub": "Japon", "lat": 35.6762, "lon": 139.6503, "builtin": True},
    {"label": "Dubai", "sub": "Émirats arabes unis", "lat": 25.2048, "lon": 55.2708, "builtin": True},
]


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()

    # ── Lecture / écriture brute ─────────────────────────────────────────────

    def _read(self):
        with self._lock:
            if not os.path.exists(self.path):
                return {"history": [], "favorites": []}
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                d.setdefault("history", [])
                d.setdefault("favorites", [])
                return d
            except Exception:  # noqa: BLE001
                return {"history": [], "favorites": []}

    def _write(self, obj):
        with self._lock:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
            os.replace(tmp, self.path)

    @staticmethod
    def _place(label, sub, lat, lon, builtin=False):
        return {"label": label, "sub": sub, "lat": lat, "lon": lon, "builtin": builtin}

    # ── Historique ────────────────────────────────────────────────────────────

    def get_history(self):
        return [self._place(p.get("label", ""), p.get("sub", ""),
                            p.get("lat"), p.get("lon"))
                for p in self._read().get("history", [])]

    def add_to_history(self, label, sub, lat, lon):
        obj = self._read()
        out = [self._place(label, sub, lat, lon)]
        for e in obj.get("history", []):
            same = (abs(e.get("lat", 0) - lat) < 1e-4 and abs(e.get("lon", 0) - lon) < 1e-4)
            if not same and len(out) < MAX_HISTORY:
                out.append(e)
        obj["history"] = out
        self._write(obj)

    def clear_history(self):
        obj = self._read()
        obj["history"] = []
        self._write(obj)

    # ── Favoris ────────────────────────────────────────────────────────────────

    def get_custom_favorites(self):
        return [self._place(p.get("label", ""), p.get("sub", ""),
                            p.get("lat"), p.get("lon"))
                for p in self._read().get("favorites", [])]

    def get_all_favorites(self):
        return [dict(p) for p in BUILTIN_FAVORITES] + self.get_custom_favorites()

    def add_favorite(self, label, sub, lat, lon):
        obj = self._read()
        favs = obj.get("favorites", [])
        if any(f.get("label") == label for f in favs):
            return
        favs.append(self._place(label, sub, lat, lon))
        obj["favorites"] = favs
        self._write(obj)

    def remove_favorite(self, label):
        obj = self._read()
        obj["favorites"] = [f for f in obj.get("favorites", []) if f.get("label") != label]
        self._write(obj)
