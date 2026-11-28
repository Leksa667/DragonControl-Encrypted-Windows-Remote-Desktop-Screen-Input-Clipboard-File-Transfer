# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Interface DragonControl : fenêtre principale, visionneuse, terminal, icône de zone de notification."""
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __author__, __version__, client, config, winapi
from .services import Host

BG = "#14161b"
CARD = "#1d2027"
CARD2 = "#252933"
FG = "#e8eaf0"
MUTED = "#9097a6"
ACCENT = "#ff6a2b"
ACCENT2 = "#ffb02b"
GOOD = "#3ddc84"
BAD = "#ff4d5e"
FONT = "Segoe UI"
SINGLE_PORT = 47809
APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_PATH = os.path.join(APP_ROOT, "assets", "dragon.ico")
ICON_PNG = os.path.join(APP_ROOT, "assets", "dragon.png")


def make_icon_image(size=64, color=ACCENT):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, size - 3, size - 3), fill=color)
    try:
        font = ImageFont.truetype("seguiemj.ttf", int(size * 0.58))
        d.text((size / 2, size / 2 + size * 0.03), "\U0001F409", font=font, anchor="mm", embedded_color=True)
    except Exception:
        font = ImageFont.truetype("segoeuib.ttf", int(size * 0.6))
        d.text((size / 2, size / 2), "D", font=font, anchor="mm", fill="white")
    return img


def ensure_icons():
    os.makedirs(os.path.dirname(ICON_PATH), exist_ok=True)
    if not os.path.exists(ICON_PATH):
        img = make_icon_image(256)
        img.save(ICON_PATH, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        img.save(ICON_PNG)


def setup_style(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=FG, font=(FONT, 10), borderwidth=0)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD)
    style.configure("TLabel", background=BG, foreground=FG)
    style.configure("Card.TLabel", background=CARD, foreground=FG)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
    style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
    style.configure("Title.TLabel", background=BG, foreground=FG, font=(FONT, 18, "bold"))
    style.configure("Peer.TLabel", background=CARD, foreground=FG, font=(FONT, 13, "bold"))
    style.configure("TButton", background=CARD2, foreground=FG, padding=(12, 8), font=(FONT, 10))
    style.map("TButton", background=[("active", "#323745"), ("disabled", CARD)],
              foreground=[("disabled", "#5a606e")])
    style.configure("Accent.TButton", background=ACCENT, foreground="white", font=(FONT, 11, "bold"), padding=(16, 12))
    style.map("Accent.TButton", background=[("active", "#ff8550"), ("disabled", "#5a3a2c")])
    style.configure("Tool.TButton", padding=(8, 4), font=(FONT, 9))
    style.configure("TCheckbutton", background=BG, foreground=FG)
    style.map("TCheckbutton", background=[("active", BG)], indicatorcolor=[("selected", ACCENT), ("!selected", CARD2)])
    style.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=FG, arrowcolor=FG)
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=CARD2)
    root.option_add("*TCombobox*Listbox.background", CARD2)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.configure(bg=BG)


class Toast:
    """Petite notification en bas à droite de l'écran."""
    _stack = []

    def __init__(self, root, text, action=None, action_label=None, seconds=5):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg=ACCENT)
        inner = tk.Frame(self.win, bg=CARD, padx=14, pady=10)
        inner.pack(padx=(4, 0), pady=0, fill="both")
        tk.Label(inner, text="DragonControl", bg=CARD, fg=ACCENT, font=(FONT, 9, "bold")).pack(anchor="w")
        tk.Label(inner, text=text, bg=CARD, fg=FG, font=(FONT, 10), wraplength=330, justify="left").pack(anchor="w")
        if action:
            b = tk.Button(inner, text=action_label or "Ouvrir", bg=CARD2, fg=FG, relief="flat",
                          activebackground="#323745", activeforeground=FG, padx=10,
                          command=lambda: (action(), self.close()))
            b.pack(anchor="e", pady=(6, 0))
        self.win.bind("<Button-1>", lambda e: self.close())
        self.win.update_idletasks()
        Toast._stack.append(self)
        self._place()
        self.win.after(seconds * 1000, self.close)

    def _place(self):
        sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
        y = sh - 60
        for t in Toast._stack:
            w, h = t.win.winfo_reqwidth(), t.win.winfo_reqheight()
            y -= h + 10
            t.win.geometry(f"+{sw - w - 20}+{y}")

    def close(self):
        if self in Toast._stack:
            Toast._stack.remove(self)
            try:
                self.win.destroy()
            except tk.TclError:
                pass
            for t in Toast._stack:
                t._place()


