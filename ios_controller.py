# -*- coding: utf-8 -*-
"""
ios_controller.py — Pont vers l'iPhone via pymobiledevice3 (CLI subprocess).

Équivalent iOS de `android_controller.py` du projet Android. Au lieu de piloter
un provider mock via ADB, on utilise le service développeur DVT `simulate-location`
de pymobiledevice3 pour poser / retirer une position GPS simulée sur l'iPhone.

Prérequis (voir start.bat) :
  - iPhone branché en USB, déverrouillé, ayant fait confiance au PC.
  - Un tunnel RemoteXPC actif (iOS 17+) lancé EN ADMIN :
        python -m pymobiledevice3 remote tunneld
  - Python SYSTÈME (le venv du projet iOS de référence est cassé).

Le contrôleur est synchrone (un appel = une commande CLI) : il est appelé
depuis les handlers HTTP du serveur, chacun dans son thread.
"""

import os
import shutil
import subprocess
import sys
import threading
import time


def _find_python():
    """Trouve un interpréteur Python SYSTÈME capable de lancer pymobiledevice3.

    En mode normal (script), sys.executable EST déjà le bon python.
    Une fois gelé en .exe (PyInstaller), sys.executable devient le .exe lui-même :
    on ne peut plus faire « sys.executable -m pymobiledevice3 ». On cherche donc
    un vrai python sur la machine (py -3, python, python3) — pymobiledevice3 est
    installé dans le Python système d'après la mémoire du projet.
    """
    if not getattr(sys, "frozen", False):
        return [sys.executable, "-m", "pymobiledevice3"]

    # Gelé + pymobiledevice3 EMBARQUÉ dans l'exe (build autonome) : on se
    # ré-invoque soi-même via l'entrée « --pmd3 » (voir server.py __main__).
    # L'exe n'est pas un interpréteur python, donc « -m pymobiledevice3 » est
    # impossible ; le self-invoke exécute la CLI embarquée en subprocess.
    try:
        import importlib.util
        if importlib.util.find_spec("pymobiledevice3") is not None:
            return [sys.executable, "--pmd3"]
    except Exception:  # noqa: BLE001
        pass

    # Gelé sans pmd3 embarqué (build léger) : localiser un python système.
    py = shutil.which("py")
    if py:
        return [py, "-3", "-m", "pymobiledevice3"]
    for name in ("python", "python3"):
        exe = shutil.which(name)
        if exe:
            return [exe, "-m", "pymobiledevice3"]
    # Dernier recours : chemin connu (mémoire projet) puis "python" nu.
    known = os.path.expandvars(
        r"%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
    )
    if os.path.isfile(known):
        return [known, "-m", "pymobiledevice3"]
    return ["python", "-m", "pymobiledevice3"]


# --no-color est une option GLOBALE depuis pymobiledevice3 9.x : elle doit
# précéder la sous-commande, sinon "No such option" et la détection échoue.
_BASE = _find_python() + ["--no-color"]

SPOOF_TIMEOUT = 20      # s — laisse le temps au tunnel RemoteXPC de répondre
DETECT_TTL_S = 8.0      # s — cache de détection (évite de spawn un subprocess à chaque /api/status)

# Empêche l'ouverture d'une console noire à chaque subprocess quand l'app est
# lancée en mode fenêtré (exe --windowed). Sans ça, chaque appel pymobiledevice3
# ferait clignoter un terminal.
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


class SpoofError(Exception):
    """Erreur applicative avec un code court pour l'UI."""
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def _run_cli(*args, timeout=12, feed_enter=False):
    """Lance une commande pymobiledevice3 et renvoie (rc, stdout, stderr).

    feed_enter=True : envoie "\\n" sur stdin puis EOF. Certaines commandes
    interactives (simulate-location clear) affichent « press enter to exit » et
    attendent une touche ; en fournissant le newline on les fait sortir
    proprement tout de suite.

    ATTENTION : ne PAS utiliser feed_enter pour « simulate-location set ».
    La commande set garde la position posée UNIQUEMENT tant que le process
    reste bloqué sur « press enter » ; dès qu'il sort, le gestionnaire de
    contexte DVT nettoie et la position revient au GPS réel (bug « la loc
    revenait en une fraction de seconde »). Pour set, voir _start_persistent().
    """
    cmd = _BASE + list(args)
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            input="\n" if feed_enter else None,
            creationflags=_NO_WINDOW,
        )
        return r.returncode, r.stdout or "", r.stderr or ""
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except Exception as e:  # noqa: BLE001
        return -1, "", str(e)


def _drain(pipe, buf, lock):
    """Lit le flux caractère par caractère dans un buffer partagé (thread).

    Lecture par 1 caractère car le prompt « Press ENTER to exit> » n'a PAS de
    saut de ligne : un readline() bloquerait sans jamais le voir passer.
    """
    try:
        while True:
            ch = pipe.read(1)
            if not ch:
                break
            with lock:
                buf.append(ch)
    except Exception:  # noqa: BLE001
        pass


