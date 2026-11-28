# Changelog

DragonControl | by Leksa667 from Netari

## 1.0.7
- DXGI Desktop Duplication screen capture in pure ctypes, with GDI fallback:
  up to 60 fps at 1080p instead of ~19.
- HDR screens: floating-point capture converted to sRGB using the Windows SDR
  white level (no more overexposed image).

## 1.0.6
- Viewer: tile-based rendering, only changed areas are redrawn (a blinking
  cursor no longer repaints the whole screen).

## 1.0.5
- The command timeout is no longer used as the TCP connect timeout (much
  faster commands away from home).

## 1.0.4
- Optional administrator mode (« DragonControl » scheduled task,
  `install.ps1 -Admin / -AdminOnly / -RemoveAdmin`).

## 1.0.3
- Heartbeat and automatic viewer reconnection; held keys released after a
  brutal disconnect.
- Non-blocking sends (queue + writer thread).
- Detection of the admin window that blocks mouse and keyboard, `dc unblock`
  command.

## 1.0.2
- Pairing confirmed on both sides.
- Discovery no longer rewrites the configuration.
- Remote clipboard gated by the sharing switch.

## 1.0.0
- First release: screen, mouse/keyboard, clipboard, files, remote terminal,
  `dc` command.
