# DragonControl | créé par Leksa667 from Netari (https://github.com/Leksa667)
# Copyright (c) 2026 Leksa667 / Netari | licence MIT (voir LICENSE)
"""Capture d'écran pour la diffusion.

DxgiCapture : duplication de bureau DXGI (Windows 8+). La carte graphique fournit
l'image et la liste des zones modifiées ; l'appel attend une nouvelle image sans
occuper le processeur. C'est la méthode utilisée dès qu'elle est disponible.
Sur un écran HDR, l'image du bureau est en virgule flottante (scRGB) : elle est
ramenée en couleurs normales (sRGB 8 bits) par un petit programme exécuté sur la
carte graphique, sinon les zones claires seraient écrasées en blanc.

GdiCapture : capture GDI classique (mss). Repli quand DXGI ne peut pas dupliquer
l'écran (pilote, écran pivoté, bureau sécurisé, session à distance...).

Les deux rendent la même chose : grab() renvoie None si rien n'a changé, sinon
un Frame (tampon BGRA de l'écran entier, lignes du haut vers le bas, et la plage
de lignes qui a changé).
"""
import ctypes
import ctypes.wintypes as wt
import uuid

RAW_BANDS = 36


class CaptureLost(Exception):
    """La duplication a été perdue (changement de mode, bureau sécurisé...) : la rouvrir."""


class Frame:
    __slots__ = ("raw", "w", "h", "rows")

    def __init__(self, raw, w, h, rows):
        self.raw, self.w, self.h, self.rows = raw, w, h, rows


def changed_rows(raw, prev_raw, w, h):
    """Compare deux captures brutes (BGRA) par bandes horizontales. Renvoie
    (première ligne, dernière ligne + 1) de la zone qui a changé, ou None.
    Tranches de bytearray : copie + memcmp, ~1 ms pour un écran 1440p (une
    comparaison de memoryview parcourt octet par octet et en met 14)."""
    stride = w * 4
    band = max(8, -(-h // RAW_BANDS))
    first = last = None
    for y in range(0, h, band):
        y1 = min(h, y + band)
        if raw[y * stride:y1 * stride] != prev_raw[y * stride:y1 * stride]:
            if first is None:
                first = y
            last = y1
    return None if first is None else (first, last)


# ------------------------------------------------------------------- GDI

class GdiCapture:
    name = "GDI"
    event_driven = False   # grab() ne bloque pas : c'est l'appelant qui cadence

    def __init__(self, sct, mon):
        self.sct = sct
        self.mon = mon
        self._prev = None

    def grab(self, timeout=0.0, force=False):
        shot = self.sct.grab(self.mon)
        raw = shot.raw
        w, h = shot.size
        prev, self._prev = self._prev, raw
        if force or prev is None or len(prev) != len(raw):
            return Frame(raw, w, h, (0, h))
        rows = changed_rows(raw, prev, w, h)
        return None if rows is None else Frame(raw, w, h, rows)

    def close(self):
        self._prev = None


# ------------------------------------------------------------------ DXGI

class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text):
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


_IID_IDXGIFactory1 = _guid("770aae78-f26f-4dba-a829-253c83d1b387")
_IID_IDXGIOutput1 = _guid("00cddea8-939b-4b83-a340-a685226666cc")
_IID_IDXGIOutput5 = _guid("80a07424-ab52-42eb-833c-0c42fd282d98")
_IID_IDXGIOutput6 = _guid("068346e8-aaec-4b84-add7-137f513f77a1")
_IID_ID3D11Texture2D = _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")

_WAIT_TIMEOUT = 0x887A0027      # DXGI_ERROR_WAIT_TIMEOUT : pas de nouvelle image
_FMT_BGRA8 = 87                 # DXGI_FORMAT_B8G8R8A8_UNORM
_FMT_RGBA16F = 10               # DXGI_FORMAT_R16G16B16A16_FLOAT
_COLORSPACE_HDR10 = 12          # DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020
_HRESULT = ctypes.c_long
_PVOID = ctypes.c_void_p


class _OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", wt.WCHAR * 32), ("DesktopCoordinates", wt.RECT), ("AttachedToDesktop", wt.BOOL),
                ("Rotation", ctypes.c_int), ("Monitor", wt.HANDLE)]


