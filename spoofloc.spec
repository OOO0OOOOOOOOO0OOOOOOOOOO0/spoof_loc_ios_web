# -*- mode: python ; coding: utf-8 -*-
"""
spoofloc.spec — recette PyInstaller pour « Spoof Loc iOS ».

On NE bundle PAS pymobiledevice3 : le serveur l'appelle via le Python SYSTÈME
en subprocess (voir ios_controller._find_python). L'exe n'embarque donc que
le serveur stdlib + les assets web/. Résultat : un binaire léger et robuste.

Build :  pyinstaller spoofloc.spec --noconfirm
Sortie :  dist/SpoofLocIOS.exe
"""

block_cipher = None

a = Analysis(
    ['server.py'],
    pathex=[],
    binaries=[],
    # Embarque tout le dossier web/ (index/login/css/js/vendor) sous « web/ ».
    datas=[('web', 'web')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # pymobiledevice3 est volontairement exclu (appelé via python système).
    excludes=['pymobiledevice3'],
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
    console=True,          # garde la console (bannière + adresses + logs tunnel)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
