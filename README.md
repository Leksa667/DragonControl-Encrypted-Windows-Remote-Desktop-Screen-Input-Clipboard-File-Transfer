<div align="center">

# 🐉 DragonControl

**Contrôle complet entre deux PC Windows — écran, souris, clavier, presse-papiers, fichiers et terminal.**

Créé par **[Leksa667](https://github.com/Leksa667) from Netari**

![Version](https://img.shields.io/badge/version-1.0.7-orange)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows)
![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white)
![Licence](https://img.shields.io/badge/licence-MIT-green)

<img src="assets/dragon.png" width="128" alt="DragonControl">

</div>

---

## Présentation

DragonControl relie deux PC Windows de confiance (par exemple un PC fixe et un
portable) pour travailler sur l'un depuis l'autre, à la maison comme en
déplacement :

- **Écran à distance** : capture DXGI (Desktop Duplication, HDR géré) avec
  repli GDI, jusqu'à 60 images/s, affichage par tuiles.
- **Souris et clavier** : Win, Alt+Tab et les raccourcis passent tant que la
  visionneuse a le focus ; les touches enfoncées sont relâchées en cas de
  coupure.
- **Presse-papiers partagé** : texte, images et fichiers (jusqu'à 500 Mo).
- **Glisser-déposer de fichiers** vers l'autre PC.
- **Terminal à distance** (PowerShell) et **ligne de commande `dc`** pour tout
  piloter sans interface.
- **Découverte automatique** sur le réseau local, bascule automatique sur
  **Tailscale** hors de la maison.
- **Rien à cliquer côté PC contrôlé** au quotidien : seule l'association
  initiale demande une confirmation.

## Prérequis

- Windows 10 ou 11 sur les deux PC
- Python 3.13 ou plus récent (le script d'installation utilise `py -3.15` s'il
  est disponible, sinon `python`)
- Les deux PC sur le même réseau local, ou sur le même compte
  [Tailscale](https://tailscale.com/download)

## Installation (sur chaque PC)

```powershell
git clone https://github.com/Leksa667/DragonControl.git
cd DragonControl
powershell -ExecutionPolicy Bypass -File install.ps1
```

Le script crée un environnement virtuel avec les dépendances figées
(`requirements.txt`), le raccourci **DragonControl** sur le Bureau, la commande
`dc` dans le PATH utilisateur, et une règle pare-feu (TCP+UDP 47800 entrant,
réseau local + Tailscale, uniquement pour `pythonw.exe`). Rien ne se lance au
démarrage de Windows sauf si tu coches l'option dans l'appli.

Options : `-NoFirewall` (sans règle pare-feu), `-FirewallOnly` (seulement la
règle, par exemple après avoir installé Tailscale), `-Admin`, `-AdminOnly`,
`-RemoveAdmin` (voir plus bas).

## Première utilisation

1. Lance DragonControl sur les deux PC.
2. Sur l'un des deux, l'autre PC apparaît dans « PC trouvés » → **Associer**.
3. Sur l'autre PC, une fenêtre demande **Accepter**. Le même code à 4 chiffres
   s'affiche des deux côtés. C'est fini, pour toujours.

## Au quotidien

| Je veux… | Je fais… |
|---|---|
| Voir et piloter l'autre PC | **Voir et contrôler l'écran** |
| Copier-coller | Ctrl+C sur un PC, Ctrl+V sur l'autre : texte, images et fichiers jusqu'à 500 Mo |
| Envoyer des fichiers | Glisse-les sur la fenêtre DragonControl ou la visionneuse → *Bureau\DragonControl Reçus* de l'autre PC |
| Lancer des commandes | **Terminal** (PowerShell de l'autre PC) ou `dc run "…"` |
| Couper l'accès | Bouton **Couper** du bandeau rouge, ou décocher les autorisations |

## Ligne de commande (`dc`)

```
dc status
dc run "Get-Process | Sort CPU -desc | select -f 5"
dc push .\build.zip             dc push .\site --dest D:\www
dc pull "C:\Users\Moi\Desktop\notes.txt" .
dc shot ecran.png --scale 0.5
dc click 640 400 --double       dc type "bonjour"       dc key ctrl+shift+esc
dc clip                         dc clip "texte à mettre là-bas"
dc unblock                      réduit la fenêtre admin qui bloque souris/clavier là-bas
dc --version
```

## Mode administrateur (optionnel)

Windows interdit à un programme normal de piloter une fenêtre lancée en
administrateur. Pour pouvoir tout piloter, DragonControl peut tourner en
administrateur :

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -AdminOnly     # activer (un clic UAC, une seule fois)
powershell -ExecutionPolicy Bypass -File install.ps1 -RemoveAdmin   # revenir au mode normal
```

Cela crée la tâche planifiée « DragonControl » (droits les plus élevés, sans
fenêtre UAC à chaque lancement). Le raccourci du Bureau et « Lancer au
démarrage de Windows » passent automatiquement par elle.

> ⚠️ En mode administrateur, **les commandes à distance (Terminal, `dc run`)
> s'exécutent en administrateur** sur ce PC, et l'autre PC peut piloter les
> fenêtres élevées. L'écran de verrouillage et les fenêtres UAC restent
> inaccessibles. Pour arrêter l'appli élevée : icône près de l'horloge >
> Quitter (ou `schtasks /end /tn DragonControl`).

## Si la souris ou le clavier ne répondent plus

- **Bandeau rouge « fenêtre administrateur »** : clique **Réduire la fenêtre
  administrateur** (ou `dc unblock`) : tout remarche aussitôt.
- **Bandeau rouge « écran sécurisé »** : écran de verrouillage ou fenêtre UAC,
  impossible à piloter à distance.
- **Bandeau orange « reconnexion… »** : la connexion a sauté (Wi-Fi, veille,
  redémarrage). La visionneuse se reconnecte toute seule.

## En déplacement

Installe [Tailscale](https://tailscale.com/download) sur les deux PC avec le
même compte, puis relance `install.ps1 -FirewallOnly`. DragonControl écoute
aussi sur l'adresse Tailscale (100.x) et bascule tout seul dessus quand le
réseau local ne répond pas.

## Sécurité

- **Association** : X25519 éphémère + code de vérification à 4 chiffres
  affiché des deux côtés, aucun secret ne circule. La clé est stockée chiffrée
  par DPAPI (`%APPDATA%\DragonControl\config.json`).
- **Chaque connexion** : défi-réponse mutuel lié aux rôles, aux noms et aux
  nonces, plus un X25519 éphémère (confidentialité persistante), puis
  AES-256-GCM avec des clés HKDF distinctes par direction.
- **Écoute** seulement sur l'IP du réseau local et l'IP Tailscale, jamais sur
  0.0.0.0. Les échecs répétés d'une IP la bloquent 60 s.
- **Journal** : `%APPDATA%\DragonControl\dragoncontrol.log` et `commandes.log`
  (chaque commande exécutée, avec l'heure, l'origine et le code de retour).

DragonControl donne un contrôle total d'un PC à l'autre : ne l'associe
qu'entre des machines qui t'appartiennent. Pour signaler une faille, voir
[SECURITY.md](SECURITY.md).

## Structure du projet

```
DragonControl.pyw        interface graphique (lanceur)
dc.py                    ligne de commande « dc »
install.ps1              installation Windows
dragoncontrol/
  capture.py             capture d'écran DXGI (ctypes) + repli GDI
  net.py                 association, poignée de main, trames chiffrées
  services.py            côté PC contrôlé : écran, entrées, fichiers, commandes
  client.py              côté visionneuse
  gui.py                 interface Tk
  cli.py                 commandes « dc »
  config.py              configuration, clé protégée par DPAPI
  discovery.py           découverte UDP sur le réseau local
  transfer.py            transfert de fichiers
  winapi.py              appels Win32 (SendInput, presse-papiers, niveau d'intégrité)
tests/loopback_test.py   test de bout en bout sur une seule machine
```

## Tests

```powershell
.venv\Scripts\python.exe tests\loopback_test.py
```

Lance deux instances sur la même machine (127.0.0.1 et 127.0.0.2) et vérifie
l'association, les commandes, les transferts et la reprise après coupure.

## English summary

DragonControl is a remote-control tool between two trusted Windows PCs:
screen streaming (DXGI desktop duplication, up to 60 fps), mouse and keyboard,
shared clipboard (text, images, files), file drag-and-drop, remote PowerShell
terminal and a `dc` command line. Pairing uses ephemeral X25519 with a 4-digit
verification code; every connection is mutually authenticated and encrypted
with AES-256-GCM. Works on the LAN and over Tailscale. Install with
`install.ps1` on both PCs. The UI and docs are in French.

## Auteur

**Leksa667 from Netari** — [github.com/Leksa667](https://github.com/Leksa667)

## Licence

[MIT](LICENSE) © 2026 Leksa667 / Netari