class _OUTPUT_DESC1(ctypes.Structure):
    _fields_ = [("DeviceName", wt.WCHAR * 32), ("DesktopCoordinates", wt.RECT), ("AttachedToDesktop", wt.BOOL),
                ("Rotation", ctypes.c_int), ("Monitor", wt.HANDLE), ("BitsPerColor", wt.UINT),
                ("ColorSpace", ctypes.c_int), ("RedPrimary", ctypes.c_float * 2), ("GreenPrimary", ctypes.c_float * 2),
                ("BluePrimary", ctypes.c_float * 2), ("WhitePoint", ctypes.c_float * 2),
                ("MinLuminance", ctypes.c_float), ("MaxLuminance", ctypes.c_float),
                ("MaxFullFrameLuminance", ctypes.c_float)]


class _RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", wt.UINT), ("Denominator", wt.UINT)]


class _MODE_DESC(ctypes.Structure):
    _fields_ = [("Width", wt.UINT), ("Height", wt.UINT), ("RefreshRate", _RATIONAL), ("Format", ctypes.c_int),
                ("ScanlineOrdering", ctypes.c_int), ("Scaling", ctypes.c_int)]


class _OUTDUPL_DESC(ctypes.Structure):
    _fields_ = [("ModeDesc", _MODE_DESC), ("Rotation", ctypes.c_int), ("DesktopImageInSystemMemory", wt.BOOL)]


class _POINTER_POSITION(ctypes.Structure):
    _fields_ = [("Position", wt.POINT), ("Visible", wt.BOOL)]


class _FRAME_INFO(ctypes.Structure):
    _fields_ = [("LastPresentTime", ctypes.c_longlong), ("LastMouseUpdateTime", ctypes.c_longlong),
                ("AccumulatedFrames", wt.UINT), ("RectsCoalesced", wt.BOOL), ("ProtectedContentMaskedOut", wt.BOOL),
                ("PointerPosition", _POINTER_POSITION), ("TotalMetadataBufferSize", wt.UINT),
                ("PointerShapeBufferSize", wt.UINT)]


class _SAMPLE_DESC(ctypes.Structure):
    _fields_ = [("Count", wt.UINT), ("Quality", wt.UINT)]


class _TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [("Width", wt.UINT), ("Height", wt.UINT), ("MipLevels", wt.UINT), ("ArraySize", wt.UINT),
                ("Format", ctypes.c_int), ("SampleDesc", _SAMPLE_DESC), ("Usage", ctypes.c_int),
                ("BindFlags", wt.UINT), ("CPUAccessFlags", wt.UINT), ("MiscFlags", wt.UINT)]


class _MAPPED(ctypes.Structure):
    _fields_ = [("pData", _PVOID), ("RowPitch", wt.UINT), ("DepthPitch", wt.UINT)]


class _MOVE_RECT(ctypes.Structure):
    _fields_ = [("SourcePoint", wt.POINT), ("DestinationRect", wt.RECT)]


class _VIEWPORT(ctypes.Structure):
    _fields_ = [("TopLeftX", ctypes.c_float), ("TopLeftY", ctypes.c_float), ("Width", ctypes.c_float),
                ("Height", ctypes.c_float), ("MinDepth", ctypes.c_float), ("MaxDepth", ctypes.c_float)]


def _method(ptr, index, restype, *argtypes):
    """Méthode COM n° `index` de la table virtuelle de l'objet `ptr`."""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(_PVOID)).contents.value
    fn = ctypes.cast(vtbl + index * ctypes.sizeof(_PVOID), ctypes.POINTER(_PVOID)).contents.value
    proto = ctypes.WINFUNCTYPE(restype, _PVOID, *argtypes)(fn)
    return lambda *args: proto(ptr, *args)


def _release(ptr):
    if ptr:
        try:
            _method(ptr, 2, wt.ULONG)()
        except Exception:
            pass


