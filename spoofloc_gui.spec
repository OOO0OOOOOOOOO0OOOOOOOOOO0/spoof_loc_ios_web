# -*- mode: python ; coding: utf-8 -*-
"""
spoofloc_gui.spec — exe FENÊTRÉ + AUTONOME (PyQt6/QtWebEngine + pymobiledevice3).

Résultat : SpoofLocIOS.exe qui ouvre une vraie fenêtre d'application (globe),
sans aucune console visible (ni serveur, ni tunnel), et sans dépendre d'un
Python installé sur la machine.

  - console=False  -> pas de terminal derrière la fenêtre.
  - PyQt6 + QtWebEngine embarqués (moteur Chromium pour le globe WebGL).
  - pymobiledevice3 embarqué + ré-invocation « --pmd3 » (voir app_gui.py).

Build :  pyinstaller spoofloc_gui.spec --noconfirm --clean
Sortie :  dist/SpoofLocIOS.exe  (lourd, ~200 Mo, 100 % autonome)
"""

import os
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

datas = [('web', 'web')]
binaries = []
hiddenimports = [
    'PyQt6.QtWebEngineWidgets', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebChannel',
    'PyQt6.QtNetwork', 'PyQt6.QtPrintSupport', 'PyQt6.QtWebSockets',
]

# 1) pymobiledevice3 : tout + sous-modules cli dynamiques.
_d, _b, _h = collect_all('pymobiledevice3')
datas += _d; binaries += _b; hiddenimports += _h
hiddenimports += collect_submodules('pymobiledevice3')

# 2) Dépendances (data/natif/dynamiques). Chacune est optionnelle.
for _pkg in (
    'cryptography', 'cffi', 'construct', 'ipsw_parser', 'zeroconf',
    'ifaddr', 'pygments', 'typer', 'click', 'rich', 'typer_injector',
    'opack', 'developer_disk_image', 'pykdebugparser', 'nest_asyncio',
    'srptools', 'qh3', 'aioquic', 'pyusb', 'usb', 'hyperframe', 'hpack',
    'inquirer3', 'readchar', 'wsproto', 'ssrf_filter',
):
    try:
        _d, _b, _h = collect_all(_pkg)
        datas += _d; binaries += _b; hiddenimports += _h
    except Exception:
        pass

# 2b) pytun_pmd3 : wintun.dll chargée par chemin relatif → on préserve l'arbre.
try:
    import pytun_pmd3
    _base = os.path.dirname(pytun_pmd3.__file__)
    for _root, _dirs, _files in os.walk(os.path.join(_base, 'wintun')):
        for _f in _files:
            _src = os.path.join(_root, _f)
            _rel = os.path.relpath(_src, _base)
            datas.append((_src, os.path.join('pytun_pmd3', os.path.dirname(_rel))))
    hiddenimports += collect_submodules('pytun_pmd3')
except Exception:
    pass

# 3) Métadonnées interrogées au runtime (importlib.metadata.version).
for _pkg in (
    'readchar', 'inquirer3', 'pymobiledevice3', 'typer', 'click', 'rich',
    'cryptography', 'zeroconf', 'construct',
):
    try:
        datas += copy_metadata(_pkg)
    except Exception:
        pass

block_cipher = None

a = Analysis(
    ['app_gui.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='SpoofLocIOS',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX peut corrompre des DLL Qt -> on désactive.
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,      # <<< FENÊTRÉ : aucune console.
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