# ======================================================================
class Viewer:
    """Visionneuse : affiche l'écran du PC pair et lui envoie souris/clavier.
    Se reconnecte toute seule après une coupure (Wi-Fi, veille, redémarrage
    de l'autre PC) en gardant la dernière image, l'écran et la qualité choisis."""

    RETRY_MS = 2000

    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.win = tk.Toplevel(self.root)
        peer = config.load()["peer"].get("name") or "PC distant"
        self.peer = peer
        self.win.title(f"DragonControl — {peer}")
        self.win.configure(bg="black")
        self.win.geometry("1280x780")
        try:
            self.win.iconbitmap(ICON_PATH)
        except tk.TclError:
            pass
        self.fullscreen = False

        bar = tk.Frame(self.win, bg=CARD, height=36)
        bar.pack(fill="x")
        tk.Label(bar, text=f"\U0001F409 {peer}", bg=CARD, fg=FG, font=(FONT, 10, "bold")).pack(side="left", padx=10)
        self.status = tk.Label(bar, text="Connexion…", bg=CARD, fg=MUTED, font=(FONT, 9))
        self.status.pack(side="left", padx=8)
        self.quality = tk.StringVar(value="Auto")
        q = ttk.Combobox(bar, textvariable=self.quality, values=["Auto", "Haute", "Rapide"], width=8, state="readonly")
        q.pack(side="right", padx=6, pady=4)
        q.bind("<<ComboboxSelected>>", lambda e: self._send_cfg())
        self.mon_var = tk.StringVar(value="Écran 1")
        self.mon_box = ttk.Combobox(bar, textvariable=self.mon_var, values=["Écran 1"], width=9, state="readonly")
        self.mon_box.pack(side="right", padx=6)
        self.mon_box.bind("<<ComboboxSelected>>", lambda e: self._send_cfg())
        for text, cmd in [("Plein écran", self.toggle_fullscreen),
                          ("Taper mon presse-papiers", self.type_clipboard),
                          ("Envoyer des fichiers", self.send_files),
                          ("Ctrl+Échap", lambda: self._combo("ctrl+esc")),
                          ("Gest. des tâches", lambda: self._combo("ctrl+shift+esc"))]:
            ttk.Button(bar, text=text, style="Tool.TButton", command=cmd).pack(side="right", padx=3, pady=3)

        # bandeaux : connexion perdue / entrées bloquées par Windows sur l'autre PC
        self.conn_banner = tk.Label(self.win, text="", bg="#8a5a00", fg="white", font=(FONT, 10, "bold"), pady=5)
        self.block_banner = tk.Frame(self.win, bg=BAD)
        self.block_lbl = tk.Label(self.block_banner, text="", bg=BAD, fg="white", font=(FONT, 10, "bold"),
                                  pady=5, wraplength=900, justify="left")
        self.block_lbl.pack(side="left", padx=12)
        self.unblock_btn = tk.Button(self.block_banner, text="Réduire la fenêtre administrateur", bg="#b8283a",
                                     fg="white", relief="flat", padx=10, activebackground="#8e1f2d",
                                     command=self._unblock)

        self.canvas = tk.Canvas(self.win, bg="black", highlightthickness=0, cursor="arrow")
        self.canvas.pack(fill="both", expand=True)
        self.tiles = {}   # boîte -> (élément du canevas, PhotoImage)
        self.off = (0, 0)
        self.disp = (1, 1)
        self.dirty = False
        self.frames = 0
        self.t_fps = time.time()
        self._cfg_job = None
        self.keys_down = set()
        self.grabber = None
        self.alive = True
        self.connected = False
        self.attempt = 0
        self._gen = 0
        self._hwnd = None

        c = self.canvas
        c.bind("<Motion>", self._motion)
        for n, b in ((1, "left"), (2, "middle"), (3, "right")):
            c.bind(f"<ButtonPress-{n}>", lambda e, b=b: self._button(e, b, 1))
            c.bind(f"<ButtonRelease-{n}>", lambda e, b=b: self._button(e, b, 0))
        c.bind("<MouseWheel>", self._wheel)
        c.bind("<Configure>", self._configure)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self._pending_move = None

        self.drop = None
        self.win.after(200, self._install_drop)

        self.sc = None
        self._connect()
        self._tick()

    # --- connexion / reconnexion
    def _connect(self):
        if not self.alive:
            return
        self._gen += 1
        gen = self._gen
        sc = client.ScreenClient(
            on_frame=lambda: self._on_frame(gen),
            on_close=lambda err: self.app.post(lambda: self._on_close(gen, err)),
            on_info=lambda info: self.app.post(lambda: self._on_info(gen, info)),
            on_state=lambda st: self.app.post(lambda: self._on_state(gen, st)))
        self.sc = sc
        self.win.update_idletasks()
        w, h = max(320, self.canvas.winfo_width()), max(200, self.canvas.winfo_height())
        mon = self._mon()
        q = self._q()

        def worker():
            try:
                sc.start(w, h, mon=mon, quality=q)
                self.app.post(lambda: self._on_open(gen))
            except Exception as e:
                msg = str(e)
                self.app.post(lambda: self._on_close(gen, msg))
        threading.Thread(target=worker, daemon=True).start()

    def _on_open(self, gen):
        if gen != self._gen or not self.alive:
            return
        self.connected = True
        self.attempt = 0
        self.keys_down.clear()
        self.conn_banner.pack_forget()
        self.status.configure(text="Connecté", fg=GOOD)

    def _on_close(self, gen, err):
        if gen != self._gen or not self.alive:
            return
        self.connected = False
        self._stop_grab()
        self.keys_down.clear()  # l'hôte relâche lui-même les touches de la session close
        self.block_banner.pack_forget()
        self.attempt += 1
        why = f" ({err})" if err else ""
        self.status.configure(text="Déconnecté", fg=BAD)
        self.conn_banner.configure(
            text=f"Connexion perdue avec {self.peer} — reconnexion automatique… (essai {self.attempt}){why}")
        if not self.conn_banner.winfo_ismapped():
            self.conn_banner.pack(fill="x", before=self.canvas)
        self.win.after(self.RETRY_MS if self.attempt > 1 else 500, self._connect)

    def _on_frame(self, gen):
        if gen == self._gen:
            self.dirty = True

    def _on_info(self, gen, info):
        if gen != self._gen or not self.alive:
            return
        mons = info.get("monitors") or []
        names = [f"Écran {i + 1}" for i in range(len(mons))] or ["Écran 1"]
        self.mon_box.configure(values=names)

    def _on_state(self, gen, st):
        if gen != self._gen or not self.alive:
            return
        if st.get("blocked"):
            if st.get("why") == "secure":
                text = (f"{self.peer} affiche un écran sécurisé (verrouillage, Ctrl+Alt+Suppr ou fenêtre UAC) : "
                        "Windows bloque la souris et le clavier à distance.")
                self.unblock_btn.pack_forget()
            else:
                text = (f"Une fenêtre administrateur est au premier plan sur {self.peer} : "
                        "Windows bloque la souris et le clavier envoyés à distance.")
                self.unblock_btn.configure(state="normal", text="Réduire la fenêtre administrateur")
                if not self.unblock_btn.winfo_ismapped():
                    self.unblock_btn.pack(side="right", padx=8, pady=4)
            self.block_lbl.configure(text=text)
            if not self.block_banner.winfo_ismapped():
                self.block_banner.pack(fill="x", before=self.canvas)
        else:
            self.block_banner.pack_forget()

    def _unblock(self):
        """Demande à l'hôte de réduire la fenêtre administrateur qui bloque
        (jamais automatique : quelqu'un travaille peut-être dessus là-bas)."""
        if self.connected:
            self.unblock_btn.configure(state="disabled", text="Réduction…")
            self.sc.send({"t": "unblock"})
            self.win.after(3000, lambda: self.unblock_btn.configure(
                state="normal", text="Réduire la fenêtre administrateur"))

    def _q(self):
        return {"Auto": "auto", "Haute": "high", "Rapide": "fast"}.get(self.quality.get(), "auto")

    def _mon(self):
        try:
            return int(self.mon_var.get().split()[-1])
        except ValueError:
            return 1

    def _send_cfg(self):
        if self.sc:
            self.sc.send({"t": "cfg", "maxw": max(64, self.canvas.winfo_width()),
                          "maxh": max(64, self.canvas.winfo_height()), "mon": self._mon(), "q": self._q()})

    def _configure(self, e):
        if self._cfg_job:
            self.win.after_cancel(self._cfg_job)
        self._cfg_job = self.win.after(250, self._send_cfg)

    # --- rendu
    TILE = 256  # l'image est affichée en tuiles : seules celles qui changent sont recopiées

    def _draw(self, size, parts):
        """Recopie les tuiles modifiées (sur le thread Tk). Recopier tout l'écran
        1080p coûte ~17 ms par image ; une petite zone, moins de 1 ms."""
        from PIL import ImageTk
        W, H = size
        if size != self.disp or not self.tiles:
            self.canvas.delete("fb")
            self.tiles = {}
            for ty in range(0, H, self.TILE):
                for tx in range(0, W, self.TILE):
                    box = (tx, ty, min(W, tx + self.TILE), min(H, ty + self.TILE))
                    photo = ImageTk.PhotoImage("RGB", (box[2] - tx, box[3] - ty))
                    item = self.canvas.create_image(0, 0, anchor="nw", image=photo, tags="fb")
                    self.tiles[box] = (item, photo)
            self.disp = size
            self.off = None
        for box, img in parts:
            tile = self.tiles.get(box)
            if tile:
                tile[1].paste(img)
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        off = ((cw - W) // 2, (ch - H) // 2)
        if off != self.off:
            self.off = off
            for box, (item, _) in self.tiles.items():
                self.canvas.coords(item, off[0] + box[0], off[1] + box[1])

    def _tick(self):
        if not self.alive:
            return
        sc = self.sc
        if self.dirty and sc is not None:
            self.dirty = False
            size, parts = sc.take_damage(self.TILE)
            if size:
                self._draw(size, parts)
                self.frames += 1
        now = time.time()
        if now - self.t_fps >= 1 and self.connected:
            self.status.configure(text=f"Connecté · {self.frames} img/s", fg=GOOD)
            self.frames, self.t_fps = 0, now
        if self._pending_move and self.connected:
            x, y = self._pending_move
            self._pending_move = None
            self.sc.send({"t": "mm", "x": x, "y": y})
        self._update_grab()
        self.win.after(12, self._tick)

    # --- entrées (toutes non bloquantes : sc.send ne fait que mettre en file)
    def _norm(self, e):
        w, h = self.disp
        return (e.x - self.off[0]) / max(1, w), (e.y - self.off[1]) / max(1, h)

    def _motion(self, e):
        self._pending_move = self._norm(e)

    def _button(self, e, b, down):
        if not self.connected:
            return
        x, y = self._norm(e)
        self._pending_move = None
        self.sc.send({"t": "mb", "b": b, "d": down, "x": x, "y": y})

    def _wheel(self, e):
        if self.connected:
            self.sc.send({"t": "mw", "d": e.delta})

    def _update_grab(self):
        """Hook clavier installé seulement quand la visionneuse a le focus et
        qu'une session est ouverte ; retiré dès que l'un des deux manque."""
        if self._hwnd is None:
            self._hwnd = winapi.root_hwnd(self.win)
        focused = self.alive and self.connected and winapi.foreground_hwnd() == self._hwnd
        if focused and not self.grabber:
            hwnd = self._hwnd
            self.grabber = winapi.KeyboardGrabber(lambda: winapi.foreground_hwnd() == hwnd, self._key)
            self.grabber.start()
        elif not focused and self.grabber:
            self._stop_grab()

    def _stop_grab(self):
        if self.grabber:
            self.grabber.stop()
            self.grabber = None
            self._release_keys()

    def _key(self, vk, scan, ext, up):
        # appelé depuis le thread du hook : uniquement une mise en file
        (self.keys_down.discard if up else self.keys_down.add)(vk)
        sc = self.sc
        if sc:
            sc.send({"t": "k", "vk": vk, "sc": scan, "e": int(ext), "u": int(up)})

    def _release_keys(self):
        sc = self.sc
        for vk in list(self.keys_down):
            if sc:
                sc.send({"t": "k", "vk": vk, "sc": 0, "e": int(vk in winapi.EXTENDED_VK), "u": 1})
        self.keys_down.clear()

    def _combo(self, combo):
        if self.connected:
            self.sc.send({"t": "combo", "s": combo})

    def type_clipboard(self):
        clip = winapi.clipboard_read()
        if clip and clip[0] == "text" and self.connected:
            self.sc.send({"t": "type", "s": clip[1][:20000]})

    # --- fenêtre
    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.win.attributes("-fullscreen", self.fullscreen)

    def _install_drop(self):
        try:
            self.drop = winapi.FileDropTarget(self.win, lambda files: self.app.post(lambda: self.app.send_paths(files)))
        except Exception as e:
            self.app.log(f"Glisser-déposer indisponible dans la visionneuse : {e}")

    def send_files(self):
        paths = filedialog.askopenfilenames(parent=self.win, title="Fichiers à envoyer")
        if paths:
            self.app.send_paths(list(paths))

    def close(self):
        self.alive = False
        self._stop_grab()
        if self.sc:
            self.sc.close()
        self.win.destroy()
        self.app.viewer = None


# ======================================================================
class Terminal:
    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root)
        peer = config.load()["peer"].get("name") or "PC distant"
        self.peer = peer
        self.win.title(f"Terminal — {peer}")
        self.win.geometry("980x600")
        self.win.configure(bg=BG)
        try:
            self.win.iconbitmap(ICON_PATH)
        except tk.TclError:
            pass
        self.cwd = None
        self.history = []
        self.hpos = 0
        self.cancel = None

        self.out = tk.Text(self.win, bg="#0c0d10", fg="#d6dae3", insertbackground=FG, relief="flat",
                           font=("Cascadia Mono", 10), wrap="char", padx=10, pady=8)
        self.out.tag_configure("err", foreground="#ff7b86")
        self.out.tag_configure("cmd", foreground=ACCENT2)
        self.out.tag_configure("info", foreground=MUTED)
        sb = ttk.Scrollbar(self.win, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        bottom = tk.Frame(self.win, bg=CARD)
        bottom.pack(side="bottom", fill="x")
        sb.pack(side="right", fill="y")
        self.out.pack(fill="both", expand=True)
        self.prompt = tk.Label(bottom, text="PS ~>", bg=CARD, fg=ACCENT2, font=("Cascadia Mono", 10))
        self.prompt.pack(side="left", padx=(10, 4), pady=8)
        self.entry = tk.Entry(bottom, bg=CARD2, fg=FG, insertbackground=FG, relief="flat", font=("Cascadia Mono", 10))
        self.entry.pack(side="left", fill="x", expand=True, pady=8, ipady=4)
        self.stop_btn = ttk.Button(bottom, text="Arrêter", style="Tool.TButton", command=self.stop, state="disabled")
        self.stop_btn.pack(side="right", padx=8)
        self.entry.bind("<Return>", self.run)
        self.entry.bind("<Up>", lambda e: self._hist(-1))
        self.entry.bind("<Down>", lambda e: self._hist(1))
        self.entry.bind("<Control-l>", lambda e: self.out.delete("1.0", "end"))
        self.entry.focus_set()
        self._write(f"PowerShell sur {peer} — tape une commande puis Entrée. Ctrl+L efface.\n", "info")
        self.win.protocol("WM_DELETE_WINDOW", self.close)

    def _write(self, text, tag=None):
        self.out.insert("end", text, tag)
        self.out.see("end")

    def _hist(self, d):
        if not self.history:
            return "break"
        self.hpos = max(0, min(len(self.history), self.hpos + d))
        self.entry.delete(0, "end")
        if self.hpos < len(self.history):
            self.entry.insert(0, self.history[self.hpos])
        return "break"

    def run(self, e=None):
        cmd = self.entry.get().strip()
        if not cmd or self.cancel:
            return
        if cmd in ("cls", "clear"):
            self.out.delete("1.0", "end")
            self.entry.delete(0, "end")
            return
        self.history.append(cmd)
        self.hpos = len(self.history)
        self.entry.delete(0, "end")
        self._write(f"{self.prompt.cget('text')} {cmd}\n", "cmd")
        self.cancel = threading.Event()
        self.stop_btn.configure(state="normal")

        def worker():
            try:
                code, cwd = client.run_command(
                    cmd, self.cwd, lambda t, err: self.app.post(lambda: self._write(t, "err" if err else None)),
                    cancel=self.cancel)
                self.app.post(lambda: self._done(code, cwd))
            except Exception as ex:
                self.app.post(lambda: self._done(None, None, str(ex)))
        threading.Thread(target=worker, daemon=True).start()

    def _done(self, code, cwd, err=None):
        if err:
            self._write(f"[erreur] {err}\n", "err")
        elif code:
            self._write(f"[code de sortie {code}]\n", "info")
        if cwd:
            self.cwd = cwd
            short = cwd if len(cwd) < 50 else "…" + cwd[-48:]
            self.prompt.configure(text=f"PS {short}>")
        self.cancel = None
        self.stop_btn.configure(state="disabled")

    def stop(self):
        if self.cancel:
            self.cancel.set()

    def close(self):
        self.stop()
        self.win.destroy()
        self.app.terminal = None


# ======================================================================
class App:
    def __init__(self, hidden=False):
        winapi.set_dpi_aware()
        ensure_icons()
        self.q = queue.Queue()
        self.root = tk.Tk()
        self.root.title("DragonControl")
        try:
            self.root.iconbitmap(ICON_PATH)
        except tk.TclError:
            pass
        setup_style(self.root)
        self.root.geometry("560x720")
        self.root.minsize(500, 600)
        self.viewer = None
        self.terminal = None
        self.tray = None
        self.link_up = False
        self.controlled = False
        self.host = Host(emit=lambda ev, **kw: self.q.put((ev, kw)))
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self.root.after(300, self._install_drop)
        self._start_single_instance()
        self._start_tray()
        self.host.start()
        self._poll()
        self._refresh()
        if hidden:
            self.root.withdraw()

    # --- utilitaires
    def post(self, fn):
        self.q.put(("call", {"fn": fn}))

    def log(self, msg):
        self.q.put(("log", {"msg": msg}))

    # --- construction
    def _build(self):
        r = self.root
        top = ttk.Frame(r, padding=(20, 18, 20, 6))
        top.pack(fill="x")
        ttk.Label(top, text="\U0001F409 DragonControl", style="Title.TLabel").pack(anchor="w")
        ttk.Label(top, text=f"v{__version__} — par {__author__}", style="Muted.TLabel").pack(anchor="w")
        self.me_lbl = ttk.Label(top, text="", style="Muted.TLabel")
        self.me_lbl.pack(anchor="w", pady=(2, 0))

        self.banner = tk.Frame(r, bg=BAD)
        self.banner_lbl = tk.Label(self.banner, text="", bg=BAD, fg="white", font=(FONT, 10, "bold"))
        self.banner_lbl.pack(side="left", padx=12, pady=6)
        tk.Button(self.banner, text="Couper", bg="#b8283a", fg="white", relief="flat", padx=10,
                  activebackground="#8e1f2d", command=self.cut_control).pack(side="right", padx=8, pady=4)

        card = ttk.Frame(r, style="Card.TFrame", padding=16)
        card.pack(fill="x", padx=20, pady=10)
        self.card = card
        row = ttk.Frame(card, style="Card.TFrame")
        row.pack(fill="x")
        self.dot = tk.Canvas(row, width=14, height=14, bg=CARD, highlightthickness=0)
        self.dot.pack(side="left", padx=(0, 8))
        self.dot_id = self.dot.create_oval(2, 2, 12, 12, fill=MUTED, outline="")
        self.peer_lbl = ttk.Label(row, text="", style="Peer.TLabel")
        self.peer_lbl.pack(side="left")
        self.peer_sub = ttk.Label(card, text="", style="CardMuted.TLabel")
        self.peer_sub.pack(anchor="w", pady=(4, 10))

        self.actions = ttk.Frame(card, style="Card.TFrame")
        self.actions.pack(fill="x")
        self.view_btn = ttk.Button(self.actions, text="Voir et contrôler l'écran", style="Accent.TButton",
                                   command=self.open_viewer)
        self.view_btn.pack(fill="x")
        grid = ttk.Frame(self.actions, style="Card.TFrame")
        grid.pack(fill="x", pady=(8, 0))
        self.term_btn = ttk.Button(grid, text="Terminal", command=self.open_terminal)
        self.files_btn = ttk.Button(grid, text="Envoyer des fichiers", command=self.pick_files)
        self.inbox_btn = ttk.Button(grid, text="Fichiers reçus", command=self.open_inbox)
        for i, b in enumerate((self.term_btn, self.files_btn, self.inbox_btn)):
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            grid.columnconfigure(i, weight=1)

        self.pair_frame = ttk.Frame(card, style="Card.TFrame")
        ttk.Label(self.pair_frame, text="PC trouvés sur ton réseau :", style="CardMuted.TLabel").pack(anchor="w")
        self.found = ttk.Frame(self.pair_frame, style="Card.TFrame")
        self.found.pack(fill="x", pady=6)
        manual = ttk.Frame(self.pair_frame, style="Card.TFrame")
        manual.pack(fill="x", pady=(6, 0))
        ttk.Label(manual, text="Ou par adresse IP :", style="CardMuted.TLabel").pack(side="left")
        self.ip_entry = tk.Entry(manual, bg=CARD2, fg=FG, insertbackground=FG, relief="flat", width=18)
        self.ip_entry.pack(side="left", padx=6, ipady=3)
        ttk.Button(manual, text="Associer", style="Tool.TButton",
                   command=lambda: self.pair(self.ip_entry.get().strip())).pack(side="left")

        self.drop_zone = tk.Label(r, text="Glisse des fichiers ou des dossiers ici\npour les envoyer sur l'autre PC",
                                  bg=BG, fg=MUTED, font=(FONT, 10), height=4,
                                  highlightthickness=2, highlightbackground="#343947", highlightcolor="#343947")
        self.drop_zone.pack(fill="x", padx=20, pady=(0, 8))
        self.progress = ttk.Progressbar(r, mode="determinate")
        self.progress_lbl = ttk.Label(r, text="", style="Muted.TLabel")

        opts = ttk.Frame(r, padding=(20, 4))
        opts.pack(fill="x")
        cfg = config.load()
        self.vars = {}
        for key, text in [("clipboard_sync", "Copier-coller partagé entre les deux PC"),
                          ("allow_control", "Autoriser l'autre PC à voir et piloter celui-ci"),
                          ("allow_exec", "Autoriser l'autre PC à lancer des commandes ici"),
                          ("allow_files", "Autoriser l'autre PC à envoyer / lire des fichiers")]:
            v = tk.BooleanVar(value=bool(cfg.get(key, True)))
            ttk.Checkbutton(opts, text=text, variable=v,
                            command=lambda k=key, v=v: config.update(**{k: v.get()})).pack(anchor="w", pady=1)
            self.vars[key] = v
        self.autostart = tk.BooleanVar(value=autostart_enabled())
        ttk.Checkbutton(opts, text="Lancer DragonControl au démarrage de Windows", variable=self.autostart,
                        command=lambda: set_autostart(self.autostart.get())).pack(anchor="w", pady=1)

        logf = ttk.Frame(r, padding=(20, 6, 20, 4))
        logf.pack(fill="both", expand=True)
        head = ttk.Frame(logf)
        head.pack(fill="x")
        ttk.Label(head, text="Activité", style="Muted.TLabel").pack(side="left")
        self.unpair_btn = ttk.Button(head, text="Dissocier", style="Tool.TButton", command=self.unpair)
        self.unpair_btn.pack(side="right")
        self.logbox = tk.Text(logf, height=7, bg=CARD, fg=MUTED, relief="flat", font=(FONT, 9),
                              wrap="word", padx=8, pady=6, state="disabled")
        self.logbox.pack(fill="both", expand=True, pady=(4, 0))
        ttk.Button(r, text="Quitter DragonControl", style="Tool.TButton", command=self.quit).pack(pady=(4, 12))

    def _install_drop(self):
        try:
            self.dropper = winapi.FileDropTarget(self.root, lambda files: self.post(lambda: self.send_paths(files)))
        except Exception as e:
            self._log(f"Glisser-déposer indisponible : {e}")

    # --- état
    def _refresh(self):
        cfg = config.load()
        ips = ", ".join(config.listen_ips(cfg)) or "aucune adresse réseau"
        admin = " · mode administrateur" if winapi.own_integrity() >= 0x3000 else ""
        self.me_lbl.configure(text=f"Ce PC : {cfg['name']} · {ips}{admin}")
        paired = bool(cfg.get("pair_code"))
        peer = cfg["peer"].get("name")
        if not paired:
            self.dot.itemconfigure(self.dot_id, fill=MUTED)
            self.peer_lbl.configure(text="Aucun PC associé")
            self.peer_sub.configure(text="Lance DragonControl sur l'autre PC : il apparaît ici, clique « Associer ».")
            self.actions.pack_forget()
            self.pair_frame.pack(fill="x")
            self.unpair_btn.pack_forget()
            self._refresh_found()
        else:
            self.pair_frame.pack_forget()
            self.actions.pack(fill="x")
            if not self.unpair_btn.winfo_ismapped():
                self.unpair_btn.pack(side="right")
            up = self.host.peer_online
            self.dot.itemconfigure(self.dot_id, fill=GOOD if up else BAD)
            self.peer_lbl.configure(text=peer or "PC associé")
            via = self.host.link.peer_addr if up and self.host.link else None
            self.peer_sub.configure(text=f"Connecté via {via}" if up else "Hors ligne — DragonControl est-il lancé sur l'autre PC ?")
            for b in (self.view_btn, self.term_btn, self.files_btn):
                b.configure(state="normal" if up else "disabled")
        if self.controlled:
            names = ", ".join(sorted(set(self.host.controllers.values()))) or peer
            self.banner_lbl.configure(text=f"● {names} voit et contrôle ce PC")
            if not self.banner.winfo_ismapped():
                self.banner.pack(fill="x", after=self.me_lbl.master)
        else:
            self.banner.pack_forget()
        self._update_tray()

    def _refresh_found(self):
        for w in self.found.winfo_children():
            w.destroy()
        peers = self.host.discovery.peers()
        if not peers:
            ttk.Label(self.found, text="Recherche en cours…", style="CardMuted.TLabel").pack(anchor="w")
        for name, info in sorted(peers.items()):
            row = ttk.Frame(self.found, style="Card.TFrame")
            row.pack(fill="x", pady=2)
            ttk.Label(row, text=f"\U0001F5A5  {name}   ({info['ip']})", style="Card.TLabel").pack(side="left")
            ttk.Button(row, text="Associer", style="Tool.TButton",
                       command=lambda ip=info["ip"]: self.pair(ip)).pack(side="right")

    def _poll(self):
        try:
            while True:
                ev, kw = self.q.get_nowait()
                self._handle(ev, kw)
        except queue.Empty:
            pass
        self.root.after(40, self._poll)

    def _handle(self, ev, kw):
        if ev == "call":
            kw["fn"]()
        elif ev == "log":
            self._log(kw["msg"])
        elif ev in ("link", "paired"):
            self._refresh()
            if ev == "link":
                self.toast(f"{kw.get('name')} est {'connecté' if kw.get('up') else 'déconnecté'}")
        elif ev == "discovered":
            if not config.load().get("pair_code"):
                self._refresh_found()
        elif ev == "controlled":
            self.controlled = kw["active"]
            self._refresh()
        elif ev == "received":
            folder = kw["folder"]
            n = len(kw["paths"])
            self.toast(f"{n} élément(s) reçu(s) de {kw.get('name')}",
                       action=lambda: os.startfile(folder), action_label="Ouvrir le dossier")
        elif ev == "toast":
            self.toast(kw["msg"])
        elif ev == "pair_request":
            self._ask_pair(kw)
        elif ev == "pair_waiting":
            self._waiting(kw)

    def _log(self, msg):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", time.strftime("%H:%M:%S  ") + msg + "\n")
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > 300:
            self.logbox.delete("1.0", f"{lines - 300}.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def toast(self, text, action=None, action_label=None):
        Toast(self.root, text, action, action_label)

    # --- association
    def pair(self, ip):
        if not ip:
            return
        self._log(f"Demande d'association envoyée à {ip}…")

        def worker():
            try:
                name = self.host.pair_with(ip)
                self.post(lambda: (self._close_wait(), self.toast(f"Associé avec {name} ✔")))
            except Exception as e:
                self.post(lambda: (self._close_wait(), messagebox.showerror("DragonControl", f"Association impossible :\n{e}", parent=self.root)))
        threading.Thread(target=worker, daemon=True).start()

    def _waiting(self, kw):
        self._close_wait()
        w = self.wait_win = tk.Toplevel(self.root)
        w.title("Association")
        w.configure(bg=BG)
        w.transient(self.root)
        w.attributes("-topmost", True)
        tk.Label(w, text=f"Association avec {kw['name']} ({kw.get('ip', '?')})", bg=BG, fg=FG,
                 font=(FONT, 11, "bold")).pack(padx=24, pady=(20, 4))
        tk.Label(w, text="Vérifie que l'autre PC affiche exactement ce code,\npuis confirme ici ET clique « Accepter » là-bas.",
                 bg=BG, fg=MUTED, font=(FONT, 9), justify="center").pack(padx=24)
        tk.Label(w, text=kw["sas"], bg=BG, fg=ACCENT, font=(FONT, 28, "bold")).pack(pady=(6, 6))
        row = tk.Frame(w, bg=BG)
        row.pack(pady=(4, 18))
        answered = {"v": False}

        def answer(ok):
            if not answered["v"]:
                answered["v"] = True
                kw["reply"](ok)
            if ok:
                for b in row.winfo_children():
                    b.configure(state="disabled")
                status.configure(text="Confirmé ici — en attente de « Accepter » sur l'autre PC…")
            else:
                self._close_wait()
        ttk.Button(row, text="Même code", style="Accent.TButton", command=lambda: answer(True)).pack(side="left", padx=6)
        ttk.Button(row, text="Codes différents", command=lambda: answer(False)).pack(side="left", padx=6)
        status = tk.Label(w, text="", bg=BG, fg=MUTED, font=(FONT, 9))
        status.pack(pady=(0, 12))
        w.protocol("WM_DELETE_WINDOW", lambda: answer(False))

    def _close_wait(self):
        w = getattr(self, "wait_win", None)
        if w:
            try:
                w.destroy()
            except tk.TclError:
                pass
            self.wait_win = None

    def _ask_pair(self, kw):
        self.show()
        w = tk.Toplevel(self.root)
        w.title("Demande d'association")
        w.configure(bg=BG)
        w.attributes("-topmost", True)
        tk.Label(w, text=f"{kw['name']} ({kw['ip']}) veut s'associer à ce PC.", bg=BG, fg=FG,
                 font=(FONT, 11, "bold")).pack(padx=24, pady=(20, 4))
        tk.Label(w, text="Il pourra voir l'écran, piloter la souris et le clavier,\nlancer des commandes et échanger des fichiers.",
                 bg=BG, fg=MUTED, font=(FONT, 9), justify="center").pack(padx=24)
        tk.Label(w, text="Code (doit être le même sur l'autre PC) :", bg=BG, fg=MUTED, font=(FONT, 9)).pack(pady=(12, 0))
        tk.Label(w, text=kw["sas"], bg=BG, fg=ACCENT, font=(FONT, 28, "bold")).pack()
        row = tk.Frame(w, bg=BG)
        row.pack(pady=16)
        done = {"v": False}

        def answer(ok):
            if not done["v"]:
                done["v"] = True
                kw["reply"](ok)
            w.destroy()
        ttk.Button(row, text="Accepter", style="Accent.TButton", command=lambda: answer(True)).pack(side="left", padx=6)
        ttk.Button(row, text="Refuser", command=lambda: answer(False)).pack(side="left", padx=6)
        w.protocol("WM_DELETE_WINDOW", lambda: answer(False))
        w.after(75000, lambda: answer(False) if not done["v"] else None)

    def unpair(self):
        if messagebox.askyesno("DragonControl", "Dissocier ce PC ? Il faudra refaire l'association.", parent=self.root):
            self.host.unpair()

    # --- actions
    def open_viewer(self):
        if self.viewer:
            self.viewer.win.lift()
            return
        self.viewer = Viewer(self)

    def open_terminal(self):
        if self.terminal:
            self.terminal.win.lift()
            return
        self.terminal = Terminal(self)

    def open_inbox(self):
        d = config.load()["received_dir"]
        os.makedirs(d, exist_ok=True)
        os.startfile(d)

    def pick_files(self):
        paths = filedialog.askopenfilenames(parent=self.root, title="Fichiers à envoyer")
        if paths:
            self.send_paths(list(paths))

    def send_paths(self, paths):
        if not paths:
            return
        if not self.host.peer_online:
            self.toast("L'autre PC est hors ligne.")
            return
        peer = config.load()["peer"].get("name")
        self.progress["value"] = 0
        self.progress.pack(fill="x", padx=20, after=self.drop_zone)
        self.progress_lbl.pack(after=self.progress)
        self.progress_lbl.configure(text=f"Envoi vers {peer}…")
        state = {"t": 0}

        def progress(done, total):
            now = time.time()
            if now - state["t"] > 0.1:
                state["t"] = now
                pct = 100 * done / total if total else 100
                self.post(lambda: (self.progress.configure(value=pct),
                                   self.progress_lbl.configure(text=f"Envoi vers {peer}… {pct:.0f} % ({done >> 20} / {total >> 20} Mo)")))

        def worker():
            try:
                client.push(paths, progress=progress)
                self.post(lambda: self._sent(f"{len(paths)} élément(s) envoyé(s) sur {peer} (dossier « DragonControl Reçus » du bureau)"))
            except Exception as e:
                self.post(lambda: self._sent(f"Échec de l'envoi : {e}"))
        threading.Thread(target=worker, daemon=True).start()

    def _sent(self, msg):
        self.progress.pack_forget()
        self.progress_lbl.pack_forget()
        self.toast(msg)
        self._log(msg)

    def cut_control(self):
        config.update(allow_control=False)
        self.vars["allow_control"].set(False)
        self.host.cut_control()
        self._log("Contrôle à distance coupé (réactivable dans les options).")
        self.toast("Le contrôle de ce PC est désactivé. Recoche l'option pour le réautoriser.")

    # --- fenêtre / zone de notification
    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def hide(self):
        self.root.withdraw()
        if not getattr(self, "_hint_shown", False):
            self._hint_shown = True
            self.toast("DragonControl continue en arrière-plan (icône près de l'horloge).")

    def quit(self):
        self.host.stop()
        if self.tray:
            self.tray.stop()
        self.root.destroy()
        os._exit(0)

    def _start_tray(self):
        try:
            import pystray
        except ImportError:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Ouvrir DragonControl", lambda: self.post(self.show), default=True),
            pystray.MenuItem("Voir et contrôler l'écran", lambda: self.post(self.open_viewer)),
            pystray.MenuItem("Terminal", lambda: self.post(self.open_terminal)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quitter", lambda: self.post(self.quit)))
        self._tray_imgs = {k: make_icon_image(64, c) for k, c in
                           (("off", "#5a606e"), ("on", ACCENT), ("ctl", BAD))}
        self.tray = pystray.Icon("DragonControl", self._tray_imgs["off"], "DragonControl", menu)
        self.tray.run_detached()

    def _update_tray(self):
        if not self.tray:
            return
        cfg = config.load()
        peer = cfg["peer"].get("name") or "aucun PC"
        if self.controlled:
            key, tip = "ctl", f"DragonControl — {peer} contrôle ce PC"
        elif self.host.peer_online:
            key, tip = "on", f"DragonControl — connecté à {peer}"
        else:
            key, tip = "off", f"DragonControl — {peer} hors ligne"
        try:
            self.tray.icon = self._tray_imgs[key]
            self.tray.title = tip
        except Exception:
            pass

    def _start_single_instance(self):
        self._single = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._single.bind(("127.0.0.1", SINGLE_PORT))
        self._single.listen(4)

        def loop():
            while True:
                try:
                    c, _ = self._single.accept()
                    data = c.recv(16)
                    c.close()
                    if data.startswith(b"show"):
                        self.post(self.show)
                except OSError:
                    return
        threading.Thread(target=loop, daemon=True).start()

    def run(self):
        self.root.mainloop()


# ------------------------------------------------------------ démarrage

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _launch_cmd():
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    return f'"{exe}" "{os.path.join(APP_ROOT, "DragonControl.pyw")}" --hidden'


def autostart_enabled():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "DragonControl")
            return True
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "DragonControl", 0, winreg.REG_SZ, _launch_cmd())
        else:
            try:
                winreg.DeleteValue(k, "DragonControl")
            except OSError:
                pass


TASK_NAME = "DragonControl"


def _ping_instance(show):
    """True si une instance tourne déjà (et lui demande d'afficher sa fenêtre)."""
    try:
        s = socket.create_connection(("127.0.0.1", SINGLE_PORT), timeout=0.5)
        s.sendall(b"show" if show else b"ping")
        s.close()
        return True
    except OSError:
        return False


def _run_admin_task():
    """Mode administrateur : démarre la tâche planifiée « DragonControl »
    (RunLevel Highest, créée par install.ps1 -Admin) sans fenêtre UAC.
    False si la tâche n'existe pas."""
    r = subprocess.run(["schtasks", "/run", "/tn", TASK_NAME], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    return r.returncode == 0


def main(argv=None):
    argv = argv or sys.argv[1:]
    hidden = "--hidden" in argv
    if _ping_instance(show=not hidden):
        return  # déjà lancé : on remet simplement la fenêtre au premier plan
    # Mode administrateur : un lancement normal (raccourci, démarrage de Windows)
    # passe par la tâche planifiée élevée. --from-task évite toute boucle si la
    # tâche était mal configurée (non élevée).
    if ("--from-task" not in argv and "--no-task" not in argv
            and winapi.own_integrity() < 0x3000 and _run_admin_task()):
        if not hidden:
            for _ in range(60):
                time.sleep(0.5)
                if _ping_instance(show=True):
                    break
        return
    App(hidden=hidden).run()
