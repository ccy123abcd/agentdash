# -*- coding: utf-8 -*-
"""v0.41：轻量「有新版本」提示 —— 只提示，绝不自动更新。

用户 2026-11-10 拍板：「自动更新我们就不做了，就是跳出来一个提示就好了，
比如说我们官方网站有新版本，就提示用户自己跳转到官方网站去下载，
这样子也保持轻量，也不会有太多的 bug。」

设计边界（别越界，越界就会变回自动更新）：
- 只读一个公开 JSON 清单，比较版本号，返回一个官网链接。仅此而已。
- 不下载任何安装包、不写磁盘、不停进程、不覆盖文件、不改设置、不碰授权。
- 清单 URL 是**代码里的常量**，不接受任何请求参数 → 没有 SSRF 面。
- 清单里的跳转链接只认白名单域名，防清单被改后变成钓鱼页。
- 全程失败静默：断网 / 官网还没放清单（404）/ 超时 / 坏 JSON，
  都只是「检查不到」，前端整块不显示，绝不弹错误吓用户。
"""
import json
import re
import threading
import time
import urllib.request
from urllib.parse import urlparse

# 唯一信源：官网托管的小清单（几 KB，跟 Cloudflare Pages 25 MiB 单文件上限无关）。
# 上站之前这个地址 404 是正常的，页面会安静地不显示更新块，功能等于「未启用」。
MANIFEST_URL = "https://aivaultpro.com/downloads/latest.json"
# 清单没给 download_url 时的兜底：官网产品页（首页实际指向带 .html 的静态页）。
DEFAULT_PAGE = "https://aivaultpro.com/agentdash.html"
ALLOWED_HOSTS = ("aivaultpro.com", "www.aivaultpro.com",
                 "github.com", "www.github.com",
                 # v1.06：Morty 把更新包直链放 Google Drive，_safe_download 放行其下载域；
                 # 仍是 https + 精确域名，不放行任意子域/其它网盘。
                 "drive.usercontent.google.com")
# Cloudflare 会拦默认 Python-urllib UA（线上请求踩过的老坑），必须带浏览器 UA。
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TIMEOUT = 3.0
CACHE_TTL = 6 * 3600          # 6 小时内重复开页面不再打官网
MAX_BYTES = 8192              # 只该是几 KB，超了直接判坏

_LOCK = threading.Lock()
_CACHE = {}                   # url -> (expire_ts, result)


def _vtuple(v):
    """'v0.41' -> (0, 41, 0)；别的格式一律 None，宁可不提示也不误报。"""
    m = re.match(r"^v?(\d+)\.(\d+)(?:\.(\d+))?$", (v or "").strip())
    if not m:
        return None
    return tuple(int(x or 0) for x in m.groups())


def _safe_page(url):
    """清单被篡改时，跳转链接必须落在白名单 https 域名，否则回退官网产品页。"""
    try:
        p = urlparse(url)
    except Exception:
        return DEFAULT_PAGE
    if p.scheme != "https" or (p.hostname or "").lower() not in ALLOWED_HOSTS:
        return DEFAULT_PAGE
    return url


def _safe_download(url):
    """v1.04：包直链校验。只放行白名单域及其子域，避免清单被改成钓鱼下载。"""
    try:
        p = urlparse(url)
    except Exception:
        return ""
    if p.scheme != "https":
        return ""
    h = (p.hostname or "").lower()
    ok = (h in ALLOWED_HOSTS
          or h.endswith(".aivaultpro.com")
          or h.endswith(".githubusercontent.com"))
    return url if ok else ""


def manifest(url=None):
    """v1.04：取并校验更新清单，返回下载器需要的完整字段。

    老清单只有 version/download_url/note —— 那也能给「只提示」用（check 照旧），
    但**下载器必须**要 sha256/size/filename，缺一不可。任何异常都抛出，
    由调用方决定静默还是记录，不在本模块刷日志。
    """
    d = _fetch(url or MANIFEST_URL)
    v = str(d.get("version", "")).strip()
    if not _vtuple(v):
        raise ValueError("bad version")
    dl = _safe_download(str(d.get("download_url") or ""))
    if not dl:
        raise ValueError("bad download_url")
    sha = str(d.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("bad sha256")
    try:
        size = int(d.get("size"))
    except (TypeError, ValueError):
        raise ValueError("bad size")
    if size <= 0:
        raise ValueError("bad size")
    fn = str(d.get("filename") or "").strip()
    if not fn.endswith(".zip") or "/" in fn or "\\" in fn or fn in (".", ".."):
        raise ValueError("bad filename")
    return {"version": v, "download_url": dl, "sha256": sha,
            "size": size, "filename": fn,
            "note": str(d.get("note") or "")[:120],
            "page": _safe_page(dl)}


def _fetch(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": _UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        raw = r.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("manifest too large")
    d = json.loads(raw.decode("utf-8-sig", "ignore"))
    if not isinstance(d, dict):
        raise ValueError("bad manifest")
    return d


def check(local_version, url=None):
    """返回 {ok, has_update, current, latest, page, note, checked_at}。

    ok=False = 检查不到（404 / 断网 / 坏数据），前端整块隐藏即可，**不是错误**。
    url 参数只给离线打桩验证用；生产永远走 MANIFEST_URL 常量。
    """
    u = url or MANIFEST_URL
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(u)
        if hit and hit[0] > now and hit[1].get("current") == local_version:
            return dict(hit[1])

    out = {"ok": False, "has_update": False,
           "current": str(local_version or ""), "latest": "",
           "page": DEFAULT_PAGE, "note": "", "checked_at": int(now)}
    try:
        d = _fetch(u)
        latest = str(d.get("version", "")).strip()
        lv, rv = _vtuple(local_version), _vtuple(latest)
        if not lv or not rv:
            raise ValueError("bad version")
        out["ok"] = True
        out["latest"] = latest
        out["has_update"] = rv > lv
        out["page"] = _safe_page(str(d.get("download_url") or DEFAULT_PAGE))
        # 远端文本，前端必须用 textContent 赋值，不能 innerHTML。
        out["note"] = str(d.get("note") or "")[:120]
    except Exception:
        pass                       # 一律静默，绝不把异常抛到页面/日志刷屏

    with _LOCK:
        _CACHE[u] = (now + CACHE_TTL, dict(out))
    return out
