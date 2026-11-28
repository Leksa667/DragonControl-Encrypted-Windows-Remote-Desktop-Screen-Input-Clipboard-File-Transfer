<div align="center">

# 🐉 DragonControl

**Encrypted remote control between two Windows PCs: screen, mouse, keyboard, clipboard, files and terminal.**

Created by **[Leksa667](https://github.com/Leksa667) from Netari**

![Version](https://img.shields.io/badge/version-1.0.7-orange)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows)
![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)

<img src="docs/screenshot.png" width="420" alt="DragonControl main window">

</div>

---

## Overview

DragonControl links two trusted Windows PCs (for example a desktop and a
laptop) so you can work on one from the other, at home or on the road:

- **Remote screen**: DXGI Desktop Duplication capture (HDR aware) with a GDI
  fallback, up to 60 fps, tile-based rendering in the viewer.
- **Mouse and keyboard**: Win, Alt+Tab and shortcuts are forwarded while the
  viewer has focus; held keys are released automatically if the link drops.
- **Shared clipboard**: text, images and files (up to 500 MB).
- **File drag-and-drop** to the other PC.
- **Remote terminal** (PowerShell) and a **`dc` command line** to drive
  everything without the UI.
- **Automatic discovery** on the local network, automatic fallback to
  **Tailscale** when you are away from home.
- **Nothing to click on the controlled PC** in daily use: only the one-time
  pairing asks for a confirmation.

> The user interface is in French.

## Requirements

- Windows 10 or 11 on both PCs
- Python 3.13 or newer (the installer uses `py -3.15` when available,
  otherwise `python`)
- Both PCs on the same local network, or on the same
  [Tailscale](https://tailscale.com/download) account

## Installation (on each PC)

```powershell
git clone https://github.com/Leksa667/DragonControl-Encrypted-Windows-Remote-Desktop-Screen-Input-Clipboard-File-Transfer.git DragonControl
cd DragonControl
powershell -ExecutionPolicy Bypass -File install.ps1
```

Or download the zip from the [latest release](../../releases/latest), extract
it and run `install.ps1` from that folder.

The installer creates a virtual environment with pinned dependencies
(`requirements.txt`), a **DragonControl** shortcut on the desktop, the `dc`
command in the user PATH, and a firewall rule (inbound TCP+UDP 47800, local
network + Tailscale, `pythonw.exe` only). Nothing starts with Windows unless
you tick the option in the app.

Options: `-NoFirewall` (no firewall rule), `-FirewallOnly` (only the rule, for
example after installing Tailscale), `-Admin`, `-AdminOnly`, `-RemoveAdmin`
(see below).

## First run

1. Start DragonControl on both PCs.
2. On one of them, the other PC shows up under « PC trouvés » (found PCs) →
   **Associer** (pair).
3. On the other PC, a window asks you to **Accepter** (accept). The same
   4-digit code is shown on both sides. Done, for good.

## Daily use

| I want to… | I do… |
|---|---|
| See and control the other PC | **Voir et contrôler l'écran** (view and control the screen) |
| Copy and paste | Ctrl+C on one PC, Ctrl+V on the other: text, images and files up to 500 MB |
| Send files | Drop them on the DragonControl window or on the viewer → *Desktop\DragonControl Reçus* on the other PC |
| Run commands | **Terminal** (PowerShell on the other PC) or `dc run "…"` |
| Cut access | **Couper** (cut) button on the red banner, or untick the permissions |

## Command line (`dc`)

```
dc status
dc run "Get-Process | Sort CPU -desc | select -f 5"
dc push .\build.zip             dc push .\site --dest D:\www
dc pull "C:\Users\Me\Desktop\notes.txt" .
dc shot screen.png --scale 0.5
dc click 640 400 --double       dc type "hello"         dc key ctrl+shift+esc
dc clip                         dc clip "text to put over there"
dc unblock                      minimizes the admin window that blocks mouse/keyboard over there
dc --version
```

## Administrator mode (optional)

Windows does not let a normal program control a window started as
administrator. To control everything, DragonControl can run as administrator:

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -AdminOnly     # enable (one UAC click, once)
powershell -ExecutionPolicy Bypass -File install.ps1 -RemoveAdmin   # back to normal mode
```

This creates the « DragonControl » scheduled task (highest privileges, no UAC
prompt on each start). The desktop shortcut and the « start with Windows »
option go through it automatically.

> ⚠️ In administrator mode, **remote commands (Terminal, `dc run`) run as
> administrator** on that PC, and the other PC can control elevated windows.
> The lock screen and UAC prompts stay out of reach. To stop the elevated app:
> tray icon > Quitter (quit), or `schtasks /end /tn DragonControl`.

## If the mouse or keyboard stop responding

- **Red « fenêtre administrateur » banner** (admin window): click **Réduire la
  fenêtre administrateur** (minimize the admin window) or run `dc unblock`;
  everything works again right away.
- **Red « écran sécurisé » banner** (secure desktop): lock screen or UAC
  prompt, which cannot be controlled remotely.
- **Orange « reconnexion… » banner** (reconnecting): the link dropped (Wi-Fi,
  sleep, reboot). The viewer reconnects by itself.

## On the road

Install [Tailscale](https://tailscale.com/download) on both PCs with the same
account, then run `install.ps1 -FirewallOnly` again. DragonControl also
listens on the Tailscale address (100.x) and switches to it automatically
when the local network does not answer.

## Security

- **Pairing**: ephemeral X25519 plus a 4-digit verification code shown on
  both sides; no secret ever travels over the network. The key is stored
  encrypted with DPAPI (`%APPDATA%\DragonControl\config.json`).
- **Every connection**: mutual challenge-response bound to roles, names and
  nonces, plus an ephemeral X25519 exchange (forward secrecy), then
  AES-256-GCM with separate HKDF keys per direction.
- **Listening** only on the local network IP and the Tailscale IP, never on
  0.0.0.0. Repeated failures from one IP block it for 60 s.
- **Logs**: `%APPDATA%\DragonControl\dragoncontrol.log` and `commandes.log`
  (every command run, with time, origin and exit code).

DragonControl gives one PC full control over the other: only pair machines
you own. To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Project layout

```
DragonControl.pyw        graphical app (launcher)
dc.py                    « dc » command line
install.ps1              Windows installer
dragoncontrol/
  capture.py             DXGI screen capture (ctypes) + GDI fallback
  net.py                 pairing, handshake, encrypted frames
  services.py            controlled-PC side: screen, input, files, commands
  client.py              viewer side
  gui.py                 Tk user interface
  cli.py                 « dc » commands
  config.py              configuration, DPAPI-protected key
  discovery.py           UDP discovery on the local network
  transfer.py            file transfer
  winapi.py              Win32 calls (SendInput, clipboard, integrity level)
tests/loopback_test.py   end-to-end test on a single machine
docs/screenshot.png      screenshot
```

## Tests

```powershell
.venv\Scripts\python.exe tests\loopback_test.py
```

Starts two instances on the same machine (127.0.0.1 and 127.0.0.2) and checks
pairing, commands, file transfers, screen streaming, clipboard and recovery
after a brutal disconnect.

## Author

**Leksa667 from Netari** | [github.com/Leksa667](https://github.com/Leksa667)

## License

[MIT](LICENSE) © 2026 Leksa667 / Netari
