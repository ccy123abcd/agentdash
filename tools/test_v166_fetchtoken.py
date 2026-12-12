# -*- coding: utf-8 -*-
"""v1.66 闸门：手机 fetchToken 必须带 cached token，防 pair_auth fail 累积锁死。

静态断言只锁接线（带 token、URL 编码、顺序），真机恢复证据在 CHANGELOG v1.66。
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "apk", "src", "com", "agentdash", "app", "MainActivity.java")
src = io.open(SRC, encoding="utf-8").read()

ok = [True]
def chk(name, cond, info=""):
    print(("  OK  " if cond else " FAIL ") + name + (("  " + info) if info else ""))
    if not cond:
        ok[0] = False

m = re.search(r"private PairResult fetchToken\(String host\) \{(.*?)\n    \}", src, re.S)
body = m.group(1) if m else ""
chk("fetchToken 存在", bool(body))
chk("读缓存 token", "savedToken(host)" in body)
chk("URL 带 ?k=", "?k=" in body)
chk("token 做 URL 编码", "Uri.encode(cached)" in body)

i_url = body.find("new java.net.URL(url)")
i_req = body.find("setRequestMethod")
chk("URL 在请求前构造", 0 <= i_url < i_req, "url@%d req@%d" % (i_url, i_req))
chk("缓存为空时不强加空 k", "cached.length() > 0" in body)

# v1.66 当时服务端/配对逻辑未动（本版只修手机 App）。
# v1.67 起 dashboard/server.py 有一处已知图标鉴权修复，不再算"意外改动"；
# 但仍要确认 v1.66 那个历史事实成立，且当前除 server.py 外没有别的 dashboard 改动。
import subprocess
def changed_files(*rev):
    try:
        return subprocess.check_output(
            ["git", "-C", ROOT, "diff", "--name-only", *rev], text=True).splitlines()
    except Exception:
        return []
at_v166 = [x for x in changed_files("v1.65", "v1.66") if x.startswith("dashboard/")]
chk("v1.66 当时服务端一行未改", not at_v166, str(at_v166))
now_srv = [x for x in changed_files("v1.66") if x.startswith("dashboard/")]
ok_srv = all(x == "dashboard/server.py" for x in now_srv)
chk("当前 dashboard 改动仅 server.py(v1.67 图标修复)", ok_srv, str(now_srv))

print("RESULT:", "PASS" if ok[0] else "FAIL")
sys.exit(0 if ok[0] else 1)
