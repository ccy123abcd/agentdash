"""按需从 .lnk / .exe / .ico 里取图标，转成 128px PNG 并缓存。

.lnk 不依赖 COM：直接扫文件里的字符串，
  - 先找 IconLocation（形如 C:\\...\\YouTube.ico）
  - 找不到就找它指向的 exe
这样 Brave 的 PWA 快捷方式（chrome_proxy.exe --app-id=...）也能拿到原图标。
"""
import ctypes
import ctypes.wintypes as w
import hashlib
import os
import re
import threading
import uuid

from PIL import Image

try:
    from extract_icons import save_icon, hicon_to_image
    HAS_EXTRACT = True
except Exception:
    HAS_EXTRACT = False

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "cache")
os.makedirs(CACHE_DIR, exist_ok=True)

# UTF-16LE 串：ASCII（高低字节 00）或 CJK（高字节 4E-9F），否则中文路径会被切碎
RE_U16 = re.compile(rb"(?:[\x20-\x7e]\x00|[\x00-\xff][\x4e-\x9f]){4,}")
RE_A8 = re.compile(rb"[\x20-\x7e]{4,}")

_BUILD_LOCK = threading.Lock()

shell32 = ctypes.WinDLL("shell32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", w.HICON), ("iIcon", ctypes.c_int),
                ("dwAttributes", w.DWORD), ("szDisplayName", w.WCHAR * 260),
                ("szTypeName", w.WCHAR * 80)]


shell32.SHGetFileInfoW.argtypes = [w.LPCWSTR, w.DWORD, ctypes.POINTER(SHFILEINFOW),
                                   w.UINT, w.UINT]
shell32.SHGetFileInfoW.restype = ctypes.c_void_p
user32.DestroyIcon.argtypes = [w.HICON]


def shell_icon(path):
    """让 Windows 自己解析快捷方式并给图标（能处理 --app-id 这类 PWA 快捷方式）"""
    if not HAS_EXTRACT:
        return None
    sfi = SHFILEINFOW()
    SHGFI_ICON, SHGFI_LARGEICON = 0x000000100, 0x000000000
    ok = shell32.SHGetFileInfoW(ctypes.c_wchar_p(path), 0, ctypes.byref(sfi),
                                ctypes.sizeof(sfi), SHGFI_ICON | SHGFI_LARGEICON)
    if not ok or not sfi.hIcon:
        return None
    try:
        img = hicon_to_image(sfi.hIcon)
    finally:
        user32.DestroyIcon(sfi.hIcon)
    if img is None:
        return None
    return img.resize((128, 128), Image.LANCZOS)


def _lnk_paths(path):
    """返回 (ico 候选, exe 候选)，按出现顺序"""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except Exception:
        return [], []
    u16 = []
    for m in RE_U16.finditer(raw):
        try:
            u16.append(m.group().decode("utf-16le"))
        except Exception:
            pass
    a8 = []
    for m in RE_A8.finditer(raw):
        try:
            a8.append(m.group().decode("latin1"))
        except Exception:
            pass

    def expand(s):
        s = os.path.expandvars(s)
        return s

    icos = [expand(s) for s in u16 + a8 if s.lower().endswith(".ico")]
    exes = [expand(s) for s in u16 + a8 if s.lower().endswith(".exe")]
    return icos, exes


def _from_ico(ico):
    try:
        img = Image.open(ico).convert("RGBA")
        if img.size[0] != 128:
            img = img.resize((128, 128), Image.LANCZOS)
        return img
    except Exception:
        return None


def _tmp_png():
    return os.path.join(CACHE_DIR, f"_tmp_{uuid.uuid4().hex}.png")


def _build(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".ico":
        return _from_ico(path)
    if ext == ".lnk":
        icos, exes = _lnk_paths(path)
        for c in icos:
            if os.path.exists(c):
                img = _from_ico(c)
                if img:
                    return img
        for c in exes:
            if os.path.exists(c) and HAS_EXTRACT:
                tmp = _tmp_png()
                ok, _ = save_icon(c, tmp)
                if ok:
                    try:
                        return Image.open(tmp).convert("RGBA").resize((128, 128), Image.LANCZOS)
                    except Exception:
                        pass
        # 最后交给系统解析（PWA 快捷方式、带中文的路径都靠它）
        return shell_icon(path)
    if ext == ".exe" and HAS_EXTRACT:
        tmp = _tmp_png()
        ok, _ = save_icon(path, tmp)
        if ok:
            try:
                return Image.open(tmp).convert("RGBA").resize((128, 128), Image.LANCZOS)
            except Exception:
                pass
    return None


def icon_png(path):
    """返回 PNG 字节；拿不到就返回 None"""
    try:
        st = os.stat(path)
    except Exception:
        return None
    key = hashlib.md5(f"{path}|{int(st.st_mtime)}".encode("utf-8")).hexdigest()
    out = os.path.join(CACHE_DIR, key + ".png")
    if os.path.exists(out):
        try:
            with open(out, "rb") as f:
                return f.read()
        except Exception:
            pass
    # GDI / shell 取图标不是线程安全的，串行化，顺便避免临时文件互相覆盖
    with _BUILD_LOCK:
        if os.path.exists(out):
            try:
                with open(out, "rb") as f:
                    return f.read()
            except Exception:
                pass
        try:
            img = _build(path)
        except Exception:
            img = None
        if img is None:
            return None
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)   # 目录被删掉也能自己恢复
            img.save(out, "PNG")
            with open(out, "rb") as f:
                return f.read()
        except Exception:
            return None
