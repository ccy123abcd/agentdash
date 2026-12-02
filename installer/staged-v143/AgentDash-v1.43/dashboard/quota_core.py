#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v1.13：AI 额度面板 —— 用户自填 API key 查各家余额。

设计（用户 2026-11-28 拍板：「不同用户应该不一样，让用户自己提供 API」）：
  * 每个用户填自己的 DeepSeek / OpenRouter API key，存在本机 apps.json 运行态
    （跟 token 一样，首启本机生成/用户填，**绝不进分发包/仓库/APK**）。
  * key 只放电脑端进程，由 server 代理查询，绝不下发到手机前端、不写日志。
  * 查不到 / 未配置 / 报错都如实显示，不编造额度数字。
  * Labor 额度（Worker /api/quotas 需 Bearer token）等 Morty 在 Worker 加只读代理后接，
    本模块预留 labor 段，未配置代理前返回 configured=false。

接口：
  DeepSeek   GET https://api.deepseek.com/user/balance         Bearer <key>
             -> {is_available, balance_infos:[{currency,total_balance,granted_balance,topped_up_balance}]}
  OpenRouter GET https://openrouter.ai/api/v1/auth/key         Bearer <key>
             -> {data:{limit,usage,is_free_tier,...}}  limit=null 表示不限额
"""
import json
import os
import threading
import time
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG_PATH = os.path.join(ROOT, "dashboard", "apps.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
REFRESH_SEC = 300          # 5 分钟查一次（额度不是秒级变化，别刷爆人家 API）
TIMEOUT = 15

_lock = threading.Lock()
_started = False
_cache = {"ts": 0, "providers": {}}


def _load_cfg():
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _get(url, key):
    req = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + key, "User-Agent": UA,
        "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception as e:
        return 0, {"error": str(e)}


def _deepseek(key):
    code, d = _get("https://api.deepseek.com/user/balance", key)
    if code != 200:
        return {"ok": False, "error": "http %s" % code if code else d.get("error", "network")}
    infos = []
    for b in (d.get("balance_infos") or []):
        infos.append({
            "currency": b.get("currency", ""),
            "total": b.get("total_balance"),
            "granted": b.get("granted_balance"),
            "topped_up": b.get("topped_up_balance"),
        })
    return {"ok": True, "available": bool(d.get("is_available")), "balances": infos}


def _openrouter(key):
    code, d = _get("https://openrouter.ai/api/v1/auth/key", key)
    if code != 200:
        return {"ok": False, "error": "http %s" % code if code else d.get("error", "network")}
    data = d.get("data") or d
    limit, usage = data.get("limit"), data.get("usage")
    remaining = None
    pct = None
    try:
        if limit is not None:
            remaining = round(float(limit) - float(usage or 0), 2)
            pct = round((float(usage or 0) / float(limit)) * 100, 1) if float(limit) else 0
    except (TypeError, ValueError):
        pass
    return {"ok": True, "limit": limit, "usage": usage,
            "remaining": remaining, "used_pct": pct,
            "currency": "USD", "unlimited": limit is None}


def refresh():
    cfg = _load_cfg()
    keys = cfg.get("api_keys") or {}
    out = {"ts": int(time.time()), "providers": {}}
    # DeepSeek
    dk = str(keys.get("deepseek") or "").strip()
    if not dk:
        out["providers"]["deepseek"] = {"configured": False, "label": "DeepSeek"}
    else:
        r = _deepseek(dk)
        r["configured"] = True
        r["label"] = "DeepSeek"
        out["providers"]["deepseek"] = r
    # OpenRouter
    ok = str(keys.get("openrouter") or "").strip()
    if not ok:
        out["providers"]["openrouter"] = {"configured": False, "label": "OpenRouter"}
    else:
        r = _openrouter(ok)
        r["configured"] = True
        r["label"] = "OpenRouter"
        out["providers"]["openrouter"] = r
    # Labor：等 Morty 在 Worker 加只读代理（服务端存 token）；未配置不显示
    out["providers"]["labor"] = {
        "configured": False, "label": "Labor",
        "note": "需服务端只读代理，客户端不放 token",
    }
    with _lock:
        _cache.clear()
        _cache.update(out)


def collect():
    with _lock:
        return json.loads(json.dumps(_cache, ensure_ascii=False))


def _loop():
    while True:
        try:
            refresh()
        except Exception:
            pass
        time.sleep(REFRESH_SEC)


def start_watcher():
    global _started
    if _started:
        return
    _started = True
    refresh()   # 同步首采，避免首屏空
    threading.Thread(target=_loop, name="quota", daemon=True).start()
