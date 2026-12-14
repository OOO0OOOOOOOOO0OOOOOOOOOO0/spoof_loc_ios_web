# -*- coding: utf-8 -*-
"""
app_gui.py — Fenêtre graphique native (PyQt6 + QtWebEngine) pour Spoof Loc iOS.

Au lieu d'ouvrir deux terminaux (serveur + tunnel) puis un onglet de navigateur,
cet exécutable :
  1) affiche une fenêtre de DÉMARRAGE (barre de progression + pourcentage)
     pendant que le tunnel RemoteXPC et le serveur HTTP local se lancent EN
     TÂCHE DE FOND (aucune console visible) ;
  2) affiche ensuite l'interface (globe MapLibre) dans une VRAIE fenêtre
     d'application via un moteur Chromium embarqué (QtWebEngine) ;
  3) arrête proprement le serveur quand on ferme la fenêtre.

L'accès local (127.0.0.1) est auto-authentifié côté serveur : pas de mot de
passe à taper dans la fenêtre ; le mot de passe ne sert que pour l'accès
distant (téléphone via WiFi / Tailscale), toujours possible en parallèle.
"""

import os
import sys
import threading
import time


# ── 0) Flux standards en mode fenêtré ───────────────────────────────────────────
# En build fenêtré (console=False), sys.stdin/stdout/stderr valent None. Or
# pymobiledevice3 importe inquirer3 → blessed, qui appelle stream.fileno() sur
# ces flux → « AttributeError: 'NoneType' object has no attribute 'fileno' ».
#
# IMPORTANT : blessed lit sys.__stdout__ (blessed/terminal.py:406), PAS
# sys.stdout. Il faut donc patcher AUSSI les versions « dunder »
# (__stdin__/__stdout__/__stderr__), sinon le crash persiste sur le
# self-invoke --pmd3 (tunneld). On remplace tout flux None par le
# périphérique nul AVANT tout import de pymobiledevice3.
def _ensure_std_streams():
    for _name, _mode in (("stdin", "r"), ("stdout", "w"), ("stderr", "w")):
        _devnull = None
        for _attr in (_name, "__%s__" % _name):   # ex: stdout ET __stdout__
            if getattr(sys, _attr, None) is None:
                if _devnull is None:
                    try:
                        _devnull = open(os.devnull, _mode, encoding="utf-8")
                    except Exception:  # noqa: BLE001
                        break
                setattr(sys, _attr, _devnull)


_ensure_std_streams()


# ── 1) Ré-invocation CLI pymobiledevice3 (exe autonome) ─────────────────────────
# DOIT être tout en haut, AVANT d'importer Qt : tunneld est relancé via
# «  SpoofLocIOS.exe --pmd3 remote tunneld  ». Ce chemin ne doit pas démarrer Qt.
if len(sys.argv) > 1 and sys.argv[1] == "--pmd3":
    from pymobiledevice3.__main__ import main as _pmd3_main
    sys.argv = ["pymobiledevice3"] + sys.argv[2:]
    _pmd3_main()
    sys.exit(0)

# QtWebEngine gelé : le bac à sable Chromium pose souvent problème dans un exe.
# On le désactive et on force l'usage du GPU (globe WebGL fluide sur la RTX).
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--no-sandbox --ignore-gpu-blocklist --enable-gpu-rasterization",
)

import server  # noqa: E402  (import après le garde --pmd3 volontairement)

from PyQt6.QtCore import Qt, QUrl, QThread, pyqtSignal  # noqa: E402
from PyQt6.QtGui import QGuiApplication  # noqa: E402
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QProgressBar,
)


# ── Fenêtre de démarrage (splash + barre de progression) ─────────────────────────

