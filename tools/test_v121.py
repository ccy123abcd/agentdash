# -*- coding: utf-8 -*-
"""v1.21 回归：审批弹窗队列去重 / 按服务端状态剪枝。

背景（2026-11-29 真机取证时抓到）：
    `pollApprovals()` 把服务端返回的 pending 审批**无条件 push** 进队列，没有按 id 去重。
    中继是 Cloudflare D1，读有可能比写慢一拍：刚在手机上点完「总是允许」、服务端已经
    是 decided，下一次轮询（3 秒后）仍可能读回 status=pending，于是这条已决审批被
    **重新弹出来**；队列里还会堆同一 id 的副本（界面上显示「还有 7 条待审批」，
    其实服务端只有 1 条 pending）。
    后果：用户再点按钮只会一直 409，弹窗卡死在一条死单上，只能等 TTL 到点。

本测试（静态为主，线上只在服务在线时跑一条）：
  1. APPROVAL_SEEN 去重集合存在，且在 push 前判断。
  2. 队列有上限，不会无限增长。
  3. 每轮轮询按服务端 status 剪掉非 pending 的队列项与当前弹窗。
  4. 原有的「只弹 pending 且未过期」逻辑没被改坏。
  5. 三个按钮的绑定没被改坏。
  6. 线上：/api/approval/poll 仍返回 ok（服务在线时）。
"""
import io
import json
import os
import re
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(ROOT, "dashboard", "index.html")

ROWS = []


def check(name, cond, detail=""):
    ROWS.append((name, bool(cond), detail))
    print(("  [OK] " if cond else "  [FAIL] ") + name
          + (("  -> " + detail) if detail and not cond else ""))


def read(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


html = read(INDEX)


def seg(start, end, src=None):
    """取两个标记之间的片段，找不到就返回空串。"""
    s = src if src is not None else html
    i = s.find(start)
    if i < 0:
        return ""
    j = s.find(end, i)
    return s[i:(j if j > 0 else len(s))]


poll = seg("async function pollApprovals(){", "function showNextApproval(){")
decide = seg("async function decideApproval(decision){", "function wireApprovals(){")

print("=" * 60)
print("v1.21 回归：审批弹窗队列去重 / 剪枝")
print("=" * 60)

# ---- 1. 去重集合 ----
check("APPROVAL_SEEN 去重集合已声明", "const APPROVAL_SEEN = new Set();" in html)
check("入队前按 id 去重", "if (APPROVAL_SEEN.has(a.id)) continue;" in poll)
check("跳过正在显示的那条", "APPROVAL_CURRENT && APPROVAL_CURRENT.id === a.id" in poll)
check("入队时记入 SEEN", "APPROVAL_SEEN.add(a.id);" in poll)

# ---- 2. 队列上限 ----
check("队列有上限常量", "APPROVAL_MAX_QUEUE" in html)
check("超限不再入队", "APPROVAL_QUEUE.length >= APPROVAL_MAX_QUEUE" in poll)

# ---- 3. 按服务端状态剪枝 ----
check("按 id 建状态表", "const byId = {};" in poll)
check("队列剪掉非 pending 项", "APPROVAL_QUEUE.filter(" in poll)
check("当前弹窗被服务端判定后自动收起",
      "if (s && s !== 'pending')" in poll and "$('appr').classList.remove('on');" in poll)
check("收起时清掉倒计时定时器", "clearTimeout(APPROVAL_CURRENT._timer);" in poll)

# ---- 4. 原有筛选逻辑没被改坏 ----
check("仍只弹 pending", "a.status !== 'pending'" in poll)
check("仍校验未过期", "(Number(a.expires_at) || 0) <= now" in poll)
check("cursor 仍按 created_at 前进", "if (created > APPROVAL_CURSOR) APPROVAL_CURSOR = created;" in poll)

# ---- 5. 按钮绑定 ----
check("允许一次 -> allow-once", "bind('apprOnce', 'allow-once');" in html)
check("总是允许 -> allow-always", "bind('apprAlways', 'allow-always');" in html)
check("拒绝 -> deny", "bind('apprDeny', 'deny');" in html)
check("决定后仍会推进队列", "setTimeout(showNextApproval, 250);" in decide)

# ---- 6. 线上（服务不在线就跳过，不算失败）----
try:
    cfg = json.loads(read(os.path.join(ROOT, "dashboard", "apps.json")))
    tok = (cfg.get("token") or "").strip()
    req = urllib.request.Request("http://127.0.0.1:8865/api/approval/poll?since=0")
    if tok:
        req.add_header("X-Token", tok)
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.loads(r.read().decode("utf-8", "ignore"))
    check("线上 /api/approval/poll 返回 ok", j.get("ok") is True, str(j)[:120])
    aps = j.get("approvals") or []
    ids = [a.get("id") for a in aps]
    check("服务端返回的 id 无重复（按 id 去重的前提成立）",
          len(ids) == len(set(ids)), "%d 条 / %d 个唯一 id" % (len(ids), len(set(ids))))
except Exception as e:
    print("  [SKIP] 线上校验（服务未启动）:", str(e)[:80])

ok = sum(1 for _, c, _ in ROWS if c)
bad = len(ROWS) - ok
print("\n" + "=" * 60)
print("%d passed, %d failed" % (ok, bad))
print("=" * 60)
raise SystemExit(0 if bad == 0 else 1)
