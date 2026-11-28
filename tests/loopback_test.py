# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Test de bout en bout sur une seule machine : deux instances (PC-A sur
127.0.0.1, PC-B sur 127.0.0.2) avec des configurations séparées.
Usage : python tests/loopback_test.py"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PORT = 47850


def write_cfg(appdata, name, listen, peer_ip, inbox):
    d = os.path.join(appdata, "DragonControl")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
        json.dump({"name": name, "port": PORT, "listen": [listen], "clipboard_sync": False,
                   "peer": {"name": None, "addrs": [peer_ip]}, "received_dir": inbox}, f)


def suspend(pid, on):
    """Gèle / dégèle un processus (simule un PC qui disparaît sans fermer TCP)."""
    import ctypes
    ntdll = ctypes.WinDLL("ntdll")
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    h = k32.OpenProcess(0x0800, False, pid)  # PROCESS_SUSPEND_RESUME
    try:
        (ntdll.NtSuspendProcess if on else ntdll.NtResumeProcess)(ctypes.c_void_p(h))
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))


def peer_main(appdata):
    os.environ["APPDATA"] = appdata
    # le python du venv est un lanceur : on publie le PID du vrai processus
    with open(os.path.join(appdata, "pid"), "w") as f:
        f.write(str(os.getpid()))
    from dragoncontrol import winapi
    winapi.set_dpi_aware()
    from dragoncontrol.services import Host

    def emit(ev, **kw):
        if ev == "pair_request":
            kw["reply"](True)
    h = Host(emit)
    h.start()
    while True:
        time.sleep(1)


