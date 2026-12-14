# -*- mode: python ; coding: utf-8 -*-
"""
spoofloc_standalone.spec — exe AUTONOME (pymobiledevice3 EMBARQUÉ).

Contrairement à spoofloc.spec (qui appelle le Python système), cet exe embarque
tout pymobiledevice3 + ses dépendances natives. Il ne dépend d'AUCUN Python
installé sur la machine. L'exe se ré-invoque lui-même via « --pmd3 » pour jouer
la CLI pymobiledevice3 (serveur ET tunneld), voir server.py.

Le piège classique : pymobiledevice3 charge ses sous-commandes dynamiquement
(importlib.import_module("pymobiledevice3.cli.…")), invisibles pour l'analyse
statique de PyInstaller. On les ramasse donc explicitement via collect_submodules
+ collect_all, ainsi que les fichiers de données / binaires natifs (cryptography,
cffi, construct, etc.).

Build :  pyinstaller spoofloc_standalone.spec --noconfirm --clean
Sortie :  dist/SpoofLocIOS.exe  (plus lourd, mais 100 % autonome)
"""

import os
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

datas = [('web', 'web')]
binaries = []
hiddenimports = []

# 1) pymobiledevice3 : tout (code + data + natif) + ses sous-modules cli dynamiques.
_d, _b, _h = collect_all('pymobiledevice3')
datas += _d; binaries += _b; hiddenimports += _h
hiddenimports += collect_submodules('pymobiledevice3')

# 2) Dépendances qui embarquent data/natif ou se chargent dynamiquement.
#    On tente chacune ; si absente, on ignore (le build reste possible).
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

# 2b) pytun_pmd3 embarque wintun.dll qu'il charge par CHEMIN RELATIF
#     (pytun_pmd3/wintun/bin/amd64/wintun.dll). collect_all aplatit les .dll à
#     la racine → le chemin attendu casse. On recopie donc l'arbre wintun/ tel
#     quel, en préservant la structure de dossiers.
try:
    import pytun_pmd3
    _base = os.path.dirname(pytun_pmd3.__file__)
    _wintun = os.path.join(_base, 'wintun')
    for _root, _dirs, _files in os.walk(_wintun):
        for _f in _files:
            _src = os.path.join(_root, _f)
            _rel = os.path.relpath(_src, _base)          # wintun/bin/amd64/wintun.dll
            datas.append((_src, os.path.join('pytun_pmd3', os.path.dirname(_rel))))
    hiddenimports += collect_submodules('pytun_pmd3')
except Exception:
    pass

# 3) Métadonnées (dist-info) : certains paquets interrogent importlib.metadata
#    .version() au runtime (ex. readchar via inquirer3) → il faut embarquer
#    leur métadonnée sinon PackageNotFoundError.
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
    ['server.py'],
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
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
