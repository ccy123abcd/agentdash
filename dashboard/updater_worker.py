# -*- coding: utf-8 -*-
"""v1.04：更新切换 worker（独立进程，完成真正的目录改名 + 回滚）。

由 server.py 的 /api/update/install 或托盘确认后拉起。它必须独立存在：
被替换的 server / tray 不可能在还活着的时候让自己所在的目录改名字。

流程：解压到父目录 → 复制用户配置/授权 → 维护标记防看门狗抢 →
停本 ROOT 下的自身进程 → 目录改名切换 → 拉起新托盘 → 健康检查；
任何一步失败都把目录换回老版本并拉起老托盘。

注意：本文件在**用户机器上正常双击运行的托盘**里被拉起时才能完成
「脱离父进程启动新托盘」；从受限的对话沙箱里无法验证最后那一步。
"""
import argparse
import ctypes
import json
import os
import re
import shutil
import sys
import time
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
PYW = os.path.join(PROJ, "runtime", "python", "pythonw.exe")
STOP_NAMES = ("python.exe", "pythonw.exe")
STOP_SCRIPTS = ("server.py", "tray_v2.py", "tray.py", "watchdog.py",
                "mic_worker.py", "mic_bridge.py", "cam_bridge.py", "zoomcam")
FLAG_NAME = ".agentdash-updating"


def log(msg):
    print("[updater] %s" % msg, flush=True)


def read_version(root):
    p = os.path.join(root, "VERSION")
    try:
        with open(p, encoding="utf-8") as f:
            v = f.read().strip()
        if v:
            return v
    except Exception:
        pass
    try:
        with open(os.path.join(root, "CHANGELOG.md"), encoding="utf-8") as f:
            tags = re.findall(r"^## v\d+\.\d+\s*→\s*(v\d+\.\d+)", f.read(), re.M)
        if tags:
            return tags[-1]
    except Exception:
        pass
    return "v0.00"


def write_state(parent, **kw):
    d = os.path.join(parent, "AgentDash-Updates")
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "state.json")
        s = {}
        try:
            with open(p, encoding="utf-8") as f:
                s = json.load(f)
        except Exception:
            pass
        s.update(kw)
        s["ts"] = int(time.time())
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except Exception as e:
        log("state write failed: %s" % e)


def top_level(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            first = name.split("/", 1)[0]
            if first and not first.startswith("__MACOSX"):
                return first
    return ""


def stop_ours(root):
    """只停命令行里带本 ROOT 的自身进程，绝不碰无关程序。"""
    import psutil
    root_l = os.path.abspath(root).lower()
    stopped = []
    me = os.getpid()
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if p.pid == me:
                continue
            name = (p.info.get("name") or "").lower()
            cmd = " ".join(p.info.get("cmdline") or [])
            if name not in STOP_NAMES:
                continue
            if root_l not in cmd.lower():
                continue
            if "updater_worker.py" in cmd:
                continue
            if not any(s in cmd for s in STOP_SCRIPTS):
                continue
            p.terminate()
            stopped.append(p)
        except Exception:
            pass
    for p in stopped:
        try:
            p.wait(timeout=8)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    return len(stopped)


def relaunch(root):
    pyw = os.path.join(root, "runtime", "python", "pythonw.exe")
    script = os.path.join(root, "dashboard", "tray_v2.py")
    if not (os.path.isfile(pyw) and os.path.isfile(script)):
        log("relaunch missing: %s / %s" % (pyw, script))
        return False
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "open", pyw, '"%s"' % script, root, 1)
    ok = int(rc) > 32
    log("relaunch rc=%s ok=%s" % (rc, ok))
    return ok


def healthy(timeout):
    url = "http://127.0.0.1:8865/api/ping"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    end = time.time() + timeout
    while time.time() < end:
        try:
            with opener.open(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def copy_user_files(src, dst):
    names = ("apps.json", "license_state.json", "license_state.json.bak",
             "device_id.json", "device_id.json.bak")
    for n in names:
        s = os.path.join(src, "dashboard", n)
        d = os.path.join(dst, "dashboard", n)
        if os.path.isfile(s):
            try:
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)
                log("copied %s" % n)
            except Exception as e:
                log("copy %s failed: %s" % (n, e))


def switch(root, zip_path, version):
    parent = os.path.dirname(os.path.abspath(root))
    flag = os.path.join(parent, FLAG_NAME)
    old_ver = read_version(root)
    bak = os.path.join(parent, os.path.basename(root) + ".bak-" + old_ver)
    if os.path.exists(bak):
        bak = bak + "-" + time.strftime("%Y%m%d%H%M%S")
    top = top_level(zip_path)
    if not top or not top.startswith("AgentDash-") or top.endswith(".zip"):
        raise ValueError("bad zip top-level: %r" % top)
    staged = os.path.join(parent, top)
    if os.path.abspath(staged) == os.path.abspath(root):
        raise ValueError("staged folder equals running root")
    if os.path.exists(staged):
        shutil.rmtree(staged, ignore_errors=True)

    log("extract -> %s" % staged)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(parent)
    if not os.path.isdir(staged):
        raise ValueError("extract failed")

    copy_user_files(root, staged)
    with open(flag, "w", encoding="utf-8") as f:
        f.write("pid=%d root=%s\n" % (os.getpid(), root))

    log("stop own processes under %s" % root)
    stop_ours(root)
    os.chdir(parent)                      # 松开对 ROOT 的目录句柄

    log("rename %s -> %s" % (root, bak))
    os.rename(root, bak)
    try:
        log("rename %s -> %s" % (staged, root))
        os.rename(staged, root)
    except Exception:
        os.rename(bak, root)              # 立刻回滚
        raise

    relaunch(root)
    ok = healthy(45)
    if not ok:
        log("health check failed -> rollback")
        stop_ours(root)
        failed = root + ".failed-" + time.strftime("%Y%m%d%H%M%S")
        os.rename(root, failed)
        os.rename(bak, root)
        relaunch(root)
        healthy(20)
        write_state(parent, status="error",
                    error="upgrade failed, rolled back to %s" % old_ver, file="")
        return False

    write_state(parent, status="latest", current=version, latest="",
                percent=0, file="", error="", manifest=None)
    try:
        os.remove(flag)
    except Exception:
        pass
    try:
        shutil.rmtree(bak, ignore_errors=True)
    except Exception:
        pass
    log("upgrade OK -> %s" % version)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--zip", required=True)
    ap.add_argument("--version", required=True)
    a = ap.parse_args()
    try:
        ok = switch(a.root, a.zip, a.version)
        return 0 if ok else 1
    except Exception as e:
        log("FAILED: %s" % e)
        write_state(os.path.dirname(os.path.abspath(a.root)),
                    status="error", error=str(e)[:200], file="")
        try:
            os.remove(os.path.join(os.path.dirname(os.path.abspath(a.root)), FLAG_NAME))
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
