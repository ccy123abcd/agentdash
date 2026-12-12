# -*- coding: utf-8 -*-
"""v1.67 闸门：_authed_any 必须先查 ?k=，避免图标请求污染 pair_auth fail 计数。"""
import io, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
src = io.open(os.path.join(ROOT, "dashboard", "server.py"), encoding="utf-8").read()
ok = [True]
def chk(n, c, i=""):
    print(("  OK  " if c else " FAIL ") + n + (("  " + i) if i else ""))
    if not c: ok[0] = False

m = re.search(r"def _authed_any\(self, query\):(.*?)\n    def ", src, re.S)
body = m.group(1) if m else ""
chk("_authed_any 存在", bool(body))
i_k = body.find('parse_qs(query).get("k"')
i_auth = body.find("self._authed()")
chk("先查 ?k= 再 _authed", 0 <= i_k < i_auth, "k@%d authed@%d" % (i_k, i_auth))
chk("?k= 命中直接 return True",
    re.search(r'==\s*TOKEN\s*:\s*return True', body, re.S) is not None)
chk("无 ?k= 时才 _authed", body.count("self._authed()") == 1)
# 确认没引入诊断残留
chk("无诊断残留", "diag2.log" not in src and "diag_access.log" not in src)
print("RESULT:", "PASS" if ok[0] else "FAIL")
sys.exit(0 if ok[0] else 1)
