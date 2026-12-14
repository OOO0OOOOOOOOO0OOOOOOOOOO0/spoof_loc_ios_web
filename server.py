# -*- coding: utf-8 -*-
"""
server.py — Serveur HTTP auto-hébergé pour piloter la localisation de l'iPhone.

Équivalent iOS de WebServer.kt (app Android autonome), mais côté PC :
l'UI web (globe MapLibre, thème Apple) et l'API JSON sont servies ici, et
c'est pymobiledevice3 qui pose la position sur l'iPhone branché en USB.

On y accède depuis le téléphone / le PC via WiFi ou Tailscale. Une fois
l'iPhone branché, on n'y touche plus : tout se pilote depuis le navigateur.

Routes (miroir de l'app Android) :
  GET  /                → UI (redirige vers /login si non authentifié)
  GET  /login           → page de connexion
  POST /login           → vérifie le mot de passe, pose un cookie de session
  GET  /logout          → invalide la session
  GET  /css|/js         → assets statiques
  API JSON (auth requise) :
    GET  /api/status /api/state /api/history /api/favorites /api/search
    POST /api/apply /api/clear /api/history/clear /api/favorites (+DELETE)
"""

import hmac
import json
import mimetypes
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Console Windows en cp1252 par défaut : force l'UTF-8 pour éviter un crash
# à l'affichage des accents / symboles dans la bannière de démarrage.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

import geocode
from ios_controller import IOSController, SpoofError
from store import Store

# ── Config ────────────────────────────────────────────────────────────────────

FROZEN = getattr(sys, "frozen", False)

# Ressources en lecture seule (web/) : quand on est gelé en .exe, PyInstaller
# les décompresse dans un dossier temporaire pointé par sys._MEIPASS.
RES_DIR = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))

# Dossier « à côté de l'exe » pour les fichiers MODIFIABLES (config/data) :
# une fois gelé, __file__ est dans le dossier temporaire — on veut écrire
# à côté du .exe pour que la config survive.
if FROZEN:
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

HERE = APP_DIR
WEB_DIR = os.path.join(RES_DIR, "web")
DATA_FILE = os.path.join(APP_DIR, "data.json")
CONFIG_FILE = os.path.join(APP_DIR, "config.json")
PORT = 8770
DEFAULT_PASSWORD = "changeme"


def load_password():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f).get("password", DEFAULT_PASSWORD) or DEFAULT_PASSWORD
    except Exception:  # noqa: BLE001
        return DEFAULT_PASSWORD


# ── État global partagé ────────────────────────────────────────────────────────

CONTROLLER = IOSController()
STORE = Store(DATA_FILE)
SESSIONS = set()
SESSIONS_LOCK = threading.Lock()
PASSWORD = load_password()
IS_DEFAULT_PW = (PASSWORD == DEFAULT_PASSWORD)


def valid_coords(lat, lon):
    try:
        return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180
    except TypeError:
        return False