def _query(ptr, iid):
    out = _PVOID()
    hr = _method(ptr, 0, _HRESULT, ctypes.POINTER(_GUID), ctypes.POINTER(_PVOID))(ctypes.byref(iid), ctypes.byref(out))
    if hr != 0 or not out.value:
        raise OSError(f"QueryInterface 0x{hr & 0xFFFFFFFF:08X}")
    return out


def _check(hr, what, obj=None):
    if hr != 0 or (obj is not None and not obj.value):
        raise OSError(f"{what} 0x{hr & 0xFFFFFFFF:08X}")


# --- luminance du blanc « normal » (SDR) réglée dans Windows pour un écran HDR

class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class _PATH_SOURCE(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", wt.UINT), ("modeInfoIdx", wt.UINT), ("statusFlags", wt.UINT)]


class _PATH_TARGET(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", wt.UINT), ("modeInfoIdx", wt.UINT), ("outputTechnology", wt.UINT),
                ("rotation", wt.UINT), ("scaling", wt.UINT), ("refreshRate", _RATIONAL),
                ("scanLineOrdering", wt.UINT), ("targetAvailable", wt.BOOL), ("statusFlags", wt.UINT)]


class _PATH_INFO(ctypes.Structure):
    _fields_ = [("sourceInfo", _PATH_SOURCE), ("targetInfo", _PATH_TARGET), ("flags", wt.UINT)]


class _DEVICE_INFO_HEADER(ctypes.Structure):
    _fields_ = [("type", wt.UINT), ("size", wt.UINT), ("adapterId", _LUID), ("id", wt.UINT)]


class _SOURCE_DEVICE_NAME(ctypes.Structure):
    _fields_ = [("header", _DEVICE_INFO_HEADER), ("viewGdiDeviceName", wt.WCHAR * 32)]


class _SDR_WHITE_LEVEL(ctypes.Structure):
    _fields_ = [("header", _DEVICE_INFO_HEADER), ("SDRWhiteLevel", wt.ULONG)]


def sdr_white_nits(device_name):
    """Luminance (en nits) que Windows donne au blanc des applications normales
    sur l'écran HDR `device_name` (\\\\.\\DISPLAYn) : réglage « Luminosité du contenu
    SDR ». None si elle ne peut pas être lue."""
    user32 = ctypes.WinDLL("user32")
    n_paths, n_modes = wt.UINT(0), wt.UINT(0)
    if user32.GetDisplayConfigBufferSizes(2, ctypes.byref(n_paths), ctypes.byref(n_modes)) != 0:  # QDC_ONLY_ACTIVE_PATHS
        return None
    paths = (_PATH_INFO * n_paths.value)()
    modes = ((ctypes.c_ubyte * 64) * n_modes.value)()   # DISPLAYCONFIG_MODE_INFO, non lue
    if user32.QueryDisplayConfig(2, ctypes.byref(n_paths), paths, ctypes.byref(n_modes), modes, None) != 0:
        return None
    for p in paths[:n_paths.value]:
        src = _SOURCE_DEVICE_NAME()
        src.header.type, src.header.size = 1, ctypes.sizeof(src)    # GET_SOURCE_NAME
        src.header.adapterId, src.header.id = p.sourceInfo.adapterId, p.sourceInfo.id
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(src)) != 0 or src.viewGdiDeviceName != device_name:
            continue
        level = _SDR_WHITE_LEVEL()
        level.header.type, level.header.size = 11, ctypes.sizeof(level)   # GET_SDR_WHITE_LEVEL
        level.header.adapterId, level.header.id = p.targetInfo.adapterId, p.targetInfo.id
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(level)) == 0 and level.SDRWhiteLevel:
            return level.SDRWhiteLevel / 1000.0 * 80.0
    return None


