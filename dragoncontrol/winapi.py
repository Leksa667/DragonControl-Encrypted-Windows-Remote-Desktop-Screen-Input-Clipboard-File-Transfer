# DragonControl — créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari — licence MIT (voir LICENSE)
"""Appels Win32 via ctypes : DPI, injection souris/clavier, presse-papiers,
hook clavier bas niveau et glisser-déposer de fichiers."""
import ctypes
import ctypes.wintypes as wt
import io
import struct
import threading
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
DRAGON_TAG = 0x504F4E54  # marque nos propres entrées injectées

# --------------------------------------------------------------------- DPI

def set_dpi_aware():
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

# ------------------------------------------------------------------- Input

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTU(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTU)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

_BUTTONS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

EXTENDED_VK = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E,
               0x5B, 0x5C, 0x5D, 0x6F, 0x90, 0xA3, 0xA5}


def _send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _mouse(flags, dx=0, dy=0, data=0):
    inp = INPUT(type=0)
    inp.u.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, DRAGON_TAG)
    return inp


def mouse_move(x, y):
    """Déplace le curseur en coordonnées physiques du bureau virtuel."""
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    dx = int(round((x - vx) * 65535 / max(1, vw - 1)))
    dy = int(round((y - vy) * 65535 / max(1, vh - 1)))
    _send(_mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, dx, dy))


def mouse_button(button, down):
    flags = _BUTTONS.get(button)
    if flags:
        _send(_mouse(flags[0] if down else flags[1]))


def mouse_wheel(delta, horizontal=False):
    _send(_mouse(MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL, data=int(delta)))


def key_event(vk, scan=0, ext=None, up=False):
    if not scan:
        scan = user32.MapVirtualKeyW(vk, 0)
    if ext is None:
        ext = vk in EXTENDED_VK
    flags = (KEYEVENTF_EXTENDEDKEY if ext else 0) | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=1)
    inp.u.ki = KEYBDINPUT(vk, scan, flags, 0, DRAGON_TAG)
    _send(inp)


def type_text(text):
    text = text.replace("\r\n", "\n")
    for ch in text:
        if ch == "\n":
            key_event(0x0D)
            key_event(0x0D, up=True)
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            code = struct.unpack("<H", units[i:i + 2])[0]
            down = INPUT(type=1)
            down.u.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, DRAGON_TAG)
            upi = INPUT(type=1)
            upi.u.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, DRAGON_TAG)
            _send(down, upi)


KEY_NAMES = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09,
    "backspace": 0x08, "space": 0x20, "delete": 0x2E, "del": 0x2E, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "capslock": 0x14, "menu": 0x5D,
    "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD,
}
for _i in range(1, 25):
    KEY_NAMES[f"f{_i}"] = 0x6F + _i


def key_combo(combo):
    """Appuie sur une combinaison du type 'ctrl+shift+esc'."""
    vks = []
    for part in combo.lower().split("+"):
        part = part.strip()
        if part in KEY_NAMES:
            vks.append(KEY_NAMES[part])
        elif len(part) == 1:
            r = user32.VkKeyScanW(ord(part))
            if r == -1 or r == 0xFFFF:
                raise ValueError(f"touche inconnue : {part}")
            vks.append(r & 0xFF)
        else:
            raise ValueError(f"touche inconnue : {part}")
    for vk in vks:
        key_event(vk)
        time.sleep(0.01)
    for vk in reversed(vks):
        key_event(vk, up=True)
        time.sleep(0.01)


user32.VkKeyScanW.argtypes = [wt.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


def cursor_pos():
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y

# ------------------------------------------- Injection bloquée par Windows

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
                                         ctypes.POINTER(wt.DWORD)]
advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wt.DWORD]
advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wt.DWORD)
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.OpenInputDesktop.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
user32.OpenInputDesktop.restype = ctypes.c_void_p
user32.CloseDesktop.argtypes = [ctypes.c_void_p]
user32.GetUserObjectInformationW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
                                             ctypes.POINTER(wt.DWORD)]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

