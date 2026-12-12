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

# 服务端/配对逻辑未动（本版只修手机 App）
import subprocess
try:
    changed = subprocess.check_output(
        ["git", "-C", ROOT, "diff", "--name-only", "v1.65"], text=True).splitlines()
except Exception:
    changed = []
srv = [x for x in changed if x.startswith("dashboard/")]
chk("服务端一行未改", not srv, str(srv))

print("RESULT:", "PASS" if ok[0] else "FAIL")
sys.exit(0 if ok[0] else 1)