class SplashWindow(QWidget):
    """Petite fenêtre sombre, sans bordure, montrant l'avancement du lancement."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFixedSize(460, 240)

        root = QWidget(self)
        root.setObjectName("card")
        root.setGeometry(0, 0, 460, 240)

        lay = QVBoxLayout(root)
        lay.setContentsMargins(36, 32, 36, 32)
        lay.setSpacing(14)

        title = QLabel("Localisation · Globe")
        title.setObjectName("title")

        sub = QLabel("Préparation de l'environnement sécurisé…")
        sub.setObjectName("sub")
        sub.setWordWrap(True)

        self.status = QLabel("Initialisation…")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)

        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addStretch(1)
        lay.addWidget(self.status)
        lay.addWidget(self.bar)

        self.setStyleSheet(
            """
            #card {
                background: #0a0e18;
                border: 1px solid #1f2937;
                border-radius: 18px;
            }
            #title {
                color: #f5f7fa;
                font-size: 20px;
                font-weight: 700;
                letter-spacing: 0.3px;
            }
            #sub    { color: #7c8aa5; font-size: 12px; }
            #status { color: #aeb9cc; font-size: 12px; }
            QProgressBar {
                background: #131a29;
                border: none;
                border-radius: 8px;
                height: 14px;
                color: #cfd8e6;
                font-size: 10px;
                text-align: center;
            }
            QProgressBar::chunk {
                border-radius: 8px;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                           stop:0 #0a84ff, stop:1 #34c1ff);
            }
            """
        )

    def show_centered(self):
        self.show()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(
                geo.center().x() - self.width() // 2,
                geo.center().y() - self.height() // 2,
            )

    def update_progress(self, pct: int, text: str):
        self.bar.setValue(int(pct))
        self.status.setText(text)


# ── Démarrage du backend dans un thread (garde l'UI fluide) ──────────────────────

class BackendWorker(QThread):
    """Lance tunnel + serveur en émettant l'avancement vers la fenêtre de splash."""

    progress = pyqtSignal(int, str)
    finished_ok = pyqtSignal(object)   # émet le httpd (ou None si port déjà pris)

    def run(self):
        self.progress.emit(6, "Initialisation…")
        time.sleep(0.2)

        # 1) Tunnel RemoteXPC (admin, fenêtre cachée).
        self.progress.emit(15, "Démarrage du tunnel sécurisé (accepte l'UAC)…")
        try:
            server.start_tunneld_bg()
        except Exception:  # noqa: BLE001
            pass

        # Attend que le tunnel réponde (jusqu'à ~15 s), progression 15→55 %.
        for i in range(30):
            try:
                if server._tunneld_up():
                    break
            except Exception:  # noqa: BLE001
                pass
            self.progress.emit(min(15 + i, 55), "Établissement du tunnel…")
            time.sleep(0.5)

        # 2) Serveur HTTP local.
        self.progress.emit(62, "Démarrage du serveur local…")
        httpd = None
        try:
            httpd = server.create_httpd()
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
        except OSError:
            pass  # port déjà utilisé → une autre instance sert l'UI

        # 3) Détection de l'iPhone (met le cache à chaud pour l'UI).
        self.progress.emit(82, "Recherche de l'iPhone…")
        try:
            server.CONTROLLER.detect(force=True)
        except Exception:  # noqa: BLE001
            pass

        self.progress.emit(96, "Ouverture de l'interface…")
        time.sleep(0.2)
        self.progress.emit(100, "Prêt !")
        time.sleep(0.15)
        self.finished_ok.emit(httpd)


class MainWindow(QMainWindow):
    def __init__(self, url: str):
        super().__init__()
        self.setWindowTitle("Localisation · Globe")
        self.resize(1180, 820)
        self.setMinimumSize(420, 640)          # ok aussi en fenêtre étroite

        self.view = QWebEngineView(self)
        self.view.setUrl(QUrl(url))
        self.setCentralWidget(self.view)

        # Fond sombre pendant le chargement (évite un flash blanc).
        self.setStyleSheet("background:#05070c;")
        self.view.page().setBackgroundColor(Qt.GlobalColor.black)


def main():
    QGuiApplication.setDesktopFileName("SpoofLocIOS")
    app = QApplication(sys.argv)
    app.setApplicationName("Spoof Loc iOS")

    splash = SplashWindow()
    splash.show_centered()

    # Références gardées pour éviter le ramasse-miettes prématuré.
    state = {"httpd": None, "win": None}

    worker = BackendWorker()
    worker.progress.connect(splash.update_progress)

    def _on_ready(httpd):
        state["httpd"] = httpd
        win = MainWindow(f"http://127.0.0.1:{server.PORT}/")
        state["win"] = win
        win.show()
        splash.close()

    worker.finished_ok.connect(_on_ready)
    worker.start()

    code = app.exec()

    # Fermeture propre : on retire la position posée puis on coupe le serveur.
    try:
        server.CONTROLLER.clear_location()
    except Exception:  # noqa: BLE001
        pass
    httpd = state.get("httpd")
    if httpd is not None:
        try:
            httpd.shutdown()
        except Exception:  # noqa: BLE001
            pass
    sys.exit(code)


if __name__ == "__main__":
    main()
