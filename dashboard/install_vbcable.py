# -*- coding: utf-8 -*-
"""Silent helper for the bundled official VB-CABLE package (v1.41).

The official VBCABLE_Setup_x64.exe is a small Win32 dialog app with no documented
silent switch.  This helper keeps the package AS IS: it only unzips it to a temp
folder, hides the installer window, and clicks its "Install Driver" button via
Win32 messages so end users do not see a second installer window.

Risk accepted by the user 2026-12-02: VB-Audio's web licensing page allows AS IS
bundling + silent deployment with attribution, while the readme inside the
official package is stricter.  Do not modify or repackage the driver files.
"""
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from ctypes import wintypes

BM_CLICK = 0x00F5
SW_HIDE = 0
CREATE_NO_WINDOW = 0x08000000
HINTS = ("cable input", "vb-audio", "virtual cable", "cable in")
BUTTON_INSTALL = ("install driver", "install", "安装驱动")
BUTTON_DISMISS = ("ok", "close", "确定", "关闭", "yes")

user32 = ctypes.windll.user32
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def log(msg):
    try:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, "logs", "vbcable-install.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def text(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def windows_for_pid(pid):
    found = []

    @WNDENUMPROC
    def cb(hwnd, _):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid:
            found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found


def child_buttons(hwnd):
    found = []

    @WNDENUMPROC
    def cb(h, _):
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(h, cls, 64)
        if cls.value == "Button":
            found.append((h, text(h).strip().lower()))
        return True

    user32.EnumChildWindows(hwnd, cb, 0)
    return found


def click_once(hwnd, labels):
    for h, label in child_buttons(hwnd):
        if label and any(x in label for x in labels):
            user32.SendMessageW(h, BM_CLICK, 0, 0)
            return label
    return ""


def already_installed():
    try:
        import sounddevice as sd
        devices = sd.query_devices()
        for d in devices:
            name = str(d.get("name") or "").lower()
            if any(h in name for h in HINTS):
                return name
    except Exception as e:
        log("device probe failed: %r" % (e,))
    return ""


def main():
    zip_path = sys.argv[1] if len(sys.argv) > 1 else ""
    if not zip_path or not os.path.isfile(zip_path):
        log("missing official VB-CABLE package")
        return 2
    found = already_installed()
    if found:
        log("skip: VB-CABLE already present (%s)" % found[:80])
        return 0

    import zipfile
    tmp = tempfile.mkdtemp(prefix="agentdash-vbcable-")
    try:
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(tmp)          # AS IS: no edit, no repack
        exe = os.path.join(tmp, "VBCABLE_Setup_x64.exe")
        if not os.path.isfile(exe):
            log("missing VBCABLE_Setup_x64.exe")
            return 3
        proc = subprocess.Popen([exe], cwd=tmp,
                                creationflags=CREATE_NO_WINDOW)
        clicked = False
        deadline = time.time() + 90
        while time.time() < deadline:
            for hwnd in windows_for_pid(proc.pid):
                user32.ShowWindow(hwnd, SW_HIDE)
                label = click_once(hwnd, BUTTON_INSTALL)
                if label:
                    clicked = True
                    log("clicked: %s" % label)
                else:
                    click_once(hwnd, BUTTON_DISMISS)
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        if proc.poll() is None:
            proc.terminate()
        log("done clicked=%s rc=%s" % (clicked, proc.returncode))
        return 0 if clicked else 4
    except Exception:
        log("failed:\n" + traceback.format_exc())
        return 5
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
