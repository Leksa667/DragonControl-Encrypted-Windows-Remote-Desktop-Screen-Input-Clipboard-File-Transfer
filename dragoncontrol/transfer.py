# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Envoi / réception d'arborescences de fichiers sur un Channel."""
import os
import re

CHUNK = 1 << 20


def _entries(paths):
    out = []
    for p in paths:
        p = os.path.abspath(p)
        base = os.path.basename(p.rstrip("\\/")) or "racine"
        if os.path.isdir(p):
            out.append(("dir", p, base))
            for root, dirs, files in os.walk(p):
                rel_root = os.path.relpath(root, p)
                for d in dirs:
                    rel = os.path.normpath(os.path.join(base, rel_root, d))
                    out.append(("dir", os.path.join(root, d), rel))
                for f in files:
                    rel = os.path.normpath(os.path.join(base, rel_root, f))
                    out.append(("file", os.path.join(root, f), rel))
        elif os.path.isfile(p):
            out.append(("file", p, base))
        else:
            raise FileNotFoundError(p)
    return out


def total_size(paths):
    return sum(os.path.getsize(p) for kind, p, _ in _entries(paths) if kind == "file")


def send_tree(ch, paths, progress=None):
    entries = _entries(paths)
    total = sum(os.path.getsize(p) for kind, p, _ in entries if kind == "file")
    tops = [os.path.basename(os.path.abspath(p).rstrip("\\/")) or "racine" for p in paths]
    ch.send({"t": "begin", "total": total, "tops": tops})
    sent = 0
    for kind, path, rel in entries:
        rel = rel.replace("\\", "/")
        if kind == "dir":
            ch.send({"t": "dir", "rel": rel})
            continue
        st = os.stat(path)
        ch.send({"t": "file", "rel": rel, "size": st.st_size, "mtime": st.st_mtime})
        with open(path, "rb") as f:
            while True:
                data = f.read(CHUNK)
                if not data:
                    break
                ch.send({"t": "data"}, data)
                sent += len(data)
                if progress:
                    progress(sent, total)
        ch.send({"t": "end"})
    ch.send({"t": "done"})
    return total


_BAD = re.compile(r'[<>:"|?*\x00-\x1f]')


def _safe_parts(rel):
    parts = [p for p in re.split(r"[\\/]+", rel)]
    if not parts or any(p in ("", ".", "..") or _BAD.search(p) for p in parts):
        raise ValueError(f"chemin refusé : {rel!r}")
    return parts


def _unique(dest_dir, name):
    cand = name
    stem, ext = os.path.splitext(name)
    i = 2
    while os.path.exists(os.path.join(dest_dir, cand)):
        cand = f"{stem} ({i}){ext}"
        i += 1
    return cand


def recv_tree(ch, dest_dir, progress=None, first=None):
    """Reçoit une arborescence dans dest_dir. Les éléments de premier niveau
    sont renommés s'ils existent déjà. Renvoie la liste des chemins créés."""
    os.makedirs(dest_dir, exist_ok=True)
    msg, _ = first or ch.recv()
    if msg.get("t") == "error":
        raise OSError(msg.get("msg"))
    if msg.get("t") != "begin":
        raise ValueError("flux de fichiers invalide")
    total = msg.get("total", 0)
    mapping = {}
    tops = []
    got = 0
    f = None
    cur = None
    try:
        while True:
            msg, data = ch.recv()
            t = msg.get("t")
            if t == "done":
                return tops
            if t == "error":
                raise OSError(msg.get("msg"))
            if t in ("dir", "file"):
                parts = _safe_parts(msg["rel"])
                if parts[0] not in mapping:
                    mapping[parts[0]] = _unique(dest_dir, parts[0])
                    tops.append(os.path.join(dest_dir, mapping[parts[0]]))
                parts[0] = mapping[parts[0]]
                target = os.path.join(dest_dir, *parts)
                if t == "dir":
                    os.makedirs(target, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    cur = (target, msg.get("mtime"))
                    f = open(target + ".part", "wb")
            elif t == "data" and f:
                f.write(data)
                got += len(data)
                if progress:
                    progress(got, total)
            elif t == "end" and f:
                f.close()
                f = None
                target, mtime = cur
                if os.path.exists(target):
                    os.remove(target)
                os.replace(target + ".part", target)
                if mtime:
                    try:
                        os.utime(target, (mtime, mtime))
                    except OSError:
                        pass
    finally:
        if f:
            f.close()
            try:
                os.remove(cur[0] + ".part")
            except OSError:
                pass