_own_il = None


def _token_integrity(hproc):
    """Niveau d'intégrité du processus (0x2000 moyen, 0x3000 élevé, 0x4000 système)."""
    tok = wt.HANDLE()
    if not advapi32.OpenProcessToken(hproc, 0x0008, ctypes.byref(tok)):  # TOKEN_QUERY
        return None
    try:
        size = wt.DWORD(0)
        advapi32.GetTokenInformation(tok, 25, None, 0, ctypes.byref(size))  # TokenIntegrityLevel
        buf = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(tok, 25, buf, size, ctypes.byref(size)):
            return None
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        count = advapi32.GetSidSubAuthorityCount(sid)[0]
        return int(advapi32.GetSidSubAuthority(sid, count - 1)[0])
    finally:
        kernel32.CloseHandle(tok)


def own_integrity():
    global _own_il
    if _own_il is None:
        _own_il = _token_integrity(kernel32.GetCurrentProcess()) or 0x2000
    return _own_il


def input_block_reason():
    """None si ce processus peut injecter souris et clavier maintenant, sinon :
    'secure' — écran de verrouillage ou fenêtre UAC (bureau sécurisé) ;
    'admin'  — la fenêtre au premier plan appartient à un programme plus élevé
               que nous : Windows (UIPI) rejette alors TOUTES les entrées
               injectées, déplacement de souris compris, sans erreur."""
    hdesk = user32.OpenInputDesktop(0, False, 0x0001)  # DESKTOP_READOBJECTS
    if not hdesk:
        return "secure"
    try:
        name = ctypes.create_unicode_buffer(64)
        needed = wt.DWORD(0)
        if user32.GetUserObjectInformationW(hdesk, 2, name, ctypes.sizeof(name), ctypes.byref(needed)):
            if name.value.lower() != "default":
                return "secure"
    finally:
        user32.CloseDesktop(hdesk)
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return "admin" if ctypes.get_last_error() == 5 else None
    try:
        il = _token_integrity(h)
    finally:
        kernel32.CloseHandle(h)
    return "admin" if il is not None and il > own_integrity() else None


user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.ChangeWindowMessageFilterEx.argtypes = [wt.HWND, wt.UINT, wt.DWORD, ctypes.c_void_p]
user32.ChangeWindowMessageFilterEx.restype = wt.BOOL


def dismiss_blocking_window(max_windows=4):
    """Réduit la ou les fenêtres administrateur qui sont au premier plan, pour
    que Windows accepte de nouveau la souris et le clavier injectés. C'est la
    seule action qu'un programme non élevé peut encore faire sur elles (mesuré :
    SetForegroundWindow, SwitchToThisWindow et ShowWindowAsync sont refusés,
    WM_SYSCOMMAND/SC_MINIMIZE passe). Renvoie True si plus rien ne bloque."""
    for _ in range(max_windows):
        if input_block_reason() != "admin":
            break
        hwnd = user32.GetForegroundWindow()
        if user32.IsIconic(hwnd):
            # Piège vu après une fenêtre UAC : la fenêtre élevée est DÉJÀ réduite
            # mais reste « au premier plan », et tout est bloqué sans rien à
            # l'écran. La réduire encore ne change rien : il faut la restaurer
            # d'abord pour que sa réduction rende la main à une autre fenêtre.
            user32.PostMessageW(hwnd, 0x0112, 0xF120, 0)  # SC_RESTORE
            time.sleep(0.4)
        user32.PostMessageW(hwnd, 0x0112, 0xF020, 0)      # SC_MINIMIZE
        for _ in range(10):
            time.sleep(0.1)
            if input_block_reason() != "admin":
                break
    return input_block_reason() is None


_STICKY_KEYS = (0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)