# Sur écran HDR : image scRGB (linéaire, 1.0 = 80 nits) -> sRGB 8 bits.
# Triangle plein écran sans tampon de sommets ; un texel lu par pixel (pas de filtrage).
_HLSL = """
Texture2D<float4> src : register(t0);
struct V { float4 pos : SV_Position; };
V vs(uint id : SV_VertexID) {
    V o; float2 uv = float2((id << 1) & 2, id & 2);
    o.pos = float4(uv * float2(2, -2) + float2(-1, 1), 0, 1); return o;
}
float4 ps(V i) : SV_Target {
    float3 c = saturate(src.Load(int3(i.pos.xy, 0)).rgb * %s);
    float3 lo = c * 12.92;
    float3 hi = 1.055 * pow(max(c, 1e-6), 1.0 / 2.4) - 0.055;
    return float4(lerp(lo, hi, step(0.0031308, c)), 1);
}
"""


def _compile(source, entry, target):
    comp = ctypes.WinDLL("d3dcompiler_47")
    comp.D3DCompile.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, _PVOID, _PVOID, ctypes.c_char_p,
                                ctypes.c_char_p, wt.UINT, wt.UINT, ctypes.POINTER(_PVOID), ctypes.POINTER(_PVOID)]
    comp.D3DCompile.restype = _HRESULT
    code, errors = _PVOID(), _PVOID()
    data = source.encode("ascii")
    hr = comp.D3DCompile(data, len(data), None, None, None, entry, target, 0, 0, ctypes.byref(code),
                         ctypes.byref(errors))
    try:
        if hr != 0 or not code.value:
            msg = ""
            if errors.value:
                msg = ctypes.string_at(_method(errors, 3, _PVOID)(), _method(errors, 4, ctypes.c_size_t)())
                msg = msg.decode("ascii", "replace").strip()
            raise OSError(f"D3DCompile({entry.decode()}) 0x{hr & 0xFFFFFFFF:08X} {msg}")
        # ID3DBlob : GetBufferPointer (3), GetBufferSize (4)
        return ctypes.string_at(_method(code, 3, _PVOID)(), _method(code, 4, ctypes.c_size_t)())
    finally:
        _release(code)
        _release(errors)


