# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Découverte des PC DragonControl sur le réseau local (annonces UDP).
Les annonces ne contiennent aucun secret : nom, port et identifiant public
d'association (pour retrouver son pair même si son IP DHCP change)."""
import ipaddress
import json
import socket
import threading
import time

from . import config

TAG = "DragonControl"


class Discovery:
    def __init__(self, on_seen=None):
        self.on_seen = on_seen
        self.seen = {}  # nom -> dict(ip, port, pid, t)
        self._socks = {}
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self._stop.set()

    def peers(self, max_age=12):
        now = time.time()
        return {n: d for n, d in self.seen.items() if now - d["t"] < max_age}

    def _loop(self):
        while not self._stop.is_set():
            cfg = config.load()
            port = cfg.get("port", config.DEFAULT_PORT)
            ips = [ip for ip in config.listen_ips(cfg)
                   if ipaddress.ip_address(ip) not in config.TAILSCALE_NET]
            for ip in list(self._socks):
                if ip not in ips:
                    self._socks.pop(ip).close()
            for ip in ips:
                if ip not in self._socks:
                    try:
                        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        s.bind((ip, port))
                        self._socks[ip] = s
                        threading.Thread(target=self._recv, args=(s, ip), daemon=True).start()
                    except OSError:
                        continue
            packet = json.dumps({"dc": TAG, "v": 1, "name": cfg["name"], "port": port,
                                 "pid": config.pair_id(cfg)}).encode()
            for ip, s in list(self._socks.items()):
                bcast = str(ipaddress.ip_network(f"{ip}/24", strict=False).broadcast_address)
                for dst in (bcast, "255.255.255.255"):
                    try:
                        s.sendto(packet, (dst, port))
                    except OSError:
                        pass
            self._stop.wait(4)

    def _recv(self, s, my_ip):
        me = config.load()["name"].lower()
        while not self._stop.is_set():
            try:
                data, (ip, _) = s.recvfrom(2048)
                msg = json.loads(data)
            except OSError:
                return
            except ValueError:
                continue
            if msg.get("dc") != TAG or not isinstance(msg.get("name"), str):
                continue
            name = msg["name"][:64]
            if name.lower() == me or ip == my_ip:
                continue
            info = {"ip": ip, "port": int(msg.get("port", config.DEFAULT_PORT)),
                    "pid": msg.get("pid"), "t": time.time()}
            self.seen[name] = info
            if self.on_seen:
                try:
                    self.on_seen(name, info)
                except Exception:
                    pass
