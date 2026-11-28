# DragonControl | créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari | licence MIT (voir LICENSE)
"""Côté « contrôleur » : opérations vers le PC pair."""
import codecs
import io
import os
import queue
import threading
import time

from . import config, net, transfer


def rpc(op, cfg=None, **kw):
    ch, _ = net.connect("rpc", cfg, op=op, **kw)
    try:
        msg, data = ch.recv()
        if msg.get("t") == "error":
            raise OSError(msg.get("msg"))
        return msg, data
    finally:
        ch.close()


def run_command(cmd, cwd=None, on_output=None, cfg=None, timeout=None, cancel=None):
    """Exécute `cmd` (PowerShell) sur le PC pair. on_output(texte, est_erreur).
    Renvoie (code_retour, dossier_courant). cancel : threading.Event optionnel."""
    # « exec_timeout » et non « timeout » : ce dernier est le délai de CONNEXION de
    # net.connect. Avant, la durée limite de la commande était prise pour ce délai
    # (jusqu'à 21 s d'attente sur une adresse morte) et n'arrivait jamais à l'hôte.
    ch, _ = net.connect("exec", cfg, cmd=cmd, cwd=cwd, exec_timeout=timeout)
    decoders = {"o": codecs.getincrementaldecoder("utf-8")("replace"),
                "e": codecs.getincrementaldecoder("utf-8")("replace")}
    if cancel:
        def watch():
            cancel.wait()
            try:
                ch.send({"t": "kill"})
            except Exception:
                pass
        threading.Thread(target=watch, daemon=True).start()
    try:
        while True:
            msg, data = ch.recv()
            t = msg.get("t")
            if t == "out":
                text = decoders[msg.get("s", "o")].decode(data)
                if text and on_output:
                    on_output(text, msg.get("s") == "e")
            elif t == "exit":
                return msg.get("code"), msg.get("cwd")
            elif t == "error":
                raise OSError(msg.get("msg"))
    finally:
        if cancel:
            cancel.set()
        ch.close()


def push(paths, mode="inbox", dest=None, progress=None, cfg=None):
    """Envoie des fichiers/dossiers. mode : inbox (dossier « Reçus »), clip
    (prêts à coller), dest (dossier `dest` du PC pair)."""
    ch, _ = net.connect("push", cfg, mode=mode, dest=dest)
    try:
        transfer.send_tree(ch, paths, progress)
        msg, _ = ch.recv()
        if msg.get("t") != "ok":
            raise OSError(msg.get("msg", "échec du transfert"))
        return msg.get("paths", [])
    finally:
        ch.close()


def pull(path, local_dir, progress=None, cfg=None):
    ch, _ = net.connect("pull", cfg, path=path)
    try:
        return transfer.recv_tree(ch, local_dir, progress)
    finally:
        ch.close()