def main():
    base = tempfile.mkdtemp(prefix="dc_test_")
    a_dir, b_dir = os.path.join(base, "A"), os.path.join(base, "B")
    write_cfg(a_dir, "PC-A", "127.0.0.1", "127.0.0.2", os.path.join(base, "inboxA"))
    write_cfg(b_dir, "PC-B", "127.0.0.2", "127.0.0.1", os.path.join(base, "inboxB"))
    peer = subprocess.Popen([sys.executable, __file__, "--peer", b_dir])
    os.environ["APPDATA"] = a_dir
    from dragoncontrol import client, config, net, winapi
    winapi.set_dpi_aware()
    from dragoncontrol.services import Host
    events = []
    host = Host(lambda ev, **kw: events.append((ev, kw)))
    ok = True

    def check(label, cond, extra=""):
        nonlocal ok
        ok &= bool(cond)
        print(f"[{'OK ' if cond else 'ÉCHEC'}] {label} {extra}")

    try:
        host.start()
        time.sleep(1.5)
        # 1. association en un clic (auto-acceptée côté B)
        name = host.pair_with("127.0.0.2", PORT, auto_confirm=True)
        check("association (avec engagement)", name == "PC-B", name)
        try:
            host.pair_with("127.0.0.2", PORT, auto_confirm=True)
            check("2e association refusée (PC déjà associé)", False)
        except Exception as e:
            check("2e association refusée (PC déjà associé)", True, f"({type(e).__name__})")
        cfg = config.load()
        check("clé chiffrée au repos (DPAPI)", "pair_code_dpapi" in open(config.CONFIG_PATH, encoding="utf-8").read()
              and cfg["pair_code"] not in open(config.CONFIG_PATH, encoding="utf-8").read())
        # 2. lien permanent
        for _ in range(40):
            if host.peer_online:
                break
            time.sleep(0.25)
        check("lien permanent", host.peer_online)
        # 3. mauvaise clé refusée
        bad = dict(cfg, pair_code=config.new_pair_code())
        try:
            net.connect("rpc", bad, op="info")
            check("mauvaise clé refusée", False)
        except net.AuthError as e:
            check("mauvaise clé refusée", True, f"({e})")
        # 3b. une adresse morte en tête ne bloque pas les suivantes
        ch, _ = net.connect("rpc", cfg, addrs=["127.0.0.9", "127.0.0.2"], timeout=1, op="info")
        ch.recv()
        ch.close()
        check("adresse suivante essayée", True)
        # 3c. copier-coller désactivé chez B (clipboard_sync=False) => lecture refusée
        try:
            client.rpc("clip_get")
            check("presse-papiers distant protégé par l'interrupteur", False)
        except OSError as e:
            check("presse-papiers distant protégé par l'interrupteur", "désactivé" in str(e), f"({e})")
        # 4. commande + suivi du dossier courant
        out = []
        code, cwd = client.run_command("Write-Output 'bonjour é'; Set-Location C:\\Windows; cmd /c exit 3",
                                       on_output=lambda t, e: out.append(t))
        check("commande", "bonjour é" in "".join(out) and code == 3 and cwd.lower() == "c:\\windows",
              f"code={code} cwd={cwd} out={''.join(out).strip()!r}")
        # 5. fichiers : push d'un dossier puis pull
        src = os.path.join(base, "src", "Dossier test")
        os.makedirs(os.path.join(src, "sous"), exist_ok=True)
        blob = os.urandom(3 * 1024 * 1024 + 17)
        with open(os.path.join(src, "sous", "gros.bin"), "wb") as f:
            f.write(blob)
        with open(os.path.join(src, "texte.txt"), "w", encoding="utf-8") as f:
            f.write("salut")
        res = client.push([src])
        got = os.path.join(res[0], "sous", "gros.bin")
        check("envoi de dossier", os.path.exists(got) and open(got, "rb").read() == blob, res[0])
        res2 = client.push([src])
        check("pas d'écrasement (renommage)", res2[0].endswith("Dossier test (2)"), res2[0])
        back = client.pull(os.path.join(res[0], "texte.txt"), os.path.join(base, "pulled"))
        check("récupération de fichier", open(back[0], encoding="utf-8").read() == "salut", back[0])
        try:
            ch, _ = net.connect("push", cfg, mode="inbox")
            ch.send({"t": "begin", "total": 1, "tops": ["x"]})
            ch.send({"t": "file", "rel": "../evasion.txt", "size": 1})
            ch.recv()
            escaped = False
        except Exception:
            escaped = os.path.exists(os.path.join(base, "evasion.txt"))
        check("chemin ../ refusé", not escaped)
        # 6. capture d'écran
        msg, data = client.rpc("shot", scale=0.25)
        check("capture d'écran", data[:8] == b"\x89PNG\r\n\x1a\n", f"{msg['w']}x{msg['h']}, {len(data) >> 10} Ko")
        # 7. flux de la visionneuse
        got_frame = threading.Event()
        sc = client.ScreenClient(on_frame=got_frame.set, on_close=lambda e: None)
        sc.start(800, 450)
        t0 = time.time()
        check("flux écran (1re image)", got_frame.wait(5), f"{(time.time() - t0) * 1000:.0f} ms, {sc.fb.size if sc.fb else None}")
        frames = {"n": 0}
        sc.on_frame = lambda: frames.__setitem__("n", frames["n"] + 1)
        sc.send({"t": "full"})
        time.sleep(1)
        check("rafraîchissement", frames["n"] >= 1, f"{frames['n']} image(s)/s")
        # 7b. disparition silencieuse de l'hôte (processus gelé : ni FIN ni RST)
        closed = threading.Event()
        why = {}
        sc.on_close = lambda err: (why.__setitem__("err", err), closed.set())
        b_pid = int(open(os.path.join(b_dir, "pid")).read())
        suspend(b_pid, True)
        try:
            t0 = time.time()
            for i in range(2000):
                sc.send({"t": "mm", "x": i / 2000, "y": 0.5})
                sc.send({"t": "k", "vk": 0x41, "sc": 0, "e": 0, "u": 1})
            dt = time.time() - t0
            check("envois non bloquants pendant le gel", dt < 0.5, f"{dt * 1000:.0f} ms pour 4000 messages")
            got = closed.wait(15)
            check("coupure détectée par le battement de cœur", got, f"{time.time() - t0:.1f} s — {why.get('err')}")
        finally:
            suspend(b_pid, False)
        sc.close()
        # 7c. reconnexion après la coupure
        got_frame2 = threading.Event()
        sc2 = client.ScreenClient(on_frame=got_frame2.set, on_close=lambda e: None)
        sc2.start(640, 360)
        check("reconnexion de la visionneuse", got_frame2.wait(8))
        time.sleep(0.3)
        sc2.close()
        # 7c bis. hôte 1.0.3 : annonce "hb", pings sur écran immobile, une seule visionneuse à la fois
        check("hôte annonce le battement de cœur", sc2.host_hb if hasattr(sc2, "host_hb") else False)
        closed_a = threading.Event()
        va = client.ScreenClient(on_frame=lambda: None, on_close=lambda e: closed_a.set())
        va.start(320, 200)
        time.sleep(1)
        vb = client.ScreenClient(on_frame=lambda: None, on_close=lambda e: None)
        vb.start(320, 200)
        check("nouvelle visionneuse remplace l'ancienne", closed_a.wait(5))
        t_last = vb.last_recv
        time.sleep(4.5)
        check("pings de l'hôte (écran immobile)", vb.running and vb.last_recv > t_last)
        vb.close()
        msg, _ = client.rpc("unblock")
        check("rpc unblock", msg.get("t") == "ok" and "blocked" in msg, str(msg))
        check("détection du blocage (rien ne bloque ici)", winapi.input_block_reason() is None,
              f"intégrité propre=0x{winapi.own_integrity():x}")
        # 7d. hook clavier : stop() immédiatement après start() ne laisse rien derrière
        g = winapi.KeyboardGrabber(lambda: False, lambda *a: None)
        g.start()
        g.stop()
        g._thread.join(3)
        check("hook clavier arrêté sans course", not g._thread.is_alive())
        # 8. presse-papiers local (sauvegardé puis restauré)
        before = winapi.clipboard_read()
        winapi.clipboard_write("text", "DragonControl ✓ test")
        check("presse-papiers texte", winapi.clipboard_read() == ("text", "DragonControl ✓ test"))
        from PIL import Image
        import io
        im = Image.new("RGB", (40, 30), (255, 106, 43))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        winapi.clipboard_write("image", buf.getvalue())
        clip = winapi.clipboard_read()
        img2 = Image.open(io.BytesIO(winapi.dib_to_png(clip[1]))) if clip and clip[0] == "dib" else None
        check("presse-papiers image", img2 is not None and img2.size == (40, 30) and img2.getpixel((5, 5))[:3] == (255, 106, 43))
        winapi.clipboard_write("files", [os.path.join(src, "texte.txt")])
        check("presse-papiers fichiers", winapi.clipboard_read() == ("files", [os.path.join(src, "texte.txt")]))
        if before and before[0] == "text":
            winapi.clipboard_write("text", before[1])
        elif before and before[0] == "files":
            winapi.clipboard_write("files", before[1])
        # 9. journal des commandes côté B
        log = os.path.join(b_dir, "DragonControl", "commandes.log")
        check("journal des commandes", os.path.exists(log) and "bonjour" in open(log, encoding="utf-8").read())
    finally:
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(peer.pid)], capture_output=True)
        except OSError:
            peer.kill()
        host.stop()
    print("\nRÉSULTAT :", "tout est bon" if ok else "des tests ont échoué")
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--peer":
        peer_main(sys.argv[2])
    else:
        sys.exit(main())