def release_stuck_inputs():
    """Relâche les modificateurs et boutons de souris vus enfoncés. Sert au
    démarrage : si l'hôte a été tué pendant qu'une entrée injectée était
    maintenue, elle resterait enfoncée pour tout le PC. Renvoie le nombre relâché."""
    n = 0
    for vk in _STICKY_KEYS:
        if user32.GetAsyncKeyState(vk) & 0x8000:
            key_event(vk, up=True)
            n += 1
    for name, vk in (("left", 0x01), ("right", 0x02), ("middle", 0x04)):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            mouse_button(name, False)
            n += 1
    return n

# --------------------------------------------------------------- Clipboard

CF_DIB = 8
CF_UNICODETEXT = 13
CF_HDROP = 15
GMEM_MOVEABLE = 0x0002

user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]
user32.SetClipboardData.restype = ctypes.c_void_p
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.restype = wt.BOOL
user32.GetClipboardSequenceNumber.restype = wt.DWORD
user32.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wt.UINT
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = ctypes.c_void_p
shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wt.UINT, wt.LPWSTR, wt.UINT]
shell32.DragQueryFileW.restype = wt.UINT
shell32.DragFinish.argtypes = [ctypes.c_void_p]
shell32.DragAcceptFiles.argtypes = [wt.HWND, wt.BOOL]

_clip_lock = threading.Lock()


def clipboard_seq():
    return user32.GetClipboardSequenceNumber()


def _open_clipboard():
    for _ in range(25):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def _query_drop(hdrop):
    n = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
    files = []
    for i in range(n):
        ln = shell32.DragQueryFileW(hdrop, i, None, 0)
        buf = ctypes.create_unicode_buffer(ln + 1)
        shell32.DragQueryFileW(hdrop, i, buf, ln + 1)
        files.append(buf.value)
    return files


def clipboard_read():
    """Renvoie ('text', str) | ('image', png) | ('files', [chemins]) | None."""
    with _clip_lock:
        if not _open_clipboard():
            return None
        try:
            if user32.IsClipboardFormatAvailable(CF_HDROP):
                h = user32.GetClipboardData(CF_HDROP)
                if h:
                    return ("files", _query_drop(h))
            if user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                h = user32.GetClipboardData(CF_UNICODETEXT)
                if h:
                    p = kernel32.GlobalLock(h)
                    try:
                        return ("text", ctypes.wstring_at(p))
                    finally:
                        kernel32.GlobalUnlock(h)
            if user32.IsClipboardFormatAvailable(CF_DIB):
                h = user32.GetClipboardData(CF_DIB)
                if h:
                    p = kernel32.GlobalLock(h)
                    try:
                        dib = ctypes.string_at(p, kernel32.GlobalSize(h))
                    finally:
                        kernel32.GlobalUnlock(h)
                    return ("dib", dib)
        finally:
            user32.CloseClipboard()
    return None


def dib_to_png(dib):
    from PIL import Image
    bi_size, = struct.unpack_from("<I", dib, 0)
    bitcount, = struct.unpack_from("<H", dib, 14)
    compression, = struct.unpack_from("<I", dib, 16)
    clr_used, = struct.unpack_from("<I", dib, 32)
    offset = 14 + bi_size
    if compression == 3 and bi_size == 40:
        offset += 12
    if bitcount <= 8:
        offset += (clr_used or (1 << bitcount)) * 4
    else:
        offset += clr_used * 4
    bmp = b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, offset) + dib
    img = Image.open(io.BytesIO(bmp))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _global_from_bytes(data):
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        raise MemoryError("GlobalAlloc")
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    return h


