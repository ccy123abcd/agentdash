# -*- coding: utf-8 -*-
"""v1.04：绿色 ZIP 版的更新引擎（只做检查 / 下载 / 校验 / 暂存）。

边界（用户 2026-11-21 拍板）：
- 不静默升级：下载只在用户点确认后启动；真正切目录由 updater_worker.py 执行。
- 不下载任何未校验的包：sha256 + size 双验，缺字段一律拒绝。
- 只认白名单 HTTPS 直链（update_check._safe_download），不接受请求参数里的 URL。

状态放安装目录的**父目录** `AgentDash-Updates/state.json`，这样升级换目录后
状态还在；日志仍在 ROOT/logs/updater.log。
"""
import hashlib
import json
import os
import threading
import time
import urllib.request

import desktop_page
import update_check

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PARENT = os.path.dirname(ROOT)
UPDATE_DIR = os.path.join(PARENT, "AgentDash-Updates")
STATE_PATH = os.path.join(UPDATE_DIR, "state.json")

_LOCK = threading.Lock()
_BUSY = False
_CHECK_CACHE = {"at": 0.0, "url": None}
_STATE = {
    "status": "idle", "current": "", "latest": "", "percent": 0,
    "file": "", "downloaded": 0, "size": 0, "error": "",
    "checked_at": 0, "ts": 0, "manifest": None,
}


def _load():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            _STATE.update(d)
    except Exception:
        pass
    _STATE["current"] = desktop_page.package_version()


def _write(**kw):
    global _STATE
    with _LOCK:
        s = dict(_STATE)
        s.update(kw)
        s["ts"] = int(time.time())
        _STATE = s
        try:
            os.makedirs(UPDATE_DIR, exist_ok=True)
            tmp = STATE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(s, f, ensure_ascii=False, indent=1)
            os.replace(tmp, STATE_PATH)
        except Exception:
            pass


def state():
    """返回给托盘 / 设置页的只读快照。"""
    s = dict(_STATE)
    s["current"] = desktop_page.package_version()
    s["busy"] = _BUSY
    return s


def check(url=None, force=False):
    """检查官网清单。返回 state()；清单坏/断网一律 status=unavailable。"""
    key = url or update_check.MANIFEST_URL
    now = time.time()
    if (not force and _CHECK_CACHE["url"] == key
            and now - _CHECK_CACHE["at"] < 300
            and _STATE.get("status") in ("available", "latest", "unavailable")):
        return state()
    try:
        m = update_check.manifest(url)
    except Exception as e:
        _write(status="unavailable", error=str(e)[:200],
               latest="", manifest=None, checked_at=int(time.time()))
        _CHECK_CACHE.update(at=time.time(), url=key)
        return state()
    cur = desktop_page.package_version()
    lv = update_check._vtuple(cur)
    rv = update_check._vtuple(m["version"])
    has = bool(lv and rv and rv > lv)
    _write(status="available" if has else "latest", latest=m["version"],
           manifest=m, error="", checked_at=int(time.time()), percent=0)
    _CHECK_CACHE.update(at=time.time(), url=key)
    return state()


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def staged():
    """已下载且校验通过的 zip 路径；没有就返回空串。"""
    m = _STATE.get("manifest") or {}
    fn = m.get("filename") or ""
    p = os.path.join(UPDATE_DIR, fn) if fn else ""
    if not p or not os.path.isfile(p):
        return ""
    try:
        if os.path.getsize(p) != int(m.get("size", 0)):
            return ""
        if _sha256(p) != str(m.get("sha256", "")).lower():
            return ""
    except Exception:
        return ""
    return p


def start_download():
    """启动后台下载线程；已在下载或没有有效清单时返回 False。"""
    global _BUSY
    with _LOCK:
        if _BUSY or _STATE.get("status") not in ("available", "downloaded", "error"):
            return False
        m = _STATE.get("manifest") or {}
        if not m.get("download_url") or not m.get("sha256"):
            return False
        _BUSY = True
    threading.Thread(target=_download_worker, args=(m,), daemon=True).start()
    return True


def _download_worker(m):
    global _BUSY
    part = os.path.join(UPDATE_DIR, m["filename"] + ".part")
    final = os.path.join(UPDATE_DIR, m["filename"])
    try:
        os.makedirs(UPDATE_DIR, exist_ok=True)
        if os.path.isfile(final) and os.path.getsize(final) == int(m["size"]) \
                and _sha256(final) == str(m["sha256"]).lower():
            _write(status="downloaded", percent=100, file=final, error="")
            return
        req = urllib.request.Request(
            m["download_url"],
            headers={"User-Agent": update_check._UA, "Accept": "application/zip"})
        got = 0
        total = int(m["size"])
        with urllib.request.urlopen(req, timeout=30) as r, open(part, "wb") as f:
            try:
                total = int(r.headers.get("Content-Length") or total)
            except (TypeError, ValueError):
                pass
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                _write(status="downloading", percent=min(99, got * 100 // max(total, 1)),
                       downloaded=got, size=total, error="")
        if got != int(m["size"]):
            raise ValueError("size mismatch: %d != %d" % (got, int(m["size"])))
        if _sha256(part) != str(m["sha256"]).lower():
            raise ValueError("sha256 mismatch")
        os.replace(part, final)
        _write(status="downloaded", percent=100, file=final, downloaded=got,
               size=int(m["size"]), error="")
    except Exception as e:
        try:
            if os.path.isfile(part):
                os.remove(part)
        except Exception:
            pass
        _write(status="error", error=str(e)[:200], file="")
    finally:
        with _LOCK:
            _BUSY = False


def mark_installing():
    """切换 worker 已拉起，UI 不要再让用户点第二次安装。"""
    _write(status="installing", error="")


def forget_download():
    """清掉已暂存包（升级完成后调用），状态回到 latest。"""
    m = _STATE.get("manifest") or {}
    p = os.path.join(UPDATE_DIR, m.get("filename") or "") if m.get("filename") else ""
    try:
        if p and os.path.isfile(p):
            os.remove(p)
    except Exception:
        pass
    _write(status="latest", percent=0, file="", error="")


_load()

if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    if cmd == "check":
        print(json.dumps(check(), ensure_ascii=False, indent=1))
    elif cmd == "download":
        print("started:", start_download())
    else:
        print(json.dumps(state(), ensure_ascii=False, indent=1))
