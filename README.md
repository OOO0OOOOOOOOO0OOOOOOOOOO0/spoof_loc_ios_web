# Spoof Loc iOS (web)

Simule la position GPS d'un iPhone branché en USB à un PC Windows, et pilote-la depuis un navigateur : sur le PC, ou depuis un téléphone via le WiFi ou Tailscale.

Le PC fait tourner un petit serveur HTTP (bibliothèque standard de Python) qui sert une interface web avec un globe MapLibre. Quand tu choisis un lieu, le serveur pose la position sur l'iPhone grâce au service développeur `simulate-location` de [pymobiledevice3](https://github.com/doronz88/pymobiledevice3). La position tient tant que le serveur tourne.

## Fonctionnalités

- Globe interactif : clique sur la carte ou cherche une adresse pour poser la position.
- Recherche d'adresses avec autocomplétion : [Photon](https://photon.komoot.io), puis [Nominatim](https://nominatim.openstreetmap.org) en secours.
- Historique (15 derniers lieux) et favoris, enregistrés dans `data.json`.
- Bouton pour rendre la vraie position à l'iPhone.
- Accès distant protégé par un mot de passe ; aucun mot de passe en local (`127.0.0.1`).
- Version fenêtrée (PyQt6 + QtWebEngine) qui lance le tunnel et le serveur en arrière-plan, sans console.

## Prérequis

- Windows 10/11 et Python 3 (le Python du système).
- Un iPhone sous iOS 17 ou plus récent, avec le **mode développeur** activé.
- L'iPhone branché en USB, déverrouillé, et ayant fait confiance au PC.
- Les droits administrateur, pour lancer le tunnel RemoteXPC.

```bash
pip install -r requirements.txt
```

Pour la version fenêtrée ou pour construire l'exe, il faut aussi :

```bash
pip install PyQt6 PyQt6-WebEngine pyinstaller
```

## Utilisation

1. Branche l'iPhone, déverrouille-le.
2. Lance `start.bat`. Il ouvre le tunnel `pymobiledevice3 remote tunneld` dans une fenêtre admin (accepte l'UAC), puis démarre le serveur.
3. Ouvre l'adresse affichée dans la console (port **8770**) :
   - sur le PC : `http://127.0.0.1:8770`
   - depuis un autre appareil : `http://<IP-du-PC>:8770` (WiFi ou Tailscale)

Lancement manuel, sans le `.bat` :

```bash
python -m pymobiledevice3 remote tunneld   # dans un terminal admin
python server.py
```

Pour la fenêtre d'application : `python app_gui.py`.

## Mot de passe

Le mot de passe de l'accès distant se trouve dans `config.json` :

```json
{ "password": "changeme" }
```

**Change-le avant d'ouvrir l'accès depuis le réseau** : le serveur écoute sur toutes les interfaces (`0.0.0.0`).

## Construire l'exe

```bash
build.bat           # fenêtre autonome, sans console (~260 Mo)
build.bat console   # console autonome, serveur + navigateur (~70 Mo)
build.bat light     # console légère, Python système requis (~9 Mo)
```

L'exe est créé dans `dist\SpoofLocIOS.exe`. Place un `config.json` à côté pour changer le mot de passe.

## API

Toutes les routes `/api/*` demandent d'être connecté, sauf en local.

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | `/api/status`, `/api/state` | État de l'iPhone et position actuelle |
| GET | `/api/search?q=…` | Recherche d'adresses |
| POST | `/api/apply` | Pose une position (`lat`, `lon`) |
| POST | `/api/clear` | Rend la vraie position |
| GET / POST | `/api/history`, `/api/history/clear` | Historique |
| GET / POST / DELETE | `/api/favorites` | Favoris |

## Structure

| Fichier | Rôle |
| --- | --- |
| `server.py` | Serveur HTTP, sessions et API JSON |
| `ios_controller.py` | Pilote pymobiledevice3 (pose et retire la position) |
| `geocode.py` | Recherche d'adresses (Photon / Nominatim) |
| `store.py` | Historique et favoris (`data.json`) |
| `app_gui.py` | Fenêtre native PyQt6 |
| `web/` | Interface (HTML, CSS, JS) |
| `*.spec` | Configurations PyInstaller |