class DxgiCapture:
    """Duplication de bureau de l'écran `mon` (dict left/top/width/height en pixels physiques)."""
    name = "DXGI"
    event_driven = True    # grab(timeout) attend une nouvelle image
    _COM = ("_staging", "_rtv", "_rt", "_srv", "_src", "_vs", "_ps", "_dup", "_output1", "_ctx", "_device",
            "_output", "_adapter", "_factory")

    def __init__(self, mon):
        for name in self._COM:
            setattr(self, name, None)
        self._have = False
        self.hdr = False
        self.white = None
        try:
            self._open(mon)
        except Exception:
            self.close()
            raise

    # --- ouverture
    def _open(self, mon):
        dxgi = ctypes.WinDLL("dxgi")
        d3d11 = ctypes.WinDLL("d3d11")
        want = (mon["left"], mon["top"], mon["width"], mon["height"])
        factory = _PVOID()
        dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(_PVOID)]
        dxgi.CreateDXGIFactory1.restype = _HRESULT
        _check(dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(factory)),
               "CreateDXGIFactory1", factory)
        self._factory = factory
        device_name = None
        i = 0
        while self._output is None:
            adapter = _PVOID()
            # IDXGIFactory1::EnumAdapters1
            if _method(factory, 12, _HRESULT, wt.UINT, ctypes.POINTER(_PVOID))(i, ctypes.byref(adapter)) != 0:
                break
            j = 0
            while True:
                output = _PVOID()
                # IDXGIAdapter::EnumOutputs
                if _method(adapter, 7, _HRESULT, wt.UINT, ctypes.POINTER(_PVOID))(j, ctypes.byref(output)) != 0:
                    break
                desc = _OUTPUT_DESC()
                _method(output, 7, _HRESULT, ctypes.POINTER(_OUTPUT_DESC))(ctypes.byref(desc))  # IDXGIOutput::GetDesc
                r = desc.DesktopCoordinates
                if desc.AttachedToDesktop and (r.left, r.top, r.right - r.left, r.bottom - r.top) == want:
                    self._adapter, self._output, device_name = adapter, output, desc.DeviceName
                    break
                _release(output)
                j += 1
            if self._output is None:
                _release(adapter)
            i += 1
        if self._output is None:
            raise OSError("aucune sortie DXGI ne correspond à cet écran")
        # le périphérique D3D doit être créé sur la carte qui pilote cet écran
        device, ctx, level = _PVOID(), _PVOID(), ctypes.c_int()
        d3d11.D3D11CreateDevice.argtypes = [_PVOID, ctypes.c_int, _PVOID, wt.UINT, _PVOID, wt.UINT, wt.UINT,
                                            ctypes.POINTER(_PVOID), ctypes.POINTER(ctypes.c_int),
                                            ctypes.POINTER(_PVOID)]
        d3d11.D3D11CreateDevice.restype = _HRESULT
        _check(d3d11.D3D11CreateDevice(self._adapter, 0, None, 0, None, 0, 7, ctypes.byref(device),
                                       ctypes.byref(level), ctypes.byref(ctx)), "D3D11CreateDevice", device)
        self._device, self._ctx = device, ctx
        self.hdr = self._is_hdr()
        dup = _PVOID()
        if self.hdr:
            # IDXGIOutput5::DuplicateOutput1 : on demande l'image en virgule flottante (scRGB)
            out5 = _query(self._output, _IID_IDXGIOutput5)
            self._output1 = out5
            formats = (ctypes.c_int * 1)(_FMT_RGBA16F)
            hr = _method(out5, 26, _HRESULT, _PVOID, wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_int),
                         ctypes.POINTER(_PVOID))(device, 0, 1, formats, ctypes.byref(dup))
            _check(hr, "DuplicateOutput1", dup)
        else:
            # IDXGIOutput1::DuplicateOutput
            self._output1 = _query(self._output, _IID_IDXGIOutput1)
            hr = _method(self._output1, 22, _HRESULT, _PVOID, ctypes.POINTER(_PVOID))(device, ctypes.byref(dup))
            _check(hr, "DuplicateOutput", dup)
        self._dup = dup
        ddesc = _OUTDUPL_DESC()
        _method(dup, 7, None, ctypes.POINTER(_OUTDUPL_DESC))(ctypes.byref(ddesc))  # IDXGIOutputDuplication::GetDesc
        self.w, self.h = int(ddesc.ModeDesc.Width), int(ddesc.ModeDesc.Height)
        if (self.w, self.h) != (mon["width"], mon["height"]) or ddesc.Rotation not in (0, 1):
            raise OSError("écran pivoté ou de taille inattendue")
        if ddesc.ModeDesc.Format != (_FMT_RGBA16F if self.hdr else _FMT_BGRA8):
            raise OSError(f"format d'image inattendu ({ddesc.ModeDesc.Format})")
        # texture lisible par le processeur, toujours en BGRA 8 bits
        self._staging = self._texture(_FMT_BGRA8, usage=3, bind=0, cpu=0x20000)
        if self.hdr:
            self._open_hdr(device_name)
        self.stride = self.w * 4
        self.raw = bytearray(self.stride * self.h)
        self._pin = (ctypes.c_char * len(self.raw)).from_buffer(self.raw)   # adresse stable du tampon
        self._addr = ctypes.addressof(self._pin)

    def _is_hdr(self):
        try:
            out6 = _query(self._output, _IID_IDXGIOutput6)
        except OSError:
            return False
        try:
            d = _OUTPUT_DESC1()
            hr = _method(out6, 27, _HRESULT, ctypes.POINTER(_OUTPUT_DESC1))(ctypes.byref(d))   # IDXGIOutput6::GetDesc1
            return hr == 0 and d.ColorSpace == _COLORSPACE_HDR10
        finally:
            _release(out6)

    def _texture(self, fmt, usage, bind, cpu):
        desc = _TEXTURE2D_DESC(self.w, self.h, 1, 1, fmt, _SAMPLE_DESC(1, 0), usage, bind, cpu, 0)
        tex = _PVOID()
        # ID3D11Device::CreateTexture2D
        hr = _method(self._device, 5, _HRESULT, ctypes.POINTER(_TEXTURE2D_DESC), _PVOID, ctypes.POINTER(_PVOID))(
            ctypes.byref(desc), None, ctypes.byref(tex))
        _check(hr, "CreateTexture2D", tex)
        return tex

    def _open_hdr(self, device_name):
        """Chaîne de conversion scRGB -> sRGB 8 bits sur la carte graphique."""
        dev, ctx = self._device, self._ctx
        self.white = sdr_white_nits(device_name) or 200.0
        hlsl = _HLSL % repr(80.0 / self.white)
        vs_code = _compile(hlsl, b"vs", b"vs_4_0")
        ps_code = _compile(hlsl, b"ps", b"ps_4_0")
        self._src = self._texture(_FMT_RGBA16F, usage=0, bind=0x8, cpu=0)    # SHADER_RESOURCE
        self._rt = self._texture(_FMT_BGRA8, usage=0, bind=0x20, cpu=0)      # RENDER_TARGET
        srv, rtv, vs, ps = _PVOID(), _PVOID(), _PVOID(), _PVOID()
        # ID3D11Device : CreateShaderResourceView (7), CreateRenderTargetView (9),
        # CreateVertexShader (12), CreatePixelShader (15)
        _check(_method(dev, 7, _HRESULT, _PVOID, _PVOID, ctypes.POINTER(_PVOID))(self._src, None, ctypes.byref(srv)),
               "CreateShaderResourceView", srv)
        self._srv = srv
        _check(_method(dev, 9, _HRESULT, _PVOID, _PVOID, ctypes.POINTER(_PVOID))(self._rt, None, ctypes.byref(rtv)),
               "CreateRenderTargetView", rtv)
        self._rtv = rtv
        _check(_method(dev, 12, _HRESULT, ctypes.c_char_p, ctypes.c_size_t, _PVOID, ctypes.POINTER(_PVOID))(
            vs_code, len(vs_code), None, ctypes.byref(vs)), "CreateVertexShader", vs)
        self._vs = vs
        _check(_method(dev, 15, _HRESULT, ctypes.c_char_p, ctypes.c_size_t, _PVOID, ctypes.POINTER(_PVOID))(
            ps_code, len(ps_code), None, ctypes.byref(ps)), "CreatePixelShader", ps)
        self._ps = ps
        # État du pipeline, posé une fois : ce contexte ne sert qu'à cette conversion.
        # ID3D11DeviceContext : PSSetShaderResources (8), PSSetShader (9), VSSetShader (11),
        # IASetPrimitiveTopology (24), OMSetRenderTargets (33), RSSetViewports (44)
        views = (_PVOID * 1)(rtv.value)
        _method(ctx, 33, None, wt.UINT, ctypes.POINTER(_PVOID), _PVOID)(1, views, None)
        vp = _VIEWPORT(0.0, 0.0, float(self.w), float(self.h), 0.0, 1.0)
        _method(ctx, 44, None, wt.UINT, ctypes.POINTER(_VIEWPORT))(1, ctypes.byref(vp))
        _method(ctx, 24, None, ctypes.c_int)(4)   # TRIANGLELIST
        _method(ctx, 11, None, _PVOID, _PVOID, wt.UINT)(vs, None, 0)
        _method(ctx, 9, None, _PVOID, _PVOID, wt.UINT)(ps, None, 0)
        srvs = (_PVOID * 1)(srv.value)
        _method(ctx, 8, None, wt.UINT, wt.UINT, ctypes.POINTER(_PVOID))(0, 1, srvs)

    # --- capture
    def _dirty_rows(self, info):
        """Plage de lignes couverte par les zones modifiées et déplacées."""
        size = int(info.TotalMetadataBufferSize)
        if not size:
            return (0, self.h)
        buf = ctypes.create_string_buffer(size)
        need = wt.UINT(0)
        y0, y1 = self.h, 0
        # IDXGIOutputDuplication : GetFrameDirtyRects (9), GetFrameMoveRects (10)
        get_moves = _method(self._dup, 10, _HRESULT, wt.UINT, _PVOID, ctypes.POINTER(wt.UINT))
        get_dirty = _method(self._dup, 9, _HRESULT, wt.UINT, _PVOID, ctypes.POINTER(wt.UINT))
        if get_moves(size, buf, ctypes.byref(need)) != 0:
            return (0, self.h)
        n = need.value // ctypes.sizeof(_MOVE_RECT)
        for m in (_MOVE_RECT * n).from_buffer_copy(buf.raw[:n * ctypes.sizeof(_MOVE_RECT)]):
            y0, y1 = min(y0, m.DestinationRect.top), max(y1, m.DestinationRect.bottom)
        if get_dirty(size, buf, ctypes.byref(need)) != 0:
            return (0, self.h)
        n = need.value // ctypes.sizeof(wt.RECT)
        for r in (wt.RECT * n).from_buffer_copy(buf.raw[:n * ctypes.sizeof(wt.RECT)]):
            y0, y1 = min(y0, r.top), max(y1, r.bottom)
        y0, y1 = max(0, y0), min(self.h, y1)
        return (y0, y1) if y1 > y0 else None

    def grab(self, timeout=0.0, force=False):
        info = _FRAME_INFO()
        res = _PVOID()
        # IDXGIOutputDuplication::AcquireNextFrame
        hr = _method(self._dup, 8, _HRESULT, wt.UINT, ctypes.POINTER(_FRAME_INFO), ctypes.POINTER(_PVOID))(
            max(0, int(timeout * 1000)), ctypes.byref(info), ctypes.byref(res)) & 0xFFFFFFFF
        rows = None
        if hr == _WAIT_TIMEOUT:
            pass
        elif hr != 0:
            raise CaptureLost(f"AcquireNextFrame 0x{hr:08X}")
        else:
            try:
                # LastPresentTime nul : seule la souris a bougé, l'image n'a pas changé
                if info.LastPresentTime or not self._have:
                    rows = self._dirty_rows(info) if self._have else (0, self.h)
                    if rows:
                        tex = _query(res, _IID_ID3D11Texture2D)
                        try:
                            # ID3D11DeviceContext::CopyResource(destination, source)
                            _method(self._ctx, 47, None, _PVOID, _PVOID)(self._src if self.hdr else self._staging, tex)
                        finally:
                            _release(tex)
            finally:
                _release(res)
                _method(self._dup, 14, _HRESULT)()   # ReleaseFrame
            if rows:
                if self.hdr:
                    _method(self._ctx, 13, None, wt.UINT, wt.UINT)(3, 0)                    # Draw : conversion
                    _method(self._ctx, 47, None, _PVOID, _PVOID)(self._staging, self._rt)   # résultat -> lisible
                self._read(rows)
                self._have = True
        if force and self._have:
            rows = (0, self.h)
        return Frame(self.raw, self.w, self.h, rows) if rows else None

    def _read(self, rows):
        """Recopie les lignes modifiées de la texture vers le tampon."""
        mapped = _MAPPED()
        # ID3D11DeviceContext::Map(ressource, sous-ressource, D3D11_MAP_READ, drapeaux, résultat)
        hr = _method(self._ctx, 14, _HRESULT, _PVOID, wt.UINT, ctypes.c_int, wt.UINT, ctypes.POINTER(_MAPPED))(
            self._staging, 0, 1, 0, ctypes.byref(mapped))
        if hr != 0 or not mapped.pData:
            raise CaptureLost(f"Map 0x{hr & 0xFFFFFFFF:08X}")
        try:
            y0, y1 = rows
            pitch = int(mapped.RowPitch)
            if pitch == self.stride:
                ctypes.memmove(self._addr + y0 * self.stride, mapped.pData + y0 * pitch, (y1 - y0) * self.stride)
            else:
                for y in range(y0, y1):
                    ctypes.memmove(self._addr + y * self.stride, mapped.pData + y * pitch, self.stride)
        finally:
            _method(self._ctx, 15, None, _PVOID, wt.UINT)(self._staging, 0)   # Unmap

    def close(self):
        for name in self._COM:
            ptr = getattr(self, name, None)
            setattr(self, name, None)
            _release(ptr)
        self._pin = None
