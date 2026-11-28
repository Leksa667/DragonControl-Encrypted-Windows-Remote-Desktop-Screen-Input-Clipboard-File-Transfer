# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Configuration persistante (%APPDATA%\\DragonControl\\config.json)."""
import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import ipaddress
import json
import os
import secrets
import socket
import threading

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "DragonControl")
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
DEFAULT_PORT = 47800
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")

_lock = threading.RLock()

DEFAULTS = {
    "name": socket.gethostname(),
    "port": DEFAULT_PORT,
    "pair_code": None,          # code d'appairage (secret partagé)
    "peer": {"name": None, "addrs": []},
    "home_subnets": [],         # sous-réseaux LAN sur lesquels on accepte d'écouter
    "listen": "auto",           # "auto" ou liste d'IP
    "received_dir": os.path.join(os.path.expanduser("~"), "Desktop", "DragonControl Reçus"),
    "clipboard_sync": True,
    "clip_files_max_mb": 500,
    "allow_exec": True,         # autoriser le pair à lancer des commandes ici
    "allow_control": True,      # autoriser le pair à voir l'écran / piloter souris-clavier
    "allow_files": True,        # autoriser le pair à envoyer / lire des fichiers
}
LOG_PATH = os.path.join(APP_DIR, "dragoncontrol.log")
EXEC_LOG_PATH = os.path.join(APP_DIR, "commandes.log")


# ------------------------------------------------- DPAPI (clé au repos)

class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ENTROPY = b"DragonControl pair code v1"


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(data, protect):
    inp, _b1 = _blob(data)
    ent, _b2 = _blob(_ENTROPY)
    out = _BLOB()
    fn = _crypt32.CryptProtectData if protect else _crypt32.CryptUnprotectData
    args = (ctypes.byref(inp), None, ctypes.byref(ent), None, None, 0x01, ctypes.byref(out))
    if protect:
        args = (ctypes.byref(inp), "DragonControl", ctypes.byref(ent), None, None, 0x01, ctypes.byref(out))
    if not fn(*args):
        raise OSError(ctypes.get_last_error(), "DPAPI")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


def protect(text):
    return base64.b64encode(_dpapi(text.encode(), True)).decode()


def unprotect(b64):
    return _dpapi(base64.b64decode(b64), False).decode()


def load():
    """Config en mémoire ; le code d'appairage est déchiffré (DPAPI, lié à la
    session Windows de l'utilisateur) dans cfg['pair_code'], jamais écrit en clair."""
    with _lock:
        cfg = json.loads(json.dumps(DEFAULTS))
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except FileNotFoundError:
            pass
        sealed = cfg.pop("pair_code_dpapi", None)
        cfg["pair_code"] = None
        if sealed:
            try:
                cfg["pair_code"] = unprotect(sealed)
            except OSError:
                cfg["pair_code"] = None
        return cfg


def save(cfg):
    with _lock:
        os.makedirs(APP_DIR, exist_ok=True)
        data = dict(cfg)
        code = data.pop("pair_code", None)
        if code:
            data["pair_code_dpapi"] = protect(code)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_PATH)


def update(**changes):
    with _lock:
        cfg = load()
        cfg.update(changes)
        save(cfg)
        return cfg

# ------------------------------------------------------------ appairage

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O/1/I


def new_pair_code():
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(32))  # 160 bits
    return "-".join(raw[i:i + 4] for i in range(0, 32, 4))


def normalize_code(code):
    c = "".join(ch for ch in code.upper() if ch.isalnum())
    if len(c) != 32 or any(ch not in _ALPHABET for ch in c):
        raise ValueError("Le code doit contenir 32 caractères (lettres et chiffres).")
    return "-".join(c[i:i + 4] for i in range(0, 32, 4))


def key_from_code(code):
    return hashlib.sha256(b"DragonControl-v1:" + normalize_code(code).encode()).digest()

# --------------------------------------------------------------- réseau

def route_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def all_ipv4():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    r = route_ip()
    if r:
        ips.add(r)
    return ips


def subnet_of(ip, prefix=24):
    return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))


def listen_ips(cfg):
    """IP sur lesquelles écouter : l'IP LAN de la route par défaut (si elle est
    dans le réseau de la maison, mémorisé à l'association) et l'IP Tailscale.
    Jamais 0.0.0.0."""
    if cfg.get("listen") not in (None, "auto"):
        return sorted(cfg["listen"])
    out = set()
    home = [ipaddress.ip_network(n) for n in cfg.get("home_subnets") or []]
    for ip in all_ipv4():
        if ipaddress.ip_address(ip) in TAILSCALE_NET:
            out.add(ip)
    r = route_ip()
    if r:
        a = ipaddress.ip_address(r)
        if a.is_private and a not in TAILSCALE_NET and (not home or any(a in n for n in home)):
            out.add(r)
    return sorted(out)


def code_from_secret(secret):
    """Transforme un secret binaire (issu de l'association) en code interne."""
    n = int.from_bytes(hashlib.sha256(secret).digest()[:20], "big")
    chars = []
    for _ in range(32):
        n, r = divmod(n, 32)
        chars.append(_ALPHABET[r])
    raw = "".join(chars)
    return "-".join(raw[i:i + 4] for i in range(0, 32, 4))


def pair_id(cfg):
    """Identifiant public de l'association (ne révèle pas la clé)."""
    if not cfg.get("pair_code"):
        return None
    return hashlib.sha256(b"id:" + key_from_code(cfg["pair_code"])).hexdigest()[:16]


def advertised_addrs(cfg):
    return listen_ips(cfg)


def peer_addrs(cfg):
    """Adresses à essayer pour joindre le pair, dans l'ordre. La première
    enregistrée est la dernière qui a réellement fonctionné (Host._remember_peer
    la place en tête) : elle reste en tête, pour ne pas attendre l'adresse du
    Wi-Fi de la maison quand on est dehors, ni l'inverse. Les autres suivent :
    réseau local, Tailscale, puis le nom d'hôte."""
    addrs = list(dict.fromkeys(cfg.get("peer", {}).get("addrs") or []))
    rest = addrs[1:]
    name = cfg.get("peer", {}).get("name")
    if name and name not in addrs:
        rest.append(name)  # nom d'hôte (MagicDNS Tailscale / NetBIOS)

    def rank(a):
        try:
            return 1 if ipaddress.ip_address(a) in TAILSCALE_NET else 0
        except ValueError:
            return 2
    return addrs[:1] + sorted(rest, key=rank)
