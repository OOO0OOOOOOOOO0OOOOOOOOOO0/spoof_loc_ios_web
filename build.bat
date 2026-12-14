@echo off
REM ==========================================================================
REM  Spoof Loc iOS — construction de l'exe (PyInstaller)
REM  Sortie : dist\SpoofLocIOS.exe
REM
REM  Par defaut : build FENETRE + AUTONOME (~260 Mo).
REM    -> vraie fenetre d'application (globe), AUCUNE console visible,
REM       PyQt6/QtWebEngine + pymobiledevice3 embarques, zero dependance.
REM
REM  Variantes :
REM    build.bat console  -> exe console autonome (serveur + navigateur, ~70 Mo)
REM    build.bat light    -> exe console leger (python systeme requis, ~9 Mo)
REM
REM  Prerequis pour construire : pip install pyinstaller (Python systeme).
REM ==========================================================================
cd /d "%~dp0"
chcp 65001 >nul

if /I "%~1"=="light" (
    echo Construction LEGERE ^(console, python systeme requis a l'execution^)...
    python -m PyInstaller spoofloc.spec --noconfirm --clean
) else if /I "%~1"=="console" (
    echo Construction CONSOLE AUTONOME ^(serveur + navigateur^)...
    python -m PyInstaller spoofloc_standalone.spec --noconfirm --clean
) else (
    echo Construction FENETRE AUTONOME ^(fenetre d'app, aucune console^)...
    python -m PyInstaller spoofloc_gui.spec --noconfirm --clean
)

echo.
echo Termine. L'exe est dans : dist\SpoofLocIOS.exe
echo Copie config.json a cote de l'exe si tu veux changer le mot de passe.
pause
