# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Côté « hôte » : ce que ce PC offre à son pair (écran, entrées, commandes,
fichiers, presse-papiers), plus le lien permanent entre les deux PC."""
import base64
import datetime
import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import threading
import time

from . import capture, config, net, transfer, winapi
from .discovery import Discovery

CLIP_TMP = os.path.join(tempfile.gettempdir(), "DragonControl", "clip")
QUALITY = {"auto": 65, "high": 85, "fast": 40}
FRAME_WINDOW = 3   # images envoyées sans attendre l'accusé de la précédente
MAX_FPS = 60       # plafond quand l'écran bouge
IDLE_FPS = 15      # surveillance d'un écran immobile
HB_TIMEOUT = 12.0  # visionneuse (annoncée "hb") muette plus longtemps : la session est fermée
PING_EVERY = 2.0   # l'hôte se manifeste au moins à ce rythme quand il n'envoie pas d'image
BLOCK_MSG = {
    "admin": "une fenêtre administrateur est au premier plan sur ce PC : Windows bloque la souris "
             "et le clavier envoyés par un programme non élevé",
    "secure": "écran de verrouillage ou fenêtre UAC affiché sur ce PC : ni visible ni pilotable",
}


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _append(path, line):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ écran

class ScreenSession:
    """Diffuse l'écran (régions modifiées en JPEG) et applique les entrées reçues."""

    def __init__(self, ch, host, peer, hb=False):
        self.ch = ch
        self.host = host
        self.peer = peer
        self.hb = hb                  # la visionneuse s'engage à émettre au moins toutes les 3 s
        self.last_rx = time.time()    # dernier message reçu de la visionneuse
        self.last_tx = 0.0            # dernier message envoyé à la visionneuse
        self.blocked = None           # raison du blocage de l'injection (None = tout va bien)
        self._late_up = set()         # relâchements arrivés pendant un blocage
        self._last_check = 0.0
        self._want_unblock = False
        self.mon_index = 1
        self.maxw, self.maxh = 1920, 1080
        self.quality = "auto"
        self.ack = threading.Event()  # levé tant qu'il reste de la place dans la fenêtre d'envoi
        self.ack.set()
        self._inflight = 0            # images envoyées pas encore acquittées
        self._flight_lock = threading.Lock()
        self._active_until = 0.0      # activité récente (entrée reçue, image changée) : cadence rapide
        self.force_full = True
        self.running = True
        self.monitors = []
        self.keys_down = set()
        self.buttons_down = set()

    # --- entrées
    def _monitor(self):
        mons = self.monitors
        if not mons:
            return {"left": 0, "top": 0, "width": 1, "height": 1}
        return mons[self.mon_index] if 0 < self.mon_index < len(mons) else mons[1 if len(mons) > 1 else 0]

    def _to_px(self, nx, ny):
        m = self._monitor()
        nx = min(max(float(nx), 0.0), 1.0)
        ny = min(max(float(ny), 0.0), 1.0)
        return m["left"] + nx * (m["width"] - 1), m["top"] + ny * (m["height"] - 1)

    def handle_input(self, msg):
        t = msg.get("t")
        if t == "mm":
            winapi.mouse_move(*self._to_px(msg["x"], msg["y"]))
        elif t == "mb":
            if "x" in msg:
                winapi.mouse_move(*self._to_px(msg["x"], msg["y"]))
            b = msg.get("b", "left")
            winapi.mouse_button(b, bool(msg.get("d")))
            (self.buttons_down.add if msg.get("d") else self.buttons_down.discard)(b)
            if not msg.get("d") and self.blocked:
                self._late_up.add(("b", b))  # relâchement rejeté par Windows : à refaire au déblocage
        elif t == "mw":
            winapi.mouse_wheel(int(msg.get("d", 0)), bool(msg.get("h")))
        elif t == "k":
            vk = int(msg["vk"])
            up = bool(msg.get("u"))
            winapi.key_event(vk, int(msg.get("sc", 0)), bool(msg.get("e")), up)
            (self.keys_down.discard if up else self.keys_down.add)(vk)
            if up and self.blocked:
                self._late_up.add(("k", vk))
        elif t == "type":
            winapi.type_text(str(msg.get("s", "")))
        elif t == "combo":
            winapi.key_combo(str(msg.get("s", "")))

    def release_all(self):
        for vk in list(self.keys_down):
            winapi.key_event(vk, up=True)
        for b in list(self.buttons_down):
            winapi.mouse_button(b, False)
        self.keys_down.clear()
        self.buttons_down.clear()

    def _reader(self):
        try:
            while self.running:
                msg, _ = self.ch.recv()
                self.last_rx = time.time()
                t = msg.get("t")
                if t == "ack":
                    with self._flight_lock:
                        self._inflight = max(0, self._inflight - 1)
                    self.ack.set()
                elif t == "ping":
                    pass
                elif t == "unblock":
                    self._want_unblock = True
                elif t == "cfg":
                    self.mon_index = int(msg.get("mon", self.mon_index))
                    self.maxw = max(64, int(msg.get("maxw", self.maxw)))
                    self.maxh = max(64, int(msg.get("maxh", self.maxh)))
                    self.quality = msg.get("q", self.quality)
                    self.force_full = True
                elif t == "full":
                    self.force_full = True
                else:
                    self._active_until = time.time() + 1.5  # l'écran va sans doute changer : cadence rapide
                    try:
                        self.handle_input(msg)
                    except Exception:
                        pass  # une entrée mal formée ne doit pas tuer la session
        except Exception:
            pass
        finally:
            self.running = False
            self.ack.set()

    # --- vie de la session
    def _send(self, msg, data=b""):
        self.ch.send(msg, data)
        self.last_tx = time.time()

    def _housekeeping(self):
        """Appelée à chaque tour de boucle. Renvoie False quand la session doit
        se terminer (visionneuse muette). Signale à la visionneuse quand Windows
        bloque l'injection, et se manifeste régulièrement même sans image."""
        now = time.time()
        if self.hb and now - self.last_rx > HB_TIMEOUT:
            self.host.log(f"{self.peer} ne répond plus : session écran fermée, touches relâchées")
            return False
        if self._want_unblock:
            # demandé par la visionneuse : réduire la fenêtre administrateur qui bloque
            self._want_unblock = False
            ok = winapi.dismiss_blocking_window()
            self.host.log(f"{self.peer} a demandé de réduire la fenêtre administrateur : "
                          + ("fait" if ok else "impossible"))
            self._last_check = 0.0
        if now - self._last_check > 0.5:
            self._last_check = now
            reason = winapi.input_block_reason()
            if reason != self.blocked:
                self.blocked = reason
                self._send({"t": "state", "blocked": bool(reason), "why": reason})
                if reason:
                    self.host.log(f"Souris et clavier de {self.peer} bloqués : {BLOCK_MSG[reason]}")
                else:
                    # les relâchements reçus pendant le blocage ont été rejetés : on les refait
                    self.host.replay_releases(self._late_up)
                    self._late_up.clear()
                    self.host.log(f"Souris et clavier de {self.peer} de nouveau actifs")
        if now - self.last_tx > PING_EVERY:
            self._send({"t": "ping"})
        return True

    # --- diffusion (la capture elle-même est dans capture.py : DXGI, sinon GDI)
    @staticmethod
    def _render_rows(Image, raw, w, h, W, H, ty0, ty1):
        """Lignes ty0..ty1 de l'image à la taille de la visionneuse (W x H),
        calculées à partir des seules lignes utiles de la capture brute. Donne le
        même résultat que réduire l'écran entier puis découper (la marge couvre
        le rayon du filtre), pour un coût proportionnel à la hauteur demandée."""
        stride = w * 4
        view = memoryview(raw)
        if W == w and H == h:
            return Image.frombuffer("RGB", (w, ty1 - ty0), view[ty0 * stride:ty1 * stride], "raw", "BGRX", 0, 1)
        fy = h / H
        margin = int(fy) + 2
        sa = max(0, int(ty0 * fy) - margin)
        sb = min(h, int(ty1 * fy) + 1 + margin)
        strip = Image.frombuffer("RGB", (w, sb - sa), view[sa * stride:sb * stride], "raw", "BGRX", 0, 1)
        return strip.resize((W, ty1 - ty0), Image.BILINEAR, box=(0, ty0 * fy - sa, w, ty1 * fy - sa))

    def run(self):
        import mss
        from concurrent.futures import ThreadPoolExecutor
        from PIL import Image, ImageChops
        sct = mss.MSS()
        self.monitors = sct.monitors
        self._send({"t": "info", "name": config.load()["name"], "hb": 1,
                    "monitors": [{k: m[k] for k in ("left", "top", "width", "height")}
                                 for m in self.monitors[1:]]})
        self.last_rx = time.time()
        self._last_check = 0.0
        threading.Thread(target=self._reader, daemon=True).start()
        workers = min(8, max(2, (os.cpu_count() or 4) // 2))
        pool = ThreadPoolExecutor(max_workers=workers)
        cap = None        # capture en cours (DXGI si possible, sinon GDI)
        cap_key = None
        dxgi_failures = 0
        dxgi_retry_at = 0.0
        prev = None       # dernière image connue de la visionneuse, à sa taille (W x H)
        prev_geom = None
        W = H = 0
        dirty = None
        refined = True
        last_change = 0.0
        try:
            while self.running:
                if not self._housekeeping():
                    break
                if not self.ack.wait(0.5):
                    continue
                if not self.running:
                    break
                t0 = time.perf_counter()
                now = time.time()
                mon = self._monitor()
                key = (mon["left"], mon["top"], mon["width"], mon["height"])
                if cap is not None and key != cap_key:   # la visionneuse a choisi un autre écran
                    cap.close()
                    cap = None
                    dxgi_failures, dxgi_retry_at = 0, 0.0
                if cap is None or (not cap.event_driven and now >= dxgi_retry_at):
                    new = None
                    if now >= dxgi_retry_at:
                        try:
                            new = capture.DxgiCapture(mon)
                        except Exception as e:
                            # réessayée plus tard : elle revient après un écran de
                            # verrouillage, une fenêtre UAC ou un changement de mode
                            dxgi_failures += 1
                            dxgi_retry_at = now + (5.0 if dxgi_failures < 4 else 30.0)
                            if dxgi_failures == 1:
                                self.host.log(f"Capture DXGI indisponible ({e}) : capture classique en attendant")
                    if new is not None:
                        if cap is not None:
                            cap.close()
                        cap = new
                        dxgi_failures = 0
                        self.force_full = True
                        self.host.log("Capture d'écran : DXGI"
                                      + (f" (écran HDR, blanc à {cap.white:.0f} nits)" if cap.hdr else ""))
                    elif cap is None:
                        cap = capture.GdiCapture(sct, mon)
                        self.force_full = True
                    cap_key = key
                need_full = self.force_full or prev is None
                if cap.event_driven and not need_full:
                    # l'appel attend une nouvelle image ; on se réveille au moins 4 fois
                    # par seconde pour le suivi de session, et à temps pour l'affinage
                    wait = 0.25
                    if not refined and dirty:
                        wait = min(wait, max(0.0, 0.4 - (now - last_change)) + 0.005)
                else:
                    wait = 0.0   # image complète demandée : on n'attend pas que l'écran change
                try:
                    fr = cap.grab(wait, force=need_full)
                except Exception:
                    if cap.event_driven:
                        # duplication perdue (changement de mode, bureau sécurisé...) : on la rouvre
                        cap.close()
                        cap = None
                        self.force_full = True
                        dxgi_retry_at = time.time() + 0.5
                        continue
                    # GDI sur bureau sécurisé (verrouillage, UAC) : la capture échoue ; on
                    # garde la session et on réessaie, l'image reviendra toute seule
                    self.force_full = True
                    time.sleep(0.5)
                    continue
                q = QUALITY.get(self.quality, 65)
                sub = 2
                bbox = None
                rows = None
                full = False
                if fr is not None:
                    raw, w, h = fr.raw, fr.w, fr.h
                    scale = min(self.maxw / w, self.maxh / h, 1.0)
                    if scale < 0.999:
                        W, H = max(1, round(w * scale)), max(1, round(h * scale))
                    else:
                        W, H = w, h
                    geom = (w, h, W, H)
                    full = self.force_full or prev is None or geom != prev_geom
                    if full:
                        self.force_full = False
                        dirty = None
                        prev = Image.new("RGB", (W, H))
                    rows = (0, h) if full else fr.rows
                    prev_geom = geom
                if rows:
                    # lignes de l'image envoyée touchées par le changement (2 lignes de
                    # marge : le filtre de réduction déborde sur les lignes voisines)
                    ty0 = max(0, rows[0] * H // h - 2)
                    ty1 = min(H, -(-rows[1] * H // h) + 2)
                    n = min(workers, max(1, (ty1 - ty0) // 96))
                    step = -(-(ty1 - ty0) // n)
                    old = prev

                    def work(a, full=full, old=old):
                        b = min(ty1, a + step)
                        part = self._render_rows(Image, raw, w, h, W, H, a, b)
                        if full:
                            return a, part, (0, 0, W, b - a)
                        return a, part, ImageChops.difference(part, old.crop((0, a, W, b))).getbbox()

                    starts = range(ty0, ty1, step)
                    results = list(pool.map(work, starts)) if n > 1 else [work(ty0)]
                    for a, part, box in results:   # collage après les comparaisons
                        if box:
                            prev.paste(part, (0, a))
                            box = (box[0], box[1] + a, box[2], box[3] + a)
                            bbox = box if bbox is None else (min(bbox[0], box[0]), min(bbox[1], box[1]),
                                                             max(bbox[2], box[2]), max(bbox[3], box[3]))
                if bbox:
                    x0, y0, x1, y1 = bbox
                    bbox = (x0 // 16 * 16, y0 // 16 * 16, min(W, -(-x1 // 16) * 16), min(H, -(-y1 // 16) * 16))
                    dirty = bbox if dirty is None else (min(dirty[0], bbox[0]), min(dirty[1], bbox[1]),
                                                        max(dirty[2], bbox[2]), max(dirty[3], bbox[3]))
                    last_change = time.time()
                    self._active_until = last_change + 1.5
                    refined = False
                elif not refined and dirty and time.time() - last_change > 0.4:
                    bbox, dirty, refined = dirty, None, True
                    q, sub = 92, 0
                if bbox:
                    buf = io.BytesIO()
                    prev.crop(bbox).save(buf, "JPEG", quality=q, subsampling=sub)
                    with self._flight_lock:
                        # plusieurs images peuvent être en route : le délai du réseau
                        # (aller-retour de l'accusé) ne plafonne plus la cadence
                        self._inflight += 1
                        if self._inflight >= FRAME_WINDOW:
                            self.ack.clear()
                    self._send({"t": "frame", "x": bbox[0], "y": bbox[1], "W": W, "H": H},
                               buf.getvalue())
                # Cadence. DXGI : l'attente d'une nouvelle image se fait dans grab(), il ne
                # reste qu'à plafonner. GDI : rapide tant que ça bouge ou que la visionneuse
                # agit, lente sur un écran immobile pour ne pas occuper un cœur pour rien.
                if cap.event_driven or time.time() < self._active_until:
                    period = 1 / MAX_FPS
                else:
                    period = 1 / IDLE_FPS
                dt = time.perf_counter() - t0
                if dt < period:
                    time.sleep(period - dt)
        finally:
            self.running = False
            pool.shutdown(wait=False)
            if cap is not None:
                cap.close()
            if self.blocked:
                # Windows rejette aussi les relâchements : l'hôte les refera au déblocage
                self.host.defer_releases({("k", vk) for vk in self.keys_down}
                                         | {("b", b) for b in self.buttons_down} | self._late_up)
            self.release_all()
            sct.close()


# ------------------------------------------------------------- commandes

def _ps_quote(s):
    return "'" + s.replace("'", "''") + "'"


def build_ps(cmd, cwd, cwd_file):
    lines = [
        "$ProgressPreference='SilentlyContinue'",
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8",
        "$OutputEncoding=[System.Text.Encoding]::UTF8",
    ]
    if cwd:
        lines.append(f"Set-Location -LiteralPath {_ps_quote(cwd)}")
    lines += [
        "try {",
        ". {",
        cmd,
        "} | Out-String -Stream -Width 250",
        "} finally { (Get-Location).ProviderPath | Set-Content -LiteralPath "
        + _ps_quote(cwd_file) + " -Encoding UTF8 }",
        "if ($LASTEXITCODE) { exit $LASTEXITCODE } elseif ($Error.Count) { exit 1 } else { exit 0 }",
    ]
    return "\n".join(lines)


def run_exec(ch, hello, log):
    cmd = str(hello.get("cmd", ""))
    cwd = hello.get("cwd") or os.path.expanduser("~")
    if not os.path.isdir(cwd):
        cwd = os.path.expanduser("~")
    fd, cwd_file = tempfile.mkstemp(prefix="dc_cwd_", suffix=".txt")
    os.close(fd)
    script = build_ps(cmd, cwd, cwd_file)
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    started = _now()
    proc = subprocess.Popen(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=cwd, creationflags=subprocess.CREATE_NO_WINDOW)

    def pump(stream, tag):
        try:
            while True:
                data = stream.read1(65536)
                if not data:
                    break
                ch.send({"t": "out", "s": tag}, data)
        except Exception:
            pass

    def killer():
        try:
            while proc.poll() is None:
                msg, _ = ch.recv()
                if msg.get("t") == "kill":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception:
            if proc.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

    threads = [threading.Thread(target=pump, args=(proc.stdout, "o"), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, "e"), daemon=True)]
    for t in threads:
        t.start()
    threading.Thread(target=killer, daemon=True).start()
    timeout = hello.get("exec_timeout")  # durée limite de la commande, en secondes (None = illimitée)
    try:
        code = proc.wait(timeout=float(timeout) if timeout else None)
    except subprocess.TimeoutExpired:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        code = proc.wait()
    for t in threads:
        t.join(5)
    new_cwd = cwd
    try:
        with open(cwd_file, encoding="utf-8-sig") as f:
            new_cwd = f.read().strip() or cwd
    except OSError:
        pass
    finally:
        try:
            os.remove(cwd_file)
        except OSError:
            pass
    _append(config.EXEC_LOG_PATH, f"{started}\tde={hello.get('name')}\tcode={code}\tcwd={cwd}\tcmd={cmd!r}")
    log(f"Commande exécutée pour {hello.get('name')} (code {code}) : {cmd[:80]}")
    ch.send({"t": "exit", "code": code, "cwd": new_cwd})


# ------------------------------------------------------------------- hôte

class Host:
    def __init__(self, emit=None):
        self.emit = emit or (lambda *a, **k: None)
        self.server = net.Server(
            {"link": self.handle_link, "screen": self.handle_screen, "rpc": self.handle_rpc,
             "exec": self.handle_exec, "push": self.handle_push, "pull": self.handle_pull},
            log=self.log, on_hello=self._on_hello, authorize=self._authorize, on_pair=self._on_pair)
        self.discovery = Discovery(on_seen=self._on_seen)
        self.link = None
        self.link_initiator = None
        self._link_lock = threading.Lock()
        self._clip_lock = threading.Lock()
        self._clip_last_hash = None
        self._clip_ignore_seq = None
        self.controllers = {}  # id(session) -> nom du pair qui regarde l'écran
        self._sessions = {}
        self._pair_seen = {}  # ip -> (dernière demande, bloqué jusqu'à)
        self._hints = {}      # ip annoncée par le pair (non vérifiée) -> date
        self._link_announced = False
        self._pending_up = set()  # relâchements à refaire quand l'injection sera de nouveau possible
        self._release_lock = threading.Lock()
        self._stop = threading.Event()

    # --- relâchements rejetés par Windows (fenêtre administrateur au premier plan)
    @staticmethod
    def replay_releases(items):
        for kind, value in list(items):
            try:
                if kind == "k":
                    winapi.key_event(value, up=True)
                else:
                    winapi.mouse_button(value, False)
            except Exception:
                pass

    def defer_releases(self, items):
        """Relâchements à refaire dès que Windows acceptera de nouveau l'injection
        (sinon une touche resterait enfoncée après la fin de la session)."""
        if not items:
            return
        with self._release_lock:
            start = not self._pending_up
            self._pending_up |= set(items)
        if start:
            threading.Thread(target=self._release_loop, daemon=True).start()

    def _release_loop(self):
        while not self._stop.is_set():
            if not winapi.input_block_reason():
                with self._release_lock:
                    items, self._pending_up = self._pending_up, set()
                self.replay_releases(items)
                return
            self._stop.wait(0.5)

    def cut_control(self):
        """Ferme immédiatement toutes les visionneuses connectées à ce PC."""
        for sess in list(self._sessions.values()):
            sess.running = False
            sess.ch.close()

    # --- cycle de vie
    def start(self):
        shutil.rmtree(CLIP_TMP, ignore_errors=True)
        try:
            n = winapi.release_stuck_inputs()
            if n:
                self.log(f"{n} touche(s) ou bouton(s) resté(s) enfoncé(s) relâché(s) au démarrage")
        except Exception:
            pass
        self.server.start()
        self.discovery.start()
        threading.Thread(target=self._link_loop, daemon=True).start()
        threading.Thread(target=self._clip_loop, daemon=True).start()

    def stop(self):
        self._stop.set()
        self.server.stop()
        self.discovery.stop()
        if self.link:
            self.link.close()

    def log(self, msg):
        _append(config.LOG_PATH, f"{_now()}  {msg}")
        self.emit("log", msg=msg)

    # --- autorisations et suivi du pair
    def _authorize(self, role, hello):
        cfg = config.load()
        if role in ("screen",) and not cfg.get("allow_control", True):
            return "le contrôle de l'écran est désactivé sur ce PC"
        if role == "rpc" and hello.get("op") in ("shot", "input", "unblock") and not cfg.get("allow_control", True):
            return "le contrôle de l'écran est désactivé sur ce PC"
        if role == "exec" and not cfg.get("allow_exec", True):
            return "les commandes à distance sont désactivées sur ce PC"
        if role in ("push", "pull") and not cfg.get("allow_files", True):
            return "les transferts de fichiers sont désactivés sur ce PC"
        if role == "push" and hello.get("mode") == "clip" and not cfg.get("clipboard_sync", True):
            return "le copier-coller partagé est désactivé sur ce PC"
        if role == "rpc" and hello.get("op") in ("clip_get", "clip_set") and not cfg.get("clipboard_sync", True):
            return "le copier-coller partagé est désactivé sur ce PC"
        return None

    def _remember_peer(self, name, ips):
        cfg = config.load()
        peer = cfg.get("peer") or {}
        addrs = list(dict.fromkeys([i for i in ips if i] + list(peer.get("addrs") or [])))[:6]
        if peer.get("name") != name or peer.get("addrs") != addrs:
            cfg["peer"] = {"name": name, "addrs": addrs}
            config.save(cfg)

    def _on_hello(self, hello, ip):
        self._remember_peer(hello.get("name"), [ip] + list(hello.get("addrs") or []))

    def _on_seen(self, name, info):
        """Annonce UDP non authentifiée : simple indice d'adresse, gardé en
        mémoire. Il n'est enregistré qu'après une poignée de main réussie."""
        cfg = config.load()
        if info.get("pid") and info["pid"] == config.pair_id(cfg):
            now = time.time()
            self._hints[info["ip"]] = now
            # purge (> 30 s) et plafond de 8 entrées : l'IP source UDP s'usurpe
            fresh = sorted(((t, ip) for ip, t in self._hints.items() if now - t < 30), reverse=True)[:8]
            self._hints = {ip: t for t, ip in fresh}
        self.emit("discovered")

    def _candidate_addrs(self, cfg):
        now = time.time()
        hints = [ip for ip, t in sorted(self._hints.items(), key=lambda kv: -kv[1]) if now - t < 30]
        return list(dict.fromkeys(config.peer_addrs(cfg) + hints))

    # --- association
    def _on_pair(self, sock, ip):
        """Demande d'association entrante. Acceptée seulement si ce PC n'est
        associé à personne (écran « Associer » affiché), et limitée en débit :
        une demande par IP toutes les 20 s, 5 min de blocage après un refus."""
        cfg = config.load()
        now = time.time()
        if cfg.get("pair_code"):
            raise net.AuthError("déjà associé (dissocier d'abord pour associer un autre PC)")
        last = self._pair_seen.get(ip, (0, 0))
        if now - last[0] < 20 or now < last[1]:
            raise net.AuthError("trop de demandes d'association")
        self._pair_seen[ip] = (now, last[1])

        def ask(peer, sas):
            done = threading.Event()
            box = {"ok": False}

            def reply(ok):
                box["ok"] = ok
                done.set()
            self.emit("pair_request", name=peer, sas=sas, ip=ip, reply=reply)
            done.wait(80)
            return box["ok"]

        res = net.pair_respond(sock, cfg["name"], ask)
        if res:
            self._save_pairing(res[0], res[1], ip)
        else:
            self._pair_seen[ip] = (time.time(), time.time() + 300)
            self.log(f"Association refusée pour {ip}")

    def pair_with(self, ip, port=None, auto_confirm=False):
        """Lance l'association. L'utilisateur doit confirmer ICI aussi que le
        code affiché sur l'autre PC est le même (sauf auto_confirm, tests)."""
        cfg = config.load()
        done = threading.Event()
        box = {"ok": auto_confirm}

        def reply(ok):
            box["ok"] = ok
            done.set()

        def confirm():
            if auto_confirm:
                return True
            done.wait(85)
            return box["ok"]
        secret, peer = net.pair_request(
            ip, port or cfg.get("port", config.DEFAULT_PORT), cfg["name"],
            on_code=lambda sas, name: self.emit("pair_waiting", sas=sas, name=name, ip=ip, reply=reply),
            confirm=confirm)
        self._save_pairing(secret, peer, ip)
        return peer

    def _save_pairing(self, secret, peer_name, peer_ip):
        cfg = config.load()
        cfg["pair_code"] = config.code_from_secret(secret)
        cfg["peer"] = {"name": peer_name, "addrs": [peer_ip]}
        r = config.route_ip()
        if r and not cfg.get("home_subnets"):
            cfg["home_subnets"] = [config.subnet_of(r)]
        config.save(cfg)
        if self.link:
            self.link.close()
        self.log(f"Associé avec {peer_name} ({peer_ip})")
        self.emit("paired", name=peer_name)

    def unpair(self):
        cfg = config.load()
        cfg["pair_code"] = None
        cfg["peer"] = {"name": None, "addrs": []}
        cfg["home_subnets"] = []
        config.save(cfg)
        if self.link:
            self.link.close()
        self.emit("paired", name=None)

    # --- lien permanent (présence + presse-papiers)
    def _adopt(self, ch, initiator):
        me = config.load()["name"]
        with self._link_lock:
            cur = self.link
            if cur and not cur.closed:
                winner = min(me.lower(), (ch.peer_name or "").lower())
                if (self.link_initiator or "").lower() == winner:
                    return False
                cur.close()
            self.link = ch
            self.link_initiator = initiator
            announce = not self._link_announced
            self._link_announced = True
        ch.sock.settimeout(35)
        if announce:  # une seule annonce, même si les deux PC se connectent en même temps
            self.emit("link", up=True, name=ch.peer_name)
            self.log(f"Connecté à {ch.peer_name}")
        return True

    def _announce_down_later(self, name, delay=2.5):
        """La perte du lien n'est annoncée que si aucun nouveau lien n'est
        adopté entre-temps (évite « Connecté / Déconnecté / Connecté »)."""
        def check():
            with self._link_lock:
                down = (self.link is None or self.link.closed) and self._link_announced
                if down:
                    self._link_announced = False
            if down:
                self.emit("link", up=False, name=name)
                self.log(f"Déconnecté de {name}")
        t = threading.Timer(delay, check)
        t.daemon = True
        t.start()

    def _link_reader(self, ch):
        try:
            while True:
                msg, data = ch.recv()
                if msg.get("t") == "clip":
                    self._apply_remote_clip(msg.get("kind"), data)
        except Exception:
            pass
        finally:
            ch.close()
            with self._link_lock:
                if self.link is ch:
                    self.link = None
                    gone = True
                else:
                    gone = False
            if gone:
                self._announce_down_later(ch.peer_name)

    def handle_link(self, ch, hello):
        if self._adopt(ch, hello.get("name")):
            self._link_reader(ch)

    def _link_loop(self):
        last_ping = 0
        while not self._stop.is_set():
            cfg = config.load()
            link = self.link
            if cfg.get("pair_code") and (link is None or link.closed):
                try:
                    ch, _ = net.connect("link", cfg, addrs=self._candidate_addrs(cfg), timeout=3)
                    # adresse prouvée par la poignée de main : on peut la retenir
                    self._remember_peer(ch.peer_name, [ch.peer_addr])
                    if self._adopt(ch, cfg["name"]):
                        threading.Thread(target=self._link_reader, args=(ch,), daemon=True).start()
                    else:
                        ch.close()
                except Exception:
                    pass
            elif link and time.time() - last_ping > 10:
                last_ping = time.time()
                try:
                    link.send({"t": "ping"})
                except Exception:
                    link.close()
            self._stop.wait(3)

    @property
    def peer_online(self):
        return bool(self.link and not self.link.closed)

    # --- presse-papiers
    def _clip_loop(self):
        last_seq = winapi.clipboard_seq()
        while not self._stop.is_set():
            time.sleep(0.3)
            seq = winapi.clipboard_seq()
            if seq == last_seq:
                continue
            last_seq = seq
            link = self.link
            if not link or link.closed or not config.load().get("clipboard_sync", True):
                continue
            with self._clip_lock:
                if seq == self._clip_ignore_seq:
                    continue
                try:
                    clip = winapi.clipboard_read()
                except Exception:
                    clip = None
                if not clip:
                    continue
                kind, payload = clip
                try:
                    if kind == "text":
                        data = payload.encode("utf-8")
                        if len(data) > 20 << 20:
                            continue
                        h = hashlib.sha256(b"t" + data).hexdigest()
                        if h != self._clip_last_hash:
                            self._clip_last_hash = h
                            link.send({"t": "clip", "kind": "text"}, data)
                    elif kind == "dib":
                        png = winapi.dib_to_png(payload)
                        if len(png) > 40 << 20:
                            continue
                        h = hashlib.sha256(b"i" + png).hexdigest()
                        if h != self._clip_last_hash:
                            self._clip_last_hash = h
                            link.send({"t": "clip", "kind": "image"}, png)
                    elif kind == "files":
                        h = hashlib.sha256(("f" + "|".join(payload)).encode()).hexdigest()
                        if h != self._clip_last_hash:
                            self._clip_last_hash = h
                            threading.Thread(target=self._send_clip_files, args=(payload,), daemon=True).start()
                except Exception as e:
                    self.log(f"Presse-papiers : {e}")

    def _send_clip_files(self, paths):
        from . import client
        cfg = config.load()
        try:
            size = transfer.total_size(paths)
            if size > cfg.get("clip_files_max_mb", 500) * (1 << 20):
                self.log(f"Fichiers copiés trop gros pour le presse-papiers ({size >> 20} Mo) : "
                         "glisse-les dans DragonControl à la place.")
                return
            client.push(paths, mode="clip", cfg=cfg)
            self.log(f"{len(paths)} élément(s) copiés vers le presse-papiers de {cfg['peer']['name']}")
        except Exception as e:
            self.log(f"Copie de fichiers vers l'autre PC impossible : {e}")

    def _apply_remote_clip(self, kind, data):
        with self._clip_lock:
            try:
                if kind == "text":
                    self._clip_last_hash = hashlib.sha256(b"t" + data).hexdigest()
                    winapi.clipboard_write("text", data.decode("utf-8", "replace"))
                elif kind == "image":
                    self._clip_last_hash = hashlib.sha256(b"i" + data).hexdigest()
                    winapi.clipboard_write("image", data)
                elif kind == "files":
                    winapi.clipboard_write("files", data)
                self._clip_ignore_seq = winapi.clipboard_seq()
            except Exception as e:
                self.log(f"Presse-papiers : {e}")

    # --- rôles serveur
    def handle_screen(self, ch, hello):
        # Une seule visionneuse à la fois : la nouvelle remplace les anciennes.
        # Après une coupure non détectée, l'ancienne session garderait sinon des
        # touches enfoncées et le bandeau « contrôle ce PC » pour toujours.
        for old in list(self._sessions.values()):
            old.running = False
            old.ch.close()
        sess = ScreenSession(ch, self, hello.get("name"), hb=bool(hello.get("hb")))
        self.controllers[id(sess)] = hello.get("name")
        self._sessions[id(sess)] = sess
        self.emit("controlled", active=True, name=hello.get("name"))
        self.log(f"{hello.get('name')} regarde et contrôle cet écran")
        try:
            sess.run()
        finally:
            self.controllers.pop(id(sess), None)
            self._sessions.pop(id(sess), None)
            self.emit("controlled", active=bool(self.controllers), name=hello.get("name"))
            self.log(f"{hello.get('name')} a fermé la visionneuse")

    def handle_rpc(self, ch, hello):
        op = hello.get("op")
        if op == "info":
            import mss
            with mss.MSS() as sct:
                mons = [{k: m[k] for k in ("left", "top", "width", "height")} for m in sct.monitors[1:]]
            cfg = config.load()
            ch.send({"t": "ok", "name": cfg["name"], "monitors": mons,
                     "allow": {k: cfg.get(k) for k in ("allow_exec", "allow_control", "allow_files")}})
        elif op == "shot":
            import mss
            from PIL import Image
            with mss.MSS() as sct:
                mons = sct.monitors
                idx = int(hello.get("mon", 1))
                mon = mons[idx] if 0 <= idx < len(mons) else mons[1]
                s = sct.grab(mon)
            img = Image.frombytes("RGB", s.size, s.bgra, "raw", "BGRX")
            scale = float(hello.get("scale", 1.0))
            if 0 < scale < 1:
                img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
            buf = io.BytesIO()
            fmt = "JPEG" if hello.get("fmt") == "jpg" else "PNG"
            img.save(buf, fmt, quality=85) if fmt == "JPEG" else img.save(buf, fmt)
            ch.send({"t": "ok", "w": img.width, "h": img.height, "fmt": fmt.lower()}, buf.getvalue())
        elif op == "input":
            reason = winapi.input_block_reason()
            if reason:
                ch.send({"t": "error", "msg": BLOCK_MSG[reason]})
                return
            import mss
            with mss.MSS() as sct:
                mons = sct.monitors
            idx = int(hello.get("mon", 1))
            mon = mons[idx] if 0 <= idx < len(mons) else mons[1]
            for ev in hello.get("events", []):
                t = ev.get("t")
                if "x" in ev and "y" in ev:
                    winapi.mouse_move(mon["left"] + int(ev["x"]), mon["top"] + int(ev["y"]))
                if t == "click":
                    for _ in range(2 if ev.get("double") else 1):
                        winapi.mouse_button(ev.get("button", "left"), True)
                        time.sleep(0.03)
                        winapi.mouse_button(ev.get("button", "left"), False)
                        time.sleep(0.05)
                elif t == "down":
                    winapi.mouse_button(ev.get("button", "left"), True)
                elif t == "up":
                    winapi.mouse_button(ev.get("button", "left"), False)
                elif t == "scroll":
                    winapi.mouse_wheel(int(ev.get("d", 0)) * 120)
                elif t == "type":
                    winapi.type_text(str(ev.get("s", "")))
                elif t == "key":
                    winapi.key_combo(str(ev.get("s", "")))
                elif t == "sleep":
                    time.sleep(min(float(ev.get("s", 0)), 10))
                time.sleep(0.02)
            self.log(f"{hello.get('name')} a envoyé {len(hello.get('events', []))} action(s) souris/clavier")
            ch.send({"t": "ok"})
        elif op == "unblock":
            was_blocked = winapi.input_block_reason() == "admin"
            ok = was_blocked and winapi.dismiss_blocking_window()  # "done" = une fenêtre a vraiment été réduite
            reason = winapi.input_block_reason()
            self.log(f"{hello.get('name')} a demandé de réduire la fenêtre administrateur : "
                     + ("fait" if ok else "impossible"))
            ch.send({"t": "ok", "done": ok, "blocked": bool(reason), "why": reason})
        elif op == "clip_get":
            clip = winapi.clipboard_read()
            if clip and clip[0] == "text":
                ch.send({"t": "ok", "kind": "text"}, clip[1].encode("utf-8"))
            elif clip and clip[0] == "dib":
                ch.send({"t": "ok", "kind": "image"}, winapi.dib_to_png(clip[1]))
            elif clip and clip[0] == "files":
                ch.send({"t": "ok", "kind": "files", "files": clip[1]})
            else:
                ch.send({"t": "ok", "kind": None})
        elif op == "clip_set":
            self._apply_remote_clip("text", str(hello.get("text", "")).encode("utf-8"))
            ch.send({"t": "ok"})
        else:
            ch.send({"t": "error", "msg": f"opération inconnue : {op}"})

    def handle_exec(self, ch, hello):
        run_exec(ch, hello, self.log)

    def handle_push(self, ch, hello):
        cfg = config.load()
        mode = hello.get("mode", "inbox")
        if mode == "clip":
            dest = os.path.join(CLIP_TMP, datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        elif mode == "dest":
            dest = str(hello.get("dest") or "")
            if not os.path.isabs(dest):
                ch.send({"t": "error", "msg": "le dossier de destination doit être un chemin absolu"})
                return
        else:
            dest = cfg["received_dir"]
        tops = transfer.recv_tree(ch, dest)
        ch.send({"t": "ok", "paths": tops})
        if mode == "clip":
            self._apply_remote_clip("files", tops)
            self.emit("toast", msg=f"{len(tops)} élément(s) de {hello.get('name')} prêts à coller (Ctrl+V)")
        elif mode == "inbox":
            self.emit("received", paths=tops, name=hello.get("name"), folder=dest)
        self.log(f"Reçu de {hello.get('name')} : {', '.join(os.path.basename(p) for p in tops)} → {dest}")

    def handle_pull(self, ch, hello):
        path = str(hello.get("path") or "")
        if not os.path.exists(path):
            ch.send({"t": "error", "msg": f"introuvable : {path}"})
            return
        transfer.send_tree(ch, [path])
        self.log(f"{hello.get('name')} a récupéré {path}")