class ScreenClient:
    """Reçoit le flux d'écran dans un framebuffer PIL et envoie les entrées.

    - Les envois passent par une file et un thread d'écriture : ni le thread Tk
      ni le hook clavier ne bloquent jamais sur le réseau. Les déplacements de
      souris en retard sont fusionnés (seul le dernier part).
    - Battement de cœur : {"t":"ping"} toutes les 2 s ; si rien n'arrive de
      l'hôte pendant 8 s, la connexion est fermée (déco brutale, Wi-Fi coupé...).
    """
    HEARTBEAT = 2.0
    TIMEOUT = 8.0

    def __init__(self, on_frame, on_close, on_info=None, on_state=None, cfg=None):
        from PIL import Image
        self._Image = Image
        self.on_frame = on_frame
        self.on_close = on_close
        self.on_info = on_info
        self.on_state = on_state
        self.cfg = cfg
        self.ch = None
        self.fb = None
        self.lock = threading.Lock()
        self.info = None
        self.running = False
        self.error = None
        self._q = queue.Queue()
        self._mm = None
        self._mm_lock = threading.Lock()
        self._stop = threading.Event()
        self.last_recv = time.time()
        self.host_hb = False
        self.damage = None  # zone du framebuffer modifiée depuis le dernier take_damage()

    def take_damage(self, tile):
        """Pour l'affichage : renvoie ((W, H), [(boîte, image)]) avec une copie de
        chaque tuile (grille de `tile` pixels) touchée depuis le dernier appel, ou
        (None, []) si rien n'a changé. Ne recopie jamais l'écran entier pour un
        curseur qui clignote."""
        with self.lock:
            d, self.damage = self.damage, None
            if self.fb is None or d is None or d[0] >= d[2] or d[1] >= d[3]:
                return None, []
            W, H = self.fb.size
            out = []
            for ty in range(d[1] // tile * tile, d[3], tile):
                for tx in range(d[0] // tile * tile, d[2], tile):
                    box = (tx, ty, min(W, tx + tile), min(H, ty + tile))
                    out.append((box, self.fb.crop(box)))
            return (W, H), out

    def start(self, maxw, maxh, mon=1, quality="auto"):
        self.ch, welcome = net.connect("screen", self.cfg, hb=1)
        self.running = True
        self.last_recv = time.time()
        self._q.put({"t": "cfg", "maxw": maxw, "maxh": maxh, "mon": mon, "q": quality})
        for target in (self._writer, self._heartbeat, self._loop):
            threading.Thread(target=target, daemon=True).start()
        return welcome

    def send(self, msg):
        """Non bloquant : met le message en file."""
        if not self.running:
            return
        if msg.get("t") == "mm":
            with self._mm_lock:
                first = self._mm is None
                self._mm = msg
            if first:
                self._q.put(None)  # marqueur : envoyer le dernier déplacement
        else:
            self._q.put(msg)

    def close(self, reason=None):
        if reason and not self.error:
            self.error = reason
        self.running = False
        self._stop.set()
        self._q.put(None)
        if self.ch:
            self.ch.close()

    def _writer(self):
        while self.running:
            try:
                msg = self._q.get(timeout=0.5)
            except queue.Empty:
                continue
            if msg is None:
                with self._mm_lock:
                    msg, self._mm = self._mm, None
                if msg is None:
                    continue
            try:
                self.ch.send(msg)
            except Exception as e:
                self.close(f"envoi impossible : {e}")
                return

    def _heartbeat(self):
        while not self._stop.wait(self.HEARTBEAT):
            # délai appliqué seulement si l'hôte a annoncé "hb" (il envoie alors
            # des pings) : un hôte 1.0.2 se tait sur un écran immobile
            if self.host_hb and time.time() - self.last_recv > self.TIMEOUT:
                self.close(f"plus de nouvelles de l'autre PC depuis {self.TIMEOUT:.0f} s")
                return
            self.send({"t": "ping"})

    def _loop(self):
        Image = self._Image
        try:
            while self.running:
                msg, data = self.ch.recv()
                self.last_recv = time.time()
                t = msg.get("t")
                if t == "frame":
                    region = Image.open(io.BytesIO(data))
                    region.load()
                    with self.lock:
                        size = (msg["W"], msg["H"])
                        if self.fb is None or self.fb.size != size:
                            self.fb = Image.new("RGB", size)
                            self.damage = (0, 0) + size
                        x, y = msg["x"], msg["y"]
                        self.fb.paste(region, (x, y))
                        r = (max(0, x), max(0, y), min(size[0], x + region.width), min(size[1], y + region.height))
                        d = self.damage
                        self.damage = r if d is None else (min(d[0], r[0]), min(d[1], r[1]),
                                                           max(d[2], r[2]), max(d[3], r[3]))
                    self.send({"t": "ack"})
                    self.on_frame()
                elif t == "info":
                    self.info = msg
                    self.host_hb = bool(msg.get("hb"))
                    if self.on_info:
                        self.on_info(msg)
                elif t == "state":
                    if self.on_state:
                        self.on_state(msg)
                # "ping" et messages inconnus : ignorés (last_recv suffit)
        except Exception as e:
            if not self.error:
                self.error = str(e) or type(e).__name__
        finally:
            was_running = self.running
            self.close()
            self.on_close(self.error if was_running or self.error else None)