class IOSController:
    """État + opérations de spoof pour un iPhone unique."""

    def __init__(self):
        self._lock = threading.Lock()
        self.last = None          # (lat, lon) actuellement appliquée, ou None
        self.mocking = False
        # Process « simulate-location set » MAINTENU EN VIE : c'est lui qui garde
        # la position posée sur l'iPhone. On ne le tue que pour changer/effacer.
        self._proc = None
        # Cache de détection
        self._dev_name = None
        self._dev_ios = None
        self._dev_ok = False
        self._dev_ts = 0.0

    # ── Process persistant (garde la position vivante) ─────────────────────────

    def _stop_proc(self):
        """Arrête le process set persistant s'il tourne (sans le bloc lock)."""
        p = self._proc
        self._proc = None
        if p is None:
            return
        try:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except Exception:  # noqa: BLE001
                    p.kill()
        except Exception:  # noqa: BLE001
            pass

    # ── Détection ────────────────────────────────────────────────────────────

    def detect(self, force=False):
        """Renvoie (connected: bool, name: str, ios: str). Mis en cache DETECT_TTL_S."""
        now = time.time()
        if not force and (now - self._dev_ts) < DETECT_TTL_S:
            return self._dev_ok, self._dev_name or "iPhone", self._dev_ios or "?"

        rc, out, err = _run_cli("lockdown", "info", timeout=10)
        combined = out + err
        name, ios, ok = "iPhone", "?", False

        # Nettoie une valeur « clé : "valeur", » (lockdown info sort du JSON-ish :
        # guillemets + virgule finale) → « valeur ».
        def _clean(line):
            v = line.split(":", 1)[1] if ":" in line else ""
            return v.strip().strip(",").strip().strip("'\"").strip()

        if rc == 0 or combined.strip():
            # Parse "DeviceName" (préféré) / "ProductName" (repli) / "ProductVersion"
            dev_name = prod_name = None
            for line in combined.splitlines():
                low = line.lower()
                if "devicename" in low:
                    v = _clean(line)
                    if v:
                        dev_name = v
                elif "productname" in low:
                    v = _clean(line)
                    if v:
                        prod_name = v
                if "productversion" in low:
                    v = _clean(line)
                    if v:
                        ios = v
            name = dev_name or prod_name or "iPhone"
            # Considéré connecté si on a au moins une info exploitable
            ok = ("productversion" in combined.lower()
                  or "devicename" in combined.lower()
                  or "productname" in combined.lower())

        self._dev_ok, self._dev_name, self._dev_ios, self._dev_ts = ok, name, ios, now
        return ok, name, ios

    # ── Spoof ────────────────────────────────────────────────────────────────

    def set_location(self, lat: float, lon: float):
        """Pose la position simulée et la MAINTIENT. Lève SpoofError si échec.

        Le secret anti-« revert » : on lance « simulate-location set » comme un
        process de fond qui reste bloqué sur son prompt « Press ENTER to exit ».
        Tant qu'il vit, la session DVT reste ouverte et la position tient. On lui
        laisse stdin ouvert (PIPE jamais alimenté) pour que input() bloque à
        l'infini — surtout PAS de DEVNULL (EOF = sortie immédiate = revert).
        """
        with self._lock:
            # Change de position : on coupe l'ancienne session persistante.
            self._stop_proc()

            cmd = _BASE + [
                "developer", "dvt", "simulate-location", "set", "--",
                str(lat), str(lon),
            ]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,     # gardé OUVERT → input() bloque
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=_NO_WINDOW,
                )
            except Exception as e:  # noqa: BLE001
                raise SpoofError("error", str(e)[:200] or "lancement impossible")

            # Lit la sortie en tâche de fond jusqu'à voir « press enter » (=posé)
            # ou la mort du process (=échec).
            buf = []
            block = threading.Lock()
            threading.Thread(
                target=_drain, args=(proc.stdout, buf, block), daemon=True
            ).start()

            deadline = time.time() + SPOOF_TIMEOUT
            posed = False
            while time.time() < deadline:
                with block:
                    combined = "".join(buf).lower()
                if "press enter" in combined:
                    posed = True
                    break
                if proc.poll() is not None:
                    break            # process mort avant le prompt → échec
                time.sleep(0.1)

            with block:
                combined = "".join(buf).lower()

            if posed:
                self._proc = proc        # on le garde vivant → position tenue
                self.last = (lat, lon)
                self.mocking = True
                return

            # Échec : on nettoie le process moribond puis on qualifie l'erreur.
            self._proc = None
            try:
                if proc.poll() is None:
                    proc.terminate()
            except Exception:  # noqa: BLE001
                pass

            if "invalidserviceerror" in combined or "tunneld" in combined:
                raise SpoofError(
                    "tunneld",
                    "Tunnel absent — lance start.bat (tunneld en admin).",
                )
            if ("not connected" in combined or "no device" in combined
                    or "disconnected" in combined or "non detecte" in combined):
                raise SpoofError("device", "iPhone déconnecté — vérifie le câble.")
            if not combined.strip():
                raise SpoofError("timeout", "Réseau occupé — réessaie dans 2 s.")

            raise SpoofError("error", combined.strip()[:200] or "erreur inconnue")

    def clear_location(self):
        """Retire la position simulée (retour au GPS réel).

        1) coupe le process persistant qui tenait la position ;
        2) lance un « simulate-location clear » court (feed_enter OK ici : on
           VEUT qu'il sorte après avoir effacé) pour remettre le GPS réel.
        """
        with self._lock:
            self._stop_proc()

            rc, out, err = _run_cli(
                "developer", "dvt", "simulate-location", "clear",
                timeout=SPOOF_TIMEOUT, feed_enter=True,
            )
            combined = (out + err).lower()
            if rc == 0 or "press enter" in combined:
                self.last = None
                self.mocking = False
                return
            if "invalidserviceerror" in combined or "tunneld" in combined:
                # Le process persistant est déjà coupé : la position finira par
                # tomber. On considère l'effacement réussi côté UI.
                self.last = None
                self.mocking = False
                return
            raise SpoofError("error", (err or out).strip()[:200] or "erreur inconnue")