# ── Handler HTTP ────────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    server_version = "SpoofLocIOS/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # silencieux (pas de spam console)
        pass

    # ── Helpers réponse ───────────────────────────────────────────────────────

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if extra:
            for k, v in extra:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def _redirect(self, to):
        # 303 See Other : non mis en cache (évite les boucles /login).
        self._send(303, b"", "text/html; charset=utf-8",
                   extra=[("Location", to), ("Cache-Control", "no-store")])

    # ── Cookies / sessions ────────────────────────────────────────────────────

    def _cookie(self, name):
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        for part in raw.split(";"):
            part = part.strip()
            if part.startswith(name + "="):
                val = part[len(name) + 1:]
                return val or None
        return None

    def _authed(self):
        # Accès local (fenêtre de l'app ou navigateur sur le PC) : pas de mot de
        # passe. Le mot de passe protège l'accès DISTANT (WiFi / Tailscale) ;
        # une requête venant de 127.0.0.1 est forcément la machine elle-même.
        try:
            if self.client_address[0] in ("127.0.0.1", "::1"):
                return True
        except Exception:  # noqa: BLE001
            pass
        sid = self._cookie("sid")
        if not sid:
            return False
        with SESSIONS_LOCK:
            return sid in SESSIONS

    # ── Corps de requête ──────────────────────────────────────────────────────

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
        except ValueError:
            n = 0
        return self.rfile.read(n) if n > 0 else b""

    def _body_json(self):
        try:
            data = self._body().decode("utf-8", "replace").strip()
            return json.loads(data) if data else {}
        except Exception:  # noqa: BLE001
            return {}

    def _form(self):
        return urllib.parse.parse_qs(self._body().decode("utf-8", "replace"))

    # ── Routage ───────────────────────────────────────────────────────────────

    def do_GET(self):
        self._route("GET")

    def do_HEAD(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_DELETE(self):
        self._route("DELETE")

    def _route(self, method):
        try:
            parsed = urllib.parse.urlparse(self.path)
            uri = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            authed = self._authed()

            if uri == "/login":
                if method == "POST":
                    return self._login_post()
                return self._redirect("/") if authed else self._asset("login.html")

            if uri == "/logout":
                sid = self._cookie("sid")
                if sid:
                    with SESSIONS_LOCK:
                        SESSIONS.discard(sid)
                return self._redirect("/login")

            if uri.startswith("/css/") or uri.startswith("/js/") or uri.startswith("/vendor/"):
                return self._asset(uri.lstrip("/"))

            if uri in ("/", "/index.html"):
                return self._index() if authed else self._redirect("/login")

            if uri.startswith("/api/"):
                if not authed:
                    return self._json({"ok": False, "error": "non authentifié"}, 401)
                return self._api(uri, method, qs)

            return self._send(404, "404")
        except Exception as e:  # noqa: BLE001
            self._json({"ok": False, "error": str(e)}, 500)

    # ── Auth ──────────────────────────────────────────────────────────────────

    def _login_post(self):
        pw = (self._form().get("password", [""])[0])
        if hmac.compare_digest(pw, PASSWORD):
            token = secrets.token_hex(24)
            with SESSIONS_LOCK:
                SESSIONS.add(token)
            return self._redirect_with_cookie("/", token)
        return self._redirect("/login?e=1")

    def _redirect_with_cookie(self, to, token):
        self._send(303, b"", "text/html; charset=utf-8", extra=[
            ("Location", to),
            ("Cache-Control", "no-store"),
            ("Set-Cookie",
             f"sid={token}; Path=/; HttpOnly; Max-Age=604800; SameSite=Lax"),
        ])

    # ── Assets ────────────────────────────────────────────────────────────────

    def _asset(self, rel):
        rel = rel.replace("\\", "/")
        # Anti path-traversal
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(WEB_DIR):
            return self._send(404, "404")
        if not os.path.isfile(full):
            return self._send(404, "404: " + rel)
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith(".js"):
            ctype = "application/javascript"
        with open(full, "rb") as f:
            self._send(200, f.read(), ctype)

    def _index(self):
        with open(os.path.join(WEB_DIR, "index.html"), "r", encoding="utf-8") as f:
            html = f.read()
        if IS_DEFAULT_PW:
            html = html.replace("<!--PW_WARNING-->",
                                "<script>window.__DEFAULT_PW__=true;</script>")
        self._send(200, html, "text/html; charset=utf-8")

    # ── API ───────────────────────────────────────────────────────────────────

    def _api(self, uri, method, qs):
        if uri == "/api/status":
            connected, name, ios = CONTROLLER.detect()
            o = {
                "connected": connected,
                "app_ready": connected,      # tunnel/appareil prêt
                "model": name,
                "ios": ios,
                "mocking": CONTROLLER.mocking,
            }
            o["last"] = list(CONTROLLER.last) if CONTROLLER.last else None
            return self._json(o)

        if uri == "/api/state":
            last = CONTROLLER.last
            return self._json({
                "applied": last is not None,
                "lat": last[0] if last else None,
                "lon": last[1] if last else None,
            })

        if uri == "/api/apply":
            body = self._body_json()
            lat, lon = body.get("lat"), body.get("lon")
            if not valid_coords(lat, lon):
                return self._json({"ok": False, "error": "coordonnées invalides"}, 400)
            try:
                CONTROLLER.set_location(float(lat), float(lon))
            except SpoofError as e:
                return self._json({"ok": False, "error": e.message}, 500)
            if not body.get("live", False):
                STORE.add_to_history(body.get("label", ""), "", float(lat), float(lon))
            return self._json({"ok": True, "lat": lat, "lon": lon})

        if uri == "/api/clear":
            try:
                CONTROLLER.clear_location()
            except SpoofError as e:
                return self._json({"ok": False, "error": e.message}, 500)
            return self._json({"ok": True})

        if uri == "/api/search":
            q = (qs.get("q", [""])[0]).strip()
            if len(q) < 2:
                return self._json({"results": []})
            bl = _to_float(qs.get("lat", [None])[0])
            bo = _to_float(qs.get("lon", [None])[0])
            results = geocode.autocomplete(q, bl, bo)
            return self._json({"results": results})

        if uri == "/api/history":
            return self._json({"history": STORE.get_history()})

        if uri == "/api/history/clear":
            STORE.clear_history()
            return self._json({"ok": True})

        if uri == "/api/favorites":
            if method == "GET":
                return self._json({"favorites": STORE.get_all_favorites()})
            if method == "DELETE":
                label = (self._body_json().get("label", "") or "").strip()
                if not label:
                    return self._json({"ok": False, "error": "label requis"}, 400)
                STORE.remove_favorite(label)
                return self._json({"ok": True, "favorites": STORE.get_all_favorites()})
            # POST
            body = self._body_json()
            label = (body.get("label", "") or "").strip()
            lat, lon = body.get("lat"), body.get("lon")
            if not label or not valid_coords(lat, lon):
                return self._json({"ok": False, "error": "label et coordonnées requis"}, 400)
            STORE.add_favorite(label, body.get("sub", ""), float(lat), float(lon))
            return self._json({"ok": True, "favorites": STORE.get_all_favorites()})

        return self._send(404, "404")


def _to_float(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


# ── Tunnel RemoteXPC (tunneld) ──────────────────────────────────────────────────

def _tunneld_up():
    """True si l'API REST de tunneld répond (tunnel RemoteXPC actif)."""
    import urllib.request
    try:
        with urllib.request.urlopen("http://127.0.0.1:49151/", timeout=1.5) as r:
            return r.status < 500
    except Exception:  # noqa: BLE001
        # Toute réponse (même 404) prouve que le service écoute.
        import urllib.error
        return isinstance(sys.exc_info()[1], urllib.error.HTTPError)


def ensure_tunneld():
    """Lance `pymobiledevice3 remote tunneld` EN ADMIN s'il ne tourne pas déjà.

    Utile uniquement pour l'exe double-cliquable : en mode script c'est start.bat
    qui s'en charge. On réutilise le python système détecté par ios_controller.
    """
    if _tunneld_up():
        return
    import subprocess
    from ios_controller import _find_python, _NO_WINDOW
    base = _find_python()          # ex: [exe,'--pmd3']  ou  [py,'-m','pymobiledevice3']
    prog, rest = base[0], base[1:] + ["remote", "tunneld"]
    arglist = ",".join("'%s'" % a for a in rest)
    print("  [i] Tunnel absent — lancement de tunneld (accepte l'UAC)...")
    try:
        # -WindowStyle Hidden : la console admin de tunneld reste invisible
        # (indispensable en mode fenêtré). CREATE_NO_WINDOW masque aussi le
        # powershell lanceur.
        subprocess.run([
            "powershell", "-NoProfile", "-Command",
            f"Start-Process '{prog}' -ArgumentList {arglist} "
            f"-Verb RunAs -WindowStyle Hidden",
        ], timeout=15, creationflags=_NO_WINDOW)
    except Exception as e:  # noqa: BLE001
        print(f"  [!] Impossible de lancer tunneld automatiquement : {e}")
        return
    # Laisse le temps au tunnel de s'établir.
    for _ in range(12):
        time.sleep(1)
        if _tunneld_up():
            print("  [i] Tunnel établi.")
            return
    print("  [!] Tunnel toujours absent — relance start.bat en admin si besoin.")


# ── Adresses réseau ─────────────────────────────────────────────────────────────

def local_ips():
    import socket
    ips = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            ip = info[4][0]
            if ":" in ip:
                continue
            if ip.startswith("127."):
                continue
            if ip not in ips:
                ips.append(ip)
    except Exception:  # noqa: BLE001
        pass
    return ips


def start_tunneld_bg():
    """Démarre tunneld en tâche de fond s'il n'est pas déjà là (thread daemon)."""
    if os.environ.get("SPOOFLOC_NO_TUNNELD") == "1":
        return
    threading.Thread(target=ensure_tunneld, daemon=True).start()


def create_httpd():
    """Crée (et bind) le serveur HTTP. Lève OSError si le port est pris."""
    return ThreadingHTTPServer(("0.0.0.0", PORT), Handler)


def banner_lines():
    """Renvoie les lignes d'info (adresses) — réutilisable par la GUI."""
    ips = local_ips()
    ts = [ip for ip in ips if ip.startswith("100.")]
    lan = [ip for ip in ips if not ip.startswith("100.")]
    lines = [f"http://{ip}:{PORT}" for ip in lan]
    lines += [f"http://{ip}:{PORT}  (Tailscale)" for ip in ts]
    lines.append(f"http://127.0.0.1:{PORT}  (local)")
    return lines


def main():
    # Exe double-cliquable : on s'assure que le tunnel RemoteXPC tourne.
    # En mode script, c'est start.bat qui lance tunneld (on ne double pas).
    if FROZEN:
        start_tunneld_bg()
    httpd = create_httpd()
    print("=" * 60)
    print(" Spoof Loc iOS — serveur démarré")
    print("=" * 60)
    for ip in banner_lines():
        print("  " + ip)
    if IS_DEFAULT_PW:
        print("  [!] Mot de passe par defaut « changeme » — change-le dans config.json")
    print("=" * 60)
    print(" Le navigateur va s'ouvrir sur l'interface. Ctrl+C pour arrêter.")

    # Ouvre automatiquement l'UI dans le navigateur par défaut (double-clic exe).
    # En thread + petit délai : on attend que le serveur écoute vraiment.
    if os.environ.get("SPOOFLOC_NO_BROWSER") != "1":
        def _open_browser():
            import webbrowser
            time.sleep(1.2)
            try:
                webbrowser.open(f"http://127.0.0.1:{PORT}/")
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_open_browser, daemon=True).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nArrêt.")
        httpd.shutdown()


if __name__ == "__main__":
    # Ré-invocation en tant que CLI pymobiledevice3 (exe autonome) :
    #   SpoofLocIOS.exe --pmd3 <args…>  ==  python -m pymobiledevice3 <args…>
    # Permet au serveur ET à tunneld d'utiliser le pymobiledevice3 EMBARQUÉ,
    # sans dépendre d'un Python système installé sur la machine.
    if len(sys.argv) > 1 and sys.argv[1] == "--pmd3":
        from pymobiledevice3.__main__ import main as _pmd3_main
        sys.argv = ["pymobiledevice3"] + sys.argv[2:]
        _pmd3_main()
        sys.exit(0)
    main()
