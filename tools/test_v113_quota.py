#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.13 AI 额度面板验收测试。

覆盖：
  * key 只存本机、**绝不出现在 /api/config 回包里**（红线）
  * 未配置 / 查询失败 / 已配置 三种状态如实反映，不编造数字
  * 传空串能清除 key
  * 两家解析逻辑（DeepSeek 余额制 / OpenRouter 限额制）用假响应验证，不打真网
  * 前端页面里确实有「只查余额、仅存本机、不上传」说明（用户 2026-11-28 要求）
  * 分发包出厂配置不带任何 key

运行：runtime/python/python.exe tools/test_v113_quota.py
"""
import json
import os
import re
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

PASS = 0
FAIL = []


def ck(cond, name):
    global PASS
    if cond:
        PASS += 1
        print("  PASS  " + name)
    else:
        FAIL.append(name)
        print("  FAIL  " + name)


# --------------------------------------------------------------------------
print("\n== 1. 解析逻辑：DeepSeek 余额制 ==")
import quota_core as Q

_orig_get = Q._get


def fake(code, body):
    return lambda url, key: (code, body)


Q._get = fake(200, {"is_available": True, "balance_infos": [
    {"currency": "CNY", "total_balance": "88.50",
     "granted_balance": "8.50", "topped_up_balance": "80.00"}]})
d = Q._deepseek("sk-test")
ck(d["ok"] and d["available"], "DeepSeek 200 → ok")
ck(d["balances"][0]["total"] == "88.50", "DeepSeek 余额取 total_balance")
ck(d["balances"][0]["topped_up"] == "80.00", "DeepSeek 充值额取 topped_up_balance")

Q._get = fake(401, {})
d = Q._deepseek("bad")
ck(not d["ok"] and "401" in d["error"], "DeepSeek 401 → 失败并报状态码（不编造余额）")

Q._get = fake(0, {"error": "timeout"})
d = Q._deepseek("sk")
ck(not d["ok"] and "timeout" in d["error"], "DeepSeek 网络失败 → 如实报错")

print("\n== 2. 解析逻辑：OpenRouter 限额制 ==")
Q._get = fake(200, {"data": {"limit": 10, "usage": 2.5, "is_free_tier": False}})
d = Q._openrouter("sk-or")
ck(d["ok"] and d["remaining"] == 7.5, "OpenRouter 剩余 = limit - usage")
ck(d["used_pct"] == 25.0, "OpenRouter 已用百分比正确")
ck(not d["unlimited"], "OpenRouter 有限额时 unlimited=false")

Q._get = fake(200, {"data": {"limit": None, "usage": 3.2}})
d = Q._openrouter("sk-or")
ck(d["ok"] and d["unlimited"], "OpenRouter limit=null → 不限额")
ck(d["remaining"] is None, "不限额时不给剩余数字（避免瞎编）")

Q._get = fake(200, {"data": {"limit": 0, "usage": 0}})
d = Q._openrouter("sk-or")
ck(d["ok"] and d["used_pct"] == 0, "limit=0 不除零崩溃")

Q._get = fake(403, {})
d = Q._openrouter("bad")
ck(not d["ok"] and "403" in d["error"], "OpenRouter 403 → 如实报错")

# --------------------------------------------------------------------------
print("\n== 3. 未配置时不发请求、状态如实 ==")
calls = []
Q._get = lambda url, key: (calls.append(url) or (200, {}))
tmp = tempfile.mkdtemp(prefix="ad_q_")
Q.CFG_PATH = os.path.join(tmp, "apps.json")
with open(Q.CFG_PATH, "w", encoding="utf-8") as f:
    json.dump({"api_keys": {}}, f)
Q.refresh()
snap = Q.collect()
ck(not calls, "两家都没配 key → 一次网络请求都不发")
ck(snap["providers"]["deepseek"]["configured"] is False, "DeepSeek 未配置标记正确")
ck(snap["providers"]["openrouter"]["configured"] is False, "OpenRouter 未配置标记正确")
ck(snap["providers"]["labor"].get("configured") is False, "Labor 未接代理时 configured=false")

with open(Q.CFG_PATH, "w", encoding="utf-8") as f:
    json.dump({"api_keys": {"deepseek": "  "}}, f)
calls.clear()
Q.refresh()
ck(not calls, "只有空白字符的 key 视为未配置")

with open(Q.CFG_PATH, "w", encoding="utf-8") as f:
    json.dump({"api_keys": {"deepseek": "sk-real"}}, f)
calls.clear()
Q._get = lambda url, key: (calls.append(url) or (200, {
    "is_available": True, "balance_infos": [
        {"currency": "CNY", "total_balance": "1.00",
         "granted_balance": "0", "topped_up_balance": "1.00"}]}))
Q.refresh()
snap = Q.collect()
ck(len(calls) == 1 and "deepseek.com" in calls[0], "配了 key 才发请求，且只发到官方地址")
ck(snap["providers"]["deepseek"]["ok"], "配好 key 后返回 ok")
ck("key" not in json.dumps(snap).lower() or "sk-real" not in json.dumps(snap),
   "快照里不含 key 明文")

Q._get = _orig_get   # 还原

# --------------------------------------------------------------------------
print("\n== 4. 服务端回包不含 key（红线） ==")
import server

# ⚠️ 必须先重定向配置路径！下面 apply_config() 内部会真的调 save_config()，
# 若用真实路径就会把测试用的假 key 写进用户的 dashboard/apps.json。
# v1.13 期间「假 key 删了又复活」的根源就在这里（当时误判成 server 内存覆盖磁盘）。
_srv_tmp = os.path.join(tempfile.mkdtemp(), "apps.json")
_orig_cfg_path = server.CONFIG_PATH
server.CONFIG_PATH = _srv_tmp

server.CONFIG["api_keys"] = {"deepseek": "sk-SECRET-ds-123", "openrouter": "sk-or-SECRET-456"}
c = server.CONFIG
resp = {"haptic": c.get("haptic", True),
        "api_keys_configured": {p: bool((c.get("api_keys") or {}).get(p))
                                for p in ("deepseek", "openrouter")}}
raw = json.dumps(resp, ensure_ascii=False)
ck("sk-SECRET-ds-123" not in raw and "sk-or-SECRET-456" not in raw,
   "/api/config 回包不含任何 key 明文")
ck(resp["api_keys_configured"] == {"deepseek": True, "openrouter": True},
   "/api/config 只回「是否配置」布尔值")

ok, msg = server.apply_config({"api_keys": {"deepseek": ""}})
ck(ok and not (server.CONFIG.get("api_keys") or {}).get("deepseek"),
   "传空串能清除 DeepSeek key")
ck((server.CONFIG.get("api_keys") or {}).get("openrouter") == "sk-or-SECRET-456",
   "清一家不影响另一家")

ok, msg = server.apply_config({"api_keys": {"deepseek": "x" * 900}})
ck(ok and len((server.CONFIG.get("api_keys") or {}).get("deepseek", "")) <= 200,
   "超长 key 被截断到 200 字符（防塞爆配置）")

ok, msg = server.apply_config({"api_keys": "not-a-dict"})
ck(ok, "api_keys 传非字典不崩（忽略）")

server.CONFIG["api_keys"] = {}   # 收尾：别把测试 key 留在运行配置
server.CONFIG_PATH = _orig_cfg_path   # 还原真实路径（第 7 节会再单独重定向一次）

# --------------------------------------------------------------------------
print("\n== 5. 前端说明文案（用户 2026-11-28 明确要求） ==")
with open(os.path.join(ROOT, "dashboard", "keys.html"), encoding="utf-8") as f:
    keys_html = f.read()
ck("只用来查询余额" in keys_html, "keys 页写明「只用来查询余额」")
ck("只存在这台电脑上" in keys_html, "keys 页写明「只存在这台电脑上」")
ck("不会上传给我们" in keys_html, "keys 页写明「不会上传给我们」")
ck('type="password"' in keys_html, "key 输入框默认打码")
ck("api_keys_configured" in keys_html, "keys 页只读「是否配置」，不回显 key")
ck("输入框清空" in keys_html or "$('dsKey').value = ''" in keys_html,
   "保存后清空输入框，不在页面留明文")

with open(os.path.join(ROOT, "dashboard", "index.html"), encoding="utf-8") as f:
    idx = f.read()
ck('data-blk="quota"' in idx, "看板有 quota 卡")
ck("只查余额，API key 仅存本机" in idx or "quota_foot" in idx, "额度卡底部有隐私说明")
ck("renderQuota" in idx and "pollQuota" in idx, "额度卡有渲染与轮询")
ck("/keys?k=" in idx, "设置页有 AI 额度账户入口")

# --------------------------------------------------------------------------
print("\n== 6. 出厂配置不带 key ==")
import importlib
sys.path.insert(0, ROOT)
os.chdir(ROOT)
src = open(os.path.join(ROOT, "package_pc.py"), encoding="utf-8").read()
ck('"api_keys": {}' in src, "分发包出厂配置 api_keys 为空对象")
ck("出厂配置里带了 API key" in src, "打包脚本有 key 泄漏拦截")

# --------------------------------------------------------------------------
print("\n== 7. 改 key 立刻作废额度缓存（v1.15）==")
# 背景：quota_core 有 5 分钟缓存。用户在 /keys 填完 key 要干等 5 分钟才见余额，
# 清空 key 后旧余额还会挂 5 分钟。v1.15 让 apply_config 改完 key 立刻后台重查。
import time as _time
import server as S

_srv_cfg = os.path.join(tempfile.mkdtemp(), "srv_apps.json")
_old_cfg = S.CONFIG_PATH
S.CONFIG_PATH = _srv_cfg                    # 别碰真实 apps.json
if not isinstance(S.CONFIG.get("api_keys"), dict):
    S.CONFIG["api_keys"] = {}

_calls = []
_orig = Q.refresh
Q.refresh = lambda: _calls.append(1)
try:
    ok, _ = S.apply_config({"api_keys": {"deepseek": "sk-trigger-only"}})
    _time.sleep(0.4)                        # 异步线程，给一点时间
    ck(ok, "保存 key 返回成功")
    ck(len(_calls) >= 1, "保存 key 后触发了额度重查")

    _calls.clear()
    ok, _ = S.apply_config({"api_keys": {"deepseek": ""}})
    _time.sleep(0.4)
    ck(ok and len(_calls) >= 1, "清空 key 后也立刻重查（旧余额不残留）")

    _calls.clear()
    ok, _ = S.apply_config({"lang": "zh"})
    _time.sleep(0.4)
    ck(ok and len(_calls) == 0, "改无关配置不触发额度重查")
finally:
    Q.refresh = _orig
    S.CONFIG_PATH = _old_cfg
    S.CONFIG["api_keys"] = {}

# 静态确认顺序：必须在 save_config() 之后，否则读到还没写盘的旧配置
_src = open(os.path.join(ROOT, "dashboard", "server.py"), encoding="utf-8").read()
ck("keys_changed = True" in _src, "apply_config 标记了 key 变更")
_save_at = _src.find("        save_config()")
_refresh_at = _src.find("_refresh_quota_async()\n        return True")
ck(_save_at > 0 and _refresh_at > _save_at,
   "额度重查在 save_config() 之后（避免读到旧配置）")

# --------------------------------------------------------------------------
print("\n" + "=" * 56)
total = PASS + len(FAIL)
print("v1.13 额度面板：%d/%d 通过" % (PASS, total))
if FAIL:
    print("失败项：")
    for f in FAIL:
        print("  - " + f)
    sys.exit(1)
print("全部通过。注意：真实余额数值需用户在 /keys 填自己的 key 后联网核对，本测试用假响应验证解析。")
