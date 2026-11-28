# DragonControl | créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari | licence MIT (voir LICENSE)
r"""dc : pilotage headless de l'autre PC.

  dc status                       état de l'association et du PC pair
  dc run "Get-Process | select -f 5"   lance une commande PowerShell là-bas
  dc push fichier.zip dossier\    envoie dans « DragonControl Reçus » (ou --dest C:\chemin)
  dc pull "C:\Users\X\Desktop\a.txt" [dossier_local]
  dc shot [ecran.png] [--scale 0.5]    capture d'écran du PC pair
  dc click 500 300 [--right] [--double]
  dc move 500 300 | dc scroll -3 | dc type "bonjour" | dc key ctrl+shift+esc
  dc clip                         affiche le presse-papiers du PC pair
  dc clip "texte"                 remplace le presse-papiers du PC pair
  dc unblock                      réduit la fenêtre administrateur qui bloque souris/clavier là-bas
"""
import argparse
import os
import sys
import time

from . import __author__, __version__, client, config, winapi


def _progress(label):
    state = {"t": 0}

    def cb(done, total):
        now = time.time()
        if now - state["t"] > 0.2 or done == total:
            state["t"] = now
            pct = 100 * done / total if total else 100
            sys.stderr.write(f"\r{label} {pct:5.1f} %  ({done >> 20}/{total >> 20} Mo)")
            sys.stderr.flush()
    return cb


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    winapi.set_dpi_aware()
    p = argparse.ArgumentParser(prog="dc", description=f"DragonControl | pilotage de l'autre PC (par {__author__})",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--version", action="version", version=f"DragonControl {__version__} | par {__author__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    r = sub.add_parser("run")
    r.add_argument("command", nargs="+")
    r.add_argument("--cwd")
    r.add_argument("--timeout", type=float)
    ps = sub.add_parser("push")
    ps.add_argument("paths", nargs="+")
    ps.add_argument("--dest")
    pl = sub.add_parser("pull")
    pl.add_argument("remote")
    pl.add_argument("local", nargs="?", default=".")
    sh = sub.add_parser("shot")
    sh.add_argument("out", nargs="?", default="ecran-distant.png")
    sh.add_argument("--mon", type=int, default=1)
    sh.add_argument("--scale", type=float, default=1.0)
    for name in ("click", "move"):
        c = sub.add_parser(name)
        c.add_argument("x", type=int)
        c.add_argument("y", type=int)
        if name == "click":
            c.add_argument("--right", action="store_true")
            c.add_argument("--middle", action="store_true")
            c.add_argument("--double", action="store_true")
        c.add_argument("--mon", type=int, default=1)
    sc = sub.add_parser("scroll")
    sc.add_argument("clicks", type=int)
    t = sub.add_parser("type")
    t.add_argument("text")
    k = sub.add_parser("key")
    k.add_argument("combo")
    cl = sub.add_parser("clip")
    cl.add_argument("text", nargs="?")
    sub.add_parser("unblock", help="réduire la fenêtre administrateur qui bloque souris et clavier là-bas")
    a = p.parse_args(argv)

    cfg = config.load()
    try:
        if a.cmd == "status":
            print(f"Ce PC   : {cfg['name']}  écoute sur {', '.join(config.listen_ips(cfg)) or '-'}")
            if not cfg.get("pair_code"):
                print("Associé : non (ouvre DragonControl pour associer les PC)")
                return 1
            print(f"Pair    : {cfg['peer'].get('name')}  adresses {', '.join(config.peer_addrs(cfg))}")
            msg, _ = client.rpc("info", cfg)
            mons = " · ".join(f"{m['width']}x{m['height']}" for m in msg["monitors"])
            print(f"En ligne: oui  écrans {mons}  autorisations {msg['allow']}")
        elif a.cmd == "run":
            def out(text, err):
                (sys.stderr if err else sys.stdout).write(text)
                (sys.stderr if err else sys.stdout).flush()
            code, _ = client.run_command(" ".join(a.command), a.cwd, out, cfg, timeout=a.timeout)
            return code or 0
        elif a.cmd == "push":
            res = client.push(a.paths, mode="dest" if a.dest else "inbox", dest=a.dest,
                              progress=_progress("Envoi"), cfg=cfg)
            sys.stderr.write("\n")
            for path in res:
                print(path)
        elif a.cmd == "pull":
            res = client.pull(a.remote, os.path.abspath(a.local), progress=_progress("Réception"), cfg=cfg)
            sys.stderr.write("\n")
            for path in res:
                print(path)
        elif a.cmd == "shot":
            fmt = "jpg" if a.out.lower().endswith((".jpg", ".jpeg")) else "png"
            msg, data = client.rpc("shot", cfg, mon=a.mon, scale=a.scale, fmt=fmt)
            with open(a.out, "wb") as f:
                f.write(data)
            print(f"{os.path.abspath(a.out)}  ({msg['w']}x{msg['h']})")
        elif a.cmd in ("click", "move", "scroll", "type", "key"):
            if a.cmd == "click":
                b = "right" if a.right else "middle" if a.middle else "left"
                ev = {"t": "click", "x": a.x, "y": a.y, "button": b, "double": a.double}
            elif a.cmd == "move":
                ev = {"t": "move", "x": a.x, "y": a.y}
            elif a.cmd == "scroll":
                ev = {"t": "scroll", "d": a.clicks}
            elif a.cmd == "type":
                ev = {"t": "type", "s": a.text}
            else:
                ev = {"t": "key", "s": a.combo}
            client.rpc("input", cfg, events=[ev], mon=getattr(a, "mon", 1))
        elif a.cmd == "clip":
            if a.text is None:
                msg, data = client.rpc("clip_get", cfg)
                if msg.get("kind") == "text":
                    sys.stdout.write(data.decode("utf-8", "replace"))
                elif msg.get("kind") == "image":
                    with open("presse-papiers-distant.png", "wb") as f:
                        f.write(data)
                    print("Image enregistrée : presse-papiers-distant.png")
                elif msg.get("kind") == "files":
                    print("\n".join(msg["files"]))
            else:
                client.rpc("clip_set", cfg, text=a.text)
        elif a.cmd == "unblock":
            msg, _ = client.rpc("unblock", cfg)
            if not msg.get("blocked"):
                print("Fenêtre administrateur réduite : souris et clavier de nouveau utilisables."
                      if msg.get("done") else "Rien ne bloquait : souris et clavier utilisables.")
            elif msg.get("why") == "secure":
                print("Écran sécurisé (verrouillage / UAC) sur l'autre PC : impossible à distance.")
                return 3
            else:
                print("La fenêtre administrateur n'a pas pu être réduite.")
                return 3
    except Exception as e:
        sys.stderr.write(f"dc : {e}\n")
        return 2
    return 0
