#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v1.13 第二块（AI 审批弹窗）验收：电脑端同源代理 + 手机弹窗契约。

真实调用 Morty 上线的 Worker（agentdash-license，无鉴权），覆盖：
  建测试审批 -> 轮询拉到 -> 提交决定 -> 重复决定 409 -> 非法决定被拒。
  同时验证 server.py 同源代理路由（手机 WebView CORS 不能直连 worker）。
真机点按结果单独记在 tools/v113-approval-test-record.json（待重启服务后人工点按）。
"""
import os
import sys
import json
import time
import threading
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
sys.path.insert(0, DASH)
import i18n                                          # noqa: E402
import approval_core as A                            # noqa: E402
import server                                        # noqa: E402
from http.server import ThreadingHTTPServer           # noqa: E402

PASS = FAIL = 0
ROWS = []


def ck(cond, name, expect=None, actual=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok   " + name)
    else:
        FAIL += 1
        print("  FAIL " + name)
    ROWS.append({"item": name, "expect": expect, "actual": actual, "pass": bool(cond)})


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


print("\n[1] Worker 契约：真实端到端")
r = A.poll(0)
ck(r.get("ok"), "GET ?since=0 拉列表", True, r.get("ok"))
t = A.create_test(title="WB 自动验收-允许一次", ttl_seconds=90)
ck(t.get("ok"), "POST 建测试审批", True, t.get("ok"))
aid = (t.get("approval") or {}).get("id")
ck(bool(aid), "返回 approval.id", "非空", aid)
ck((t.get("approval") or {}).get("status") == "pending", "新审批状态 pending",
   "pending", (t.get("approval") or {}).get("status"))
r2 = A.poll(int(time.time()) - 10)
ids = [a.get("id") for a in (r2.get("approvals") or [])]
ck(aid in ids, "轮询能拉到新审批", "含 " + str(aid), aid in ids)
d = A.decide(aid, "allow-once")
ck(d.get("ok") and (d.get("approval") or {}).get("status") == "decided",
   "allow-once 决定生效", "decided", (d.get("approval") or {}).get("status"))
ck((d.get("approval") or {}).get("decision") == "allow-once",
   "决定值回写 allow-once", "allow-once", (d.get("approval") or {}).get("decision"))
d2 = A.decide(aid, "deny")
ck(d2.get("ok") is False and d2.get("code") == 409, "重复决定返回 409", 409, d2.get("code"))
d3 = A.decide(aid, "rm -rf /")
ck(d3.get("ok") is False and d3.get("error") == "invalid_decision",
   "非法决定被拒（不执行命令）", "invalid_decision", d3.get("error"))

print("\n[2] 电脑端同源代理路由（隔离端口，不碰 8865/mic）")
srv = ThreadingHTTPServer(("127.0.0.1", 18770), server.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE = "http://127.0.0.1:18770"


def call(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"X-Token": server.TOKEN, "User-Agent": "v113-test"}
    if data:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with op.open(req, timeout=25) as r:
            return r.status, json.loads(r.read().decode("utf-8", "ignore"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8", "ignore"))
        except Exception:
            return e.code, {}


try:
    st, j = call("/api/approval/test", "POST", {"title": "WB 代理验收", "ttl_seconds": 90})
    ck(st == 200 and j.get("ok"), "POST /api/approval/test 同源代理", 200, st)
    aid2 = (j.get("approval") or {}).get("id")
    st, j2 = call("/api/approval/poll?since=%d" % (int(time.time()) - 10))
    ck(st == 200 and j2.get("ok"), "GET /api/approval/poll 同源代理", 200, st)
    ck(any(a.get("id") == aid2 for a in (j2.get("approvals") or [])),
       "代理轮询拉到新审批", True, any(a.get("id") == aid2 for a in (j2.get("approvals") or [])))
    st, j3 = call("/api/approval/decide", "POST", {"id": aid2, "decision": "allow-once"})
    ck(st == 200 and j3.get("ok"), "POST /api/approval/decide 同源代理", 200, st)
    st, j4 = call("/api/approval/decide", "POST", {"id": aid2, "decision": "deny"})
    ck(j4.get("code") == 409, "代理透传 409", 409, j4.get("code"))
    st, j5 = call("/api/approval/decide", "POST", {"id": aid2, "decision": "rm -rf /"})
    ck(j5.get("error") == "invalid_decision", "代理拒绝非法决定", "invalid_decision", j5.get("error"))
finally:
    srv.shutdown()

print("\n[3] 手机弹窗前端接线")
html = read("dashboard/index.html")
ck('id="appr"' in html, "审批弹窗 DOM")
for i in ("apprOnce", "apprAlways", "apprDeny"):
    ck('id="%s"' % i in html, "按钮 %s" % i)
ck("bind('apprOnce', 'allow-once')" in html, "允许一次 -> allow-once")
ck("bind('apprAlways', 'allow-always')" in html, "总是允许 -> allow-always")
ck("bind('apprDeny', 'deny')" in html, "拒绝 -> deny")
ck('function pollApprovals()' in html, "轮询函数")
ck('setInterval(pollApprovals, 3000)' in html, "3 秒轮询")
ck("if (!DESKTOP)" in html, "弹窗只在手机端")
ck("a.status === 'pending'" in html, "只弹 pending")
ck("Number(a.expires_at) || 0) > now" in html, "过期不弹（超时默认拒绝由服务端判）")
ck('/api/approval/poll?since=' in html, "轮询走同源代理")

print("\n[4] 中英文案 + 红线")
par = i18n.check_parity()
ck(not any(par.values()), "i18n check_parity 四项全空")
for k in ("appr_tag", "appr_once", "appr_always", "appr_deny",
          "appr_no_title", "appr_countdown", "appr_queue"):
    ck(k in i18n.UI_ZH and k in i18n.UI_EN, "i18n 键 %s 中英都有" % k)
core = read("dashboard/approval_core.py")
ck("import subprocess" not in core and "os.system" not in core,
   "审批核心不执行命令（红线）")
ck("VALID_DECISIONS = (\"allow-once\", \"allow-always\", \"deny\")" in core,
   "只收三种决定（红线）")
apk = read("apk/src/com/zombieold/agentdash/MainActivity.java")
ck("购买" not in apk and "open-buy" not in apk, "APK 无购买入口（红线）")

print("\n===== %d passed, %d failed =====" % (PASS, FAIL))

out = os.path.join(ROOT, "tools", "v113-approval-test-record.json")

# ⚠️ 人工取证不可被脚本重跑覆盖：phone 段（真机点按结果 + tap_evidence）只在
# 首次写入时给默认值；若记录已存在且其中 phone.manual_tap 已被填成实测内容，
# 一律原样保留。脚本只允许改写 rows / summary 这些机器可再生的部分。
prev_phone = None
try:
    with open(out, encoding="utf-8") as f:
        prev_phone = (json.load(f) or {}).get("phone")
except (OSError, ValueError):
    prev_phone = None

prev_tap = str((prev_phone or {}).get("manual_tap") or "")
if prev_phone and prev_tap and not prev_tap.startswith("待"):
    phone = prev_phone          # 保留真机取证（含 tap_evidence / known_limitation）
    note = "端到端真实调用线上 Worker；phone 段为已有真机取证，本次重跑原样保留。"
else:
    phone = {"model": "Google Pixel 3 XL", "adb_serial": "8AEY0JPP7",
             "manual_tap": "待重启 8865 加载新前端后点按验证；未重启时不冒充已测"}
    note = "端到端真实调用线上 Worker；真机点按为待办，不冒充已完成。"

record = {
    "version": "v1.13", "block": "ai-approval-dialog",
    "test_date": "2026-11-28",
    "endpoint": "https://agentdash-license.ccy123abcd.workers.dev/api/agentdash/approvals",
    "server_side": "Morty 建（agentdash-license Worker + D1），WB 只做客户端同源代理 + 手机弹窗",
    "phone": phone,
    "rows": ROWS,
    "summary": "%d passed, %d failed" % (PASS, FAIL),
    "note": note,
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(record, f, ensure_ascii=False, indent=2)
print("测试记录已写:", out)
sys.exit(1 if FAIL else 0)
