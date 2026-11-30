"""从 exe 提取图标，输出 PNG 到 icons/ 目录。"""
import ctypes
import ctypes.wintypes as w
import os

from PIL import Image

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", w.BOOL), ("xHotspot", w.DWORD), ("yHotspot", w.DWORD),
        ("hbmMask", w.HBITMAP), ("hbmColor", w.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long),
        ("bmHeight", ctypes.c_long), ("bmWidthBytes", ctypes.c_long),
        ("bmPlanes", w.WORD), ("bmBitsPixel", w.WORD), ("bmBits", ctypes.c_void_p),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", w.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
        ("biPlanes", w.WORD), ("biBitCount", w.WORD), ("biCompression", w.DWORD),
        ("biSizeImage", w.DWORD), ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", w.DWORD),
        ("biClrImportant", w.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", w.DWORD * 3)]


user32.GetIconInfo.argtypes = [w.HICON, ctypes.POINTER(ICONINFO)]
user32.GetIconInfo.restype = w.BOOL
user32.DestroyIcon.argtypes = [w.HICON]
user32.GetDC.argtypes = [w.HWND]
user32.GetDC.restype = w.HDC
user32.ReleaseDC.argtypes = [w.HWND, w.HDC]
gdi32.GetObjectW.argtypes = [w.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [w.HDC, w.HBITMAP, w.UINT, w.UINT,
                            ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), w.UINT]
gdi32.GetDIBits.restype = ctypes.c_int


def extract_hicon(path, size=256):
    hicon = w.HICON()
    nid = w.UINT()
    got = user32.PrivateExtractIconsW(
        ctypes.c_wchar_p(path), 0, size, size,
        ctypes.byref(hicon), ctypes.byref(nid), 1, 0
    )
    if got == 0 or not hicon.value:
        return None
    return hicon


def hicon_to_image(hicon):
    ii = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(ii)):
        return None
    hbm = ii.hbmColor or ii.hbmMask
    if not hbm:
        return None
    bm = BITMAP()
    gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm))
    width, height = int(bm.bmWidth), int(bm.bmHeight)
    if width <= 0 or height <= 0:
        return None

    bi = BITMAPINFO()
    bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bi.bmiHeader.biWidth = width
    bi.bmiHeader.biHeight = -height
    bi.bmiHeader.biPlanes = 1
    bi.bmiHeader.biBitCount = 32
    bi.bmiHeader.biCompression = 0

    buf = ctypes.create_string_buffer(width * height * 4)
    hdc = user32.GetDC(None)
    gdi32.GetDIBits(hdc, hbm, 0, height, buf, ctypes.byref(bi), 0)
    user32.ReleaseDC(None, hdc)

    img = Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", 0, 1).copy()
    if img.getchannel("A").getextrema()[1] == 0:
        img.putalpha(255)
    return img


def save_icon(exe, out, size=256, final=128):
    h = extract_hicon(exe, size)
    if not h:
        return False, "extract failed"
    img = hicon_to_image(h)
    user32.DestroyIcon(h)
    if img is None:
        return False, "convert failed"
    if img.size[0] != final:
        img = img.resize((final, final), Image.LANCZOS)
    img.save(out, "PNG")
    return True, f"{img.size[0]}x{img.size[1]}"


# v1.33：这里原来写死了开发机的用户目录（`C:\Users\<用户名>\AppData\...`）和两个 E: 盘路径，
# 这个文件随分发包一起发出去 —— 等于把开发机的用户名和安装位置送给了每个用户。
# 这段只给 main() 这个开发期小工具用（运行时只用 save_icon / hicon_to_image），
# 改成按环境变量算，别人机器上照样能跑，包里也不再带任何私人路径。
_LOCAL = os.path.expandvars(r"%LOCALAPPDATA%")
_ROAM = os.path.expandvars(r"%APPDATA%")
_PF = os.path.expandvars(r"%ProgramFiles%")
APPS = {
    "hermes": os.path.join(_LOCAL, "hermes", "hermes-agent", "apps", "desktop",
                           "release", "win-unpacked", "Hermes.exe"),
    "obs": os.path.join(_PF, "obs-studio", "bin", "64bit", "obs64.exe"),
    "zoom": os.path.join(_ROAM, "Zoom", "bin", "Zoom.exe"),
    "wechat": os.path.join(_PF, "Tencent", "Weixin", "Weixin.exe"),
}

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, exe in APPS.items():
        if not os.path.exists(exe):
            print(f"{name}: EXE 不存在 {exe}")
            continue
        ok, info = save_icon(exe, os.path.join(OUT, f"{name}.png"))
        print(f"{name}: {'OK ' + info if ok else 'FAIL ' + info}")


if __name__ == "__main__":
    main()
