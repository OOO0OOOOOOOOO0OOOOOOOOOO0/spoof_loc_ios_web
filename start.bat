@echo off
REM ==========================================================================
REM  Spoof Loc iOS — lanceur
REM  1) Lance le tunnel RemoteXPC de pymobiledevice3 EN ADMIN (fenetre separee)
REM  2) Lance le serveur web (fenetre courante)
REM
REM  Prerequis : iPhone branche en USB, deverrouille, confiance accordee au PC.
REM  Python SYSTEME (le venv du projet iOS de reference est casse).
REM ==========================================================================
cd /d "%~dp0"
chcp 65001 >nul

echo.
echo [1/2] Lancement du tunnel RemoteXPC (fenetre ADMIN — accepte l'UAC)...
powershell -NoProfile -Command "Start-Process python -ArgumentList '-m','pymobiledevice3','remote','tunneld' -Verb RunAs"

echo       Attente de l'etablissement du tunnel (6 s)...
timeout /t 6 /nobreak >nul

echo.
echo [2/2] Demarrage du serveur web.
echo       Ouvre l'adresse affichee ci-dessous depuis ton telephone / PC.
echo.
python server.py

pause
