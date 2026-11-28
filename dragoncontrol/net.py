# DragonControl | créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari | licence MIT (voir LICENSE)
"""Transport chiffré : défi-réponse HMAC mutuel sur clé pré-partagée,
clés de session HKDF par direction, trames AES-256-GCM."""
import hashlib
import hmac
import json
import os
import queue
import socket
import struct
import threading
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import config

MAGIC = b"DRAGON1\n"
MAX_FRAME = 64 * 1024 * 1024
PROTO_VERSION = 1


class AuthError(Exception):
    pass


class Closed(Exception):
    pass


class Refused(OSError):
    """Le PC pair (authentifié) refuse l'action : option désactivée chez lui."""


def _recvall(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise Closed("connexion fermée")
        buf += chunk
    return bytes(buf)


def tune(sock):
    """Réglages posés sur chaque socket : un pair qui disparaît sans FIN ni RST
    (Wi-Fi coupé, mise en veille, câble) est détecté en ~8 s par le keepalive
    TCP au lieu de jamais, et un envoi ne peut pas rester bloqué indéfiniment."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 4)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 1)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 4)
    except (OSError, AttributeError):
        try:
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 4000, 1000))
        except (OSError, AttributeError, ValueError):
            pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("<L", 15000))
    except OSError:
        pass


def _hkdf(key, salt, info):
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=info).derive(key)


def _mac(key, label, transcript):
    return hmac.new(key, b"DragonControl-v1 " + label + transcript, hashlib.sha256).digest()


def _lp(b):
    return struct.pack(">H", len(b)) + b


def _read_lp(sock, limit=128):
    n, = struct.unpack(">H", _recvall(sock, 2))
    if n > limit:
        raise AuthError("champ trop long")
    return _recvall(sock, n)


def _pub_bytes(priv):
    return priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def _derive(psk, dh, transcript):
    """Clés dérivées de la clé partagée ET du secret X25519 éphémère
    (confidentialité persistante), liées à toute la transcription."""
    ikm = psk + dh
    salt = hashlib.sha256(transcript).digest()
    return (_hkdf(ikm, salt, b"auth"), _hkdf(ikm, salt, b"c2s"), _hkdf(ikm, salt, b"s2c"))


class Channel:
    def __init__(self, sock, k_send, k_recv, peer_addr=None):
        self.sock = sock
        self._enc = AESGCM(k_send)
        self._dec = AESGCM(k_recv)
        self._ns = 0
        self._nr = 0
        self._lock = threading.Lock()
        self.peer_addr = peer_addr
        self.peer_name = None
        self.closed = False

    def send(self, msg, data=b""):
        head = json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode()
        plain = struct.pack(">I", len(head)) + head + data
        with self._lock:
            if self.closed:
                raise Closed("canal fermé")
            nonce = struct.pack(">4xQ", self._ns)
            self._ns += 1
            ct = self._enc.encrypt(nonce, plain, None)
            try:
                self.sock.sendall(struct.pack(">I", len(ct)) + ct)
            except OSError as e:
                self.closed = True
                raise Closed(str(e))

    def recv(self):
        try:
            n, = struct.unpack(">I", _recvall(self.sock, 4))
            if n > MAX_FRAME:
                raise Closed("trame trop grande")
            ct = _recvall(self.sock, n)
        except OSError as e:
            self.closed = True
            raise Closed(str(e))
        nonce = struct.pack(">4xQ", self._nr)
        self._nr += 1
        plain = self._dec.decrypt(nonce, ct, None)  # lève InvalidTag si altéré
        hl, = struct.unpack(">I", plain[:4])
        return json.loads(plain[4:4 + hl]), plain[4 + hl:]

    def close(self):
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


# Poignée de main (initiateur C, répondeur S, clé partagée K) :
#   C -> S : MAGIC | nC | eC | nomC
#   S -> C : nS | eS | nomS | HMAC(Ka, "resp" | T)
#   C -> S : HMAC(Ka, "init" | T)
# T = transcription complète, (Ka, Kc2s, Ks2c) = HKDF(K | X25519(eC, eS), H(T)).
# Étiquettes de rôle + identités + nonces + clés éphémères dans T : une réponse
# n'est valable ni dans l'autre sens, ni sur une autre connexion ; un nom
# identique des deux côtés (réflexion vers soi-même) est refusé.

def client_handshake(sock, key, my_name):
    nc = os.urandom(32)
    ec = X25519PrivateKey.generate()
    m1 = MAGIC + nc + _pub_bytes(ec) + _lp(my_name.encode())
    sock.sendall(m1)
    ns = _recvall(sock, 32)
    es_pub = _recvall(sock, 32)
    srv_name = _read_lp(sock)
    m2 = ns + es_pub + _lp(srv_name)
    smac = _recvall(sock, 32)
    if srv_name.decode(errors="replace").lower() == my_name.lower():
        raise AuthError("réflexion détectée (le pair porte le même nom que ce PC)")
    dh = ec.exchange(X25519PublicKey.from_public_bytes(es_pub))
    ka, k_c2s, k_s2c = _derive(key, dh, m1 + m2)
    if not hmac.compare_digest(smac, _mac(ka, b"resp", m1 + m2)):
        raise AuthError("le PC distant n'est pas associé à celui-ci (refais l'association)")
    sock.sendall(_mac(ka, b"init", m1 + m2 + smac))
    ch = Channel(sock, k_c2s, k_s2c)
    ch.peer_name = srv_name.decode(errors="replace")
    return ch


def server_handshake(sock, key, my_name, magic=None):
    magic = magic or _recvall(sock, len(MAGIC))
    if magic != MAGIC:
        raise AuthError("protocole inconnu")
    nc = _recvall(sock, 32)
    ec_pub = _recvall(sock, 32)
    cli_name = _read_lp(sock)
    m1 = magic + nc + ec_pub + _lp(cli_name)
    if cli_name.decode(errors="replace").lower() == my_name.lower():
        raise AuthError("réflexion détectée (le pair porte le même nom que ce PC)")
    ns = os.urandom(32)
    es = X25519PrivateKey.generate()
    m2 = ns + _pub_bytes(es) + _lp(my_name.encode())
    dh = es.exchange(X25519PublicKey.from_public_bytes(ec_pub))
    ka, k_c2s, k_s2c = _derive(key, dh, m1 + m2)
    smac = _mac(ka, b"resp", m1 + m2)
    sock.sendall(m2 + smac)
    cmac = _recvall(sock, 32)
    if not hmac.compare_digest(cmac, _mac(ka, b"init", m1 + m2 + smac)):
        raise AuthError("clé invalide")
    ch = Channel(sock, k_s2c, k_c2s)
    ch.peer_name = cli_name.decode(errors="replace")
    return ch


# ------------------------------------------------------------ association
# Association en un clic, sans code à taper, avec ENGAGEMENT (comparaison
# numérique façon Bluetooth/ZRTP) :
#   C -> S : PAIR_MAGIC | H(eC | nC) | nomC          (engagement de l'initiateur)
#   S -> C : eS | nS | nomS
#   C -> S : eC | nC                                 (révélation, vérifiée par S)
#   code = 4 chiffres dérivés de DH + transcription complète, affiché des deux côtés
#   S -> C : accepté(1) | HMAC(k, "accept" | T)      (après le clic « Accepter »)
#   C -> S : HMAC(k, "confirm" | T)
# Un intermédiaire doit fixer sa clé côté C avant de connaître eC, et côté S
# s'engager avant de connaître eS : il ne peut pas chercher un code identique,
# sa chance est 1/10 000 par tentative. Le secret vient de X25519, il ne circule jamais.

PAIR_MAGIC = b"DRGPAIR\n"
assert len(PAIR_MAGIC) == len(MAGIC)


def _pair_material(priv, peer_pub, transcript):
    dh = priv.exchange(X25519PublicKey.from_public_bytes(peer_pub))
    salt = hashlib.sha256(transcript).digest()
    k = _hkdf(dh, salt, b"pair-mac")
    secret = _hkdf(dh, salt, b"pair-secret")
    sas = int.from_bytes(hashlib.sha256(b"sas" + salt + dh).digest()[:4], "big") % 10000
    return k, secret, f"{sas:04d}"


def pair_request(addr, port, my_name, on_code=None, confirm=None, timeout=90):
    """Demande l'association au PC `addr`. Renvoie (secret, nom_du_pair).
    on_code(code, nom) affiche le code ; confirm() -> bool attend que
    l'utilisateur confirme ICI que l'autre PC affiche le même code (les deux
    côtés valident, sinon rien n'est enregistré)."""
    sock = socket.create_connection((addr, port), timeout=5)
    try:
        sock.settimeout(timeout)
        ec = X25519PrivateKey.generate()
        ec_pub = _pub_bytes(ec)
        nc = os.urandom(32)
        commit = hashlib.sha256(b"commit" + ec_pub + nc).digest()
        m1 = PAIR_MAGIC + commit + _lp(my_name.encode())
        sock.sendall(m1)
        es_pub = _recvall(sock, 32)
        ns = _recvall(sock, 32)
        peer = _read_lp(sock)
        if peer.decode(errors="replace").lower() == my_name.lower():
            raise AuthError("réflexion détectée (le pair porte le même nom que ce PC)")
        m2 = es_pub + ns + _lp(peer)
        m3 = ec_pub + nc
        sock.sendall(m3)
        k, secret, sas = _pair_material(ec, es_pub, m1 + m2 + m3)
        if on_code:
            on_code(sas, peer.decode(errors="replace"))
        verdict = _recvall(sock, 1)
        mac = _recvall(sock, 32)
        if verdict != b"\x01":
            raise AuthError("association refusée sur l'autre PC")
        t = m1 + m2 + m3 + verdict
        if not hmac.compare_digest(mac, _mac(k, b"accept", t)):
            raise AuthError("réponse d'association invalide")
        if confirm and not confirm():
            raise AuthError("association annulée sur ce PC (codes différents ou pas de confirmation)")
        sock.sendall(_mac(k, b"confirm", t + mac))
        return secret, peer.decode(errors="replace")
    finally:
        sock.close()


def pair_respond(sock, my_name, ask_user):
    """Côté serveur : ask_user(nom, code) -> bool (bloquant, clic de l'utilisateur)."""
    commit = _recvall(sock, 32)
    peer = _read_lp(sock)
    if peer.decode(errors="replace").lower() == my_name.lower():
        raise AuthError("réflexion détectée (le pair porte le même nom que ce PC)")
    m1 = PAIR_MAGIC + commit + _lp(peer)
    es = X25519PrivateKey.generate()
    ns = os.urandom(32)
    m2 = _pub_bytes(es) + ns + _lp(my_name.encode())
    sock.sendall(m2)
    ec_pub = _recvall(sock, 32)
    nc = _recvall(sock, 32)
    if not hmac.compare_digest(commit, hashlib.sha256(b"commit" + ec_pub + nc).digest()):
        raise AuthError("engagement d'association invalide")
    m3 = ec_pub + nc
    k, secret, sas = _pair_material(es, ec_pub, m1 + m2 + m3)
    ok = bool(ask_user(peer.decode(errors="replace"), sas))
    verdict = b"\x01" if ok else b"\x00"
    t = m1 + m2 + m3 + verdict
    mac = _mac(k, b"accept", t)
    sock.sendall(verdict + mac)
    if not ok:
        return None
    conf = _recvall(sock, 32)
    if not hmac.compare_digest(conf, _mac(k, b"confirm", t + mac)):
        raise AuthError("confirmation d'association invalide")
    return secret, peer.decode(errors="replace")


CONNECT_STAGGER = 0.3   # délai avant d'essayer aussi l'adresse suivante
CONNECT_TIMEOUT_MAX = 6.0


def _first_connection(addrs, port, timeout):
    """Ouvre une connexion TCP vers la première adresse qui répond. Les adresses
    sont essayées dans l'ordre, chacune 0,3 s après la précédente, sans attendre
    son échec : une adresse morte (adresse du Wi-Fi de la maison quand on est
    dehors, ancien bail DHCP) ne retarde plus les suivantes de plusieurs
    secondes. Renvoie (adresse, socket, erreurs) ; OSError si aucune ne répond."""
    results = queue.Queue()
    won = threading.Event()
    lock = threading.Lock()

    def attempt(i, addr):
        if i and won.wait(i * CONNECT_STAGGER):
            results.put((addr, None, None))
            return
        try:
            s = socket.create_connection((addr, port), timeout=timeout)
        except OSError as e:
            results.put((addr, None, e))
            return
        with lock:
            first = not won.is_set()
            won.set()
        if first:
            results.put((addr, s, None))
        else:
            s.close()
            results.put((addr, None, None))

    for i, addr in enumerate(addrs):
        threading.Thread(target=attempt, args=(i, addr), daemon=True).start()
    errors = []
    for _ in addrs:
        addr, s, err = results.get()
        if s is not None:
            return addr, s, errors
        if err is not None:
            errors.append(f"{addr}: {err}")
    raise OSError(" ; ".join(errors) or "aucune adresse ne répond")


def connect(role, cfg=None, addrs=None, timeout=4.0, **params):
    """Ouvre un canal authentifié vers le PC pair. Renvoie (channel, welcome).
    `timeout` est le délai de connexion TCP par adresse (borné à 6 s)."""
    cfg = cfg or config.load()
    if not cfg.get("pair_code"):
        raise AuthError("ce PC n'est associé à aucun autre (ouvre DragonControl et clique « Associer »).")
    key = config.key_from_code(cfg["pair_code"])
    addrs = list(addrs or config.peer_addrs(cfg))
    if not addrs:
        raise OSError("adresse du PC pair inconnue")
    port = cfg.get("port", config.DEFAULT_PORT)
    try:
        timeout = min(float(timeout), CONNECT_TIMEOUT_MAX) if timeout else 4.0
    except (TypeError, ValueError):
        timeout = 4.0
    errors = []
    auth_failed = False
    remaining = addrs
    while remaining:
        try:
            addr, sock, errs = _first_connection(remaining, port, timeout)
        except OSError as e:
            errors.append(str(e))
            break
        errors += errs
        # si la poignée de main échoue sur cette adresse, on retente les autres
        remaining = [a for a in remaining if a != addr]
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            tune(sock)
            sock.settimeout(10)
            ch = client_handshake(sock, key, cfg["name"])
            ch.peer_addr = addr
            ch.send({"t": "hello", "role": role, "name": cfg["name"], "v": PROTO_VERSION,
                     "addrs": config.advertised_addrs(cfg), **params})
            welcome, _ = ch.recv()
            if welcome.get("t") == "error":
                ch.close()
                refused = welcome.get("msg", "refusé")
                raise Refused(refused)
            sock.settimeout(None)
            return ch, welcome
        except Refused:
            raise  # refus authentifié du vrai pair : inutile d'essayer ailleurs
        except AuthError as e:
            # une adresse qui ne s'authentifie pas (usurpation, ancien bail
            # DHCP...) ne doit pas empêcher d'essayer les suivantes
            sock.close()
            errors.append(f"{addr}: {e}")
            auth_failed = True
        except Exception as e:
            sock.close()
            errors.append(f"{addr}: {e}")
    if auth_failed:
        raise AuthError("connexion impossible : " + " ; ".join(errors))
    raise OSError("connexion impossible : " + " ; ".join(errors))


class Server:
    """Écoute sur les IP autorisées et route chaque canal vers un handler par rôle."""

    def __init__(self, handlers, log=print, on_hello=None, authorize=None, on_pair=None):
        self.handlers = handlers
        self.log = log
        self.on_hello = on_hello
        self.authorize = authorize  # (role, hello) -> message d'erreur ou None
        self.on_pair = on_pair      # (sock, ip) -> None : demande d'association
        self._pairing = threading.Lock()
        self._listeners = {}
        self._fails = {}
        self._stop = threading.Event()
        self.bound = []

    def start(self):
        threading.Thread(target=self._supervise, daemon=True).start()

    def stop(self):
        self._stop.set()
        for s in list(self._listeners.values()):
            s.close()

    def _supervise(self):
        while not self._stop.is_set():
            cfg = config.load()
            want = set(config.listen_ips(cfg))
            port = cfg.get("port", config.DEFAULT_PORT)
            for ip in list(self._listeners):
                if ip not in want:
                    self._listeners.pop(ip).close()
            for ip in want - set(self._listeners):
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                    s.bind((ip, port))
                    s.listen(16)
                    self._listeners[ip] = s
                    threading.Thread(target=self._accept, args=(s,), daemon=True).start()
                    self.log(f"En écoute sur {ip}:{port}")
                except OSError as e:
                    self.log(f"Écoute impossible sur {ip}:{port} : {e}")
            self.bound = sorted(self._listeners)
            self._stop.wait(15)

    def _accept(self, s):
        while not self._stop.is_set():
            try:
                conn, addr = s.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn, addr), daemon=True).start()

    def _blocked(self, ip):
        now = time.time()
        fails = [t for t in self._fails.get(ip, []) if now - t < 60]
        self._fails[ip] = fails
        return len(fails) >= 5

    def _serve(self, conn, addr):
        ip = addr[0]
        if self._blocked(ip):
            conn.close()
            return
        cfg = config.load()
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            tune(conn)
            conn.settimeout(10)
            magic = _recvall(conn, len(MAGIC))
            if magic == PAIR_MAGIC and self.on_pair:
                if not self._pairing.acquire(blocking=False):
                    raise AuthError("association déjà en cours")
                try:
                    conn.settimeout(90)
                    self.on_pair(conn, ip)
                finally:
                    self._pairing.release()
                    conn.close()
                return
            if not cfg.get("pair_code"):
                raise AuthError("ce PC n'est encore associé à aucun autre")
            ch = server_handshake(conn, config.key_from_code(cfg["pair_code"]), cfg["name"], magic)
            ch.peer_addr = ip
            hello, _ = ch.recv()
        except Exception as e:
            self._fails.setdefault(ip, []).append(time.time())
            self.log(f"Connexion refusée depuis {ip} : {e}")
            conn.close()
            return
        role = hello.get("role")
        handler = self.handlers.get(role)
        if not handler:
            ch.send({"t": "error", "msg": f"rôle inconnu : {role}"})
            ch.close()
            return
        denied = self.authorize(role, hello) if self.authorize else None
        if denied:
            ch.send({"t": "error", "msg": denied})
            ch.close()
            return
        if self.on_hello:
            try:
                self.on_hello(hello, ip)
            except Exception:
                pass
        ch.send({"t": "welcome", "name": cfg["name"], "v": PROTO_VERSION})
        conn.settimeout(None)
        try:
            handler(ch, hello)
        except Exception as e:
            if not isinstance(e, Closed):
                self.log(f"Erreur ({role}) : {e}")
        finally:
            ch.close()