def clipboard_write(kind, payload):
    """kind : 'text' (str), 'image' (png bytes), 'files' (liste de chemins)."""
    blobs = []
    if kind == "text":
        blobs.append((CF_UNICODETEXT, payload.encode("utf-16-le") + b"\0\0"))
    elif kind == "image":
        from PIL import Image
        img = Image.open(io.BytesIO(payload)).convert("RGB")
        out = io.BytesIO()
        img.save(out, "BMP")
        blobs.append((CF_DIB, out.getvalue()[14:]))
    elif kind == "files":
        names = "".join(p + "\0" for p in payload) + "\0"
        dropfiles = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names.encode("utf-16-le")
        blobs.append((CF_HDROP, dropfiles))
        effect = user32.RegisterClipboardFormatW("Preferred DropEffect")
        blobs.append((effect, struct.pack("<I", 1)))
    else:
        raise ValueError(kind)
    with _clip_lock:
        if not _open_clipboard():
            raise OSError("presse-papiers occupé")
        try:
            user32.EmptyClipboard()
            for fmt, data in blobs:
                user32.SetClipboardData(fmt, _global_from_bytes(data))
        finally:
            user32.CloseClipboard()

# ------------------------------------------------------ Hook clavier (LL)

class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p


def root_hwnd(widget):
    return user32.GetAncestor(widget.winfo_id(), 2)


def foreground_hwnd():
    return user32.GetForegroundWindow()


class KeyboardGrabber:
    """Capture tout le clavier (Win, Alt+Tab, Alt+F4...) quand should_grab()
    est vrai, et l'envoie à on_key(vk, scan, ext, up) au lieu du PC local."""

    def __init__(self, should_grab, on_key):
        self.should_grab = should_grab
        self.on_key = on_key
        self._proc = HOOKPROC(self._hook)
        self._tid = None
        self._ready = threading.Event()
        self._stopping = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        """Retire le hook, même si stop() arrive avant que le thread soit prêt."""
        self._stopping = True
        self._ready.wait(2)
        if self._tid:
            user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT

    def _hook(self, n_code, w_param, l_param):
        if n_code == 0:
            k = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            injected = k.flags & 0x10
            if not injected and self.should_grab():
                try:
                    self.on_key(k.vkCode, k.scanCode, bool(k.flags & 0x01), bool(k.flags & 0x80))
                except Exception:
                    pass
                return 1
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _run(self):
        msg = wt.MSG()
        # crée la file de messages du thread AVANT de publier son id, pour que
        # le WM_QUIT de stop() ne puisse pas être perdu
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._tid = kernel32.GetCurrentThreadId()
        hook = None
        if not self._stopping:
            hook = user32.SetWindowsHookExW(13, self._proc, kernel32.GetModuleHandleW(None), 0)
        self._ready.set()
        try:
            while not self._stopping and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            if hook:
                user32.UnhookWindowsHookEx(hook)

# ------------------------------------------------- Glisser-déposer fichiers

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.CallWindowProcW.restype = LRESULT


class FileDropTarget:
    """Accepte les fichiers glissés depuis l'Explorateur sur une fenêtre Tk."""

    def __init__(self, toplevel, callback):
        self.callback = callback
        toplevel.update_idletasks()
        self.hwnd = root_hwnd(toplevel)
        # Quand DragonControl tourne en administrateur, Windows (UIPI) rejette les
        # fichiers glissés depuis l'Explorateur, qui tourne en intégrité moyenne.
        # On autorise les trois messages du glisser-déposer, pour cette fenêtre seulement.
        for hwnd in {self.hwnd, toplevel.winfo_id()}:
            for msg in (0x0233, 0x004A, 0x0049):  # WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA
                try:
                    user32.ChangeWindowMessageFilterEx(hwnd, msg, 1, None)  # MSGFLT_ALLOW
                except Exception:
                    pass
        shell32.DragAcceptFiles(self.hwnd, True)
        self._proc = WNDPROC(self._wndproc)
        self._old = user32.SetWindowLongPtrW(self.hwnd, -4, ctypes.cast(self._proc, ctypes.c_void_p))

    def _wndproc(self, hwnd, msg, wp, lp):
        if msg == 0x0233:  # WM_DROPFILES
            try:
                files = _query_drop(ctypes.c_void_p(wp))
                shell32.DragFinish(ctypes.c_void_p(wp))
                self.callback(files)
            except Exception:
                pass
            return 0
        return user32.CallWindowProcW(self._old, hwnd, msg, wp, lp)
