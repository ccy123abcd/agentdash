#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v1.13：AI 审批弹窗 —— 电脑端同源代理（手机 WebView 不直连 Worker）。

为什么需要这层代理：
  * Worker（agentdash-license）的 CORS 只放行 https://aivaultpro.com，
    手机 WebView 从 http://<PC-IP>:8865 直接 fetch 会被浏览器拦。
  * 审批端点是公开无鉴权的，但走电脑端同源转发还能统一 UA、超时、错误处理，
    且将来若 Worker 加鉴权，token 只放电脑端、不进 APK（红线）。
  * 本模块只转发「审批请求 / 决定」，绝不执行命令或任意代码（红线）。

契约（Morty 2026-11-28 上线，已线上实测）：
  BASE = https://agentdash-license.ccy123abcd.workers.dev/api/agentdash/approvals
  GET  ?since=<unix>            -> {"approvals":[{id,agent,title,description,status,
                                   decision,requested_at,expires_at,decided_at,created_at}]}
  POST /                        -> 201 建审批 {id,agent,title,description,requested_at,expires_at}
  POST /:id/decision {decision,decided_at}  -> 200；过期 410；已决 409；id 重复 409
  120s 超时由服务端判（expires_at 到点 status=expired / decision=deny），客户端不自行改判。
  decision ∈ allow-once|allow-always|deny；agent ∈ openclaw|hermes|claude。
"""
import json
import time
import urllib.parse
import urllib.request
import urllib.error

BASE = "https://agentdash-license.ccy123abcd.workers.dev/api/agentdash/approvals"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TIMEOUT = 15
VALID_DECISIONS = ("allow-once", "allow-always", "deny")
VALID_AGENTS = ("openclaw", "hermes", "claude")


def _request(path="", method="GET", body=None):
    url = BASE + path
    data = None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode("utf-8", "ignore")
            try:
                return r.status, json.loads(raw) if raw else {}
            except Exception:
                return r.status, {"raw": raw[:500]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "ignore")
        try:
            return e.code, json.loads(raw) if raw else {}
        except Exception:
            return e.code, {"error": raw[:300]}
    except Exception as e:
        return 0, {"error": str(e)}


def poll(since=0):
    """拉 since 之后的审批（含 pending / decided / expired）。失败返回空列表 + error。"""
    try:
        since = int(since)
    except (TypeError, ValueError):
        since = 0
    code, data = _request("?" + urllib.parse.urlencode({"since": since}))
    if code == 200 and isinstance(data, dict):
        return {"ok": True, "approvals": data.get("approvals") or [], "since": since}
    return {"ok": False, "approvals": [], "error": (data.get("error") or "http %s" % code),
            "since": since}


def decide(approval_id, decision):
    """提交决定。decision 只收三种；过期 410 / 已决 409 原样回传。"""
    if decision not in VALID_DECISIONS:
        return {"ok": False, "error": "invalid_decision"}
    if not approval_id or not str(approval_id).replace("-", "").isalnum():
        return {"ok": False, "error": "invalid_id"}
    code, data = _request("/%s/decision" % urllib.parse.quote(str(approval_id), safe=""),
                          "POST", {"decision": decision, "decided_at": int(time.time())})
    if code in (200, 201):
        return {"ok": True, "approval": data}
    return {"ok": False, "code": code, "error": (data.get("error") or "http %s" % code)}


def create_test(title=None, description=None, agent="openclaw", ttl_seconds=120):
    """建一条测试审批（验收用；直接走公开 POST /approvals）。"""
    if agent not in VALID_AGENTS:
        agent = "openclaw"
    body = {
        "id": "wb-test-%d-%s" % (int(time.time()),
                                  "".join(str(int(time.time() * 1000))[-6:])),
        "agent": agent,
        "title": (title or "AgentDash 审批联调测试")[:100],
        "description": (description or "这是一条测试审批：请在手机上点「允许一次 / 总是允许 / 拒绝」验证链路。")[:500],
        "requested_at": int(time.time()),
        "expires_at": int(time.time()) + max(10, min(3600, int(ttl_seconds or 120))),
    }
    code, data = _request("", "POST", body)
    if code in (200, 201):
        return {"ok": True, "approval": data}
    return {"ok": False, "code": code, "error": (data.get("error") or "http %s" % code)}
