# -*- coding: utf-8 -*-
"""v1.65 WorkBuddy 钩子通用化闸门。

重点不是"我这台机器能用"，而是"别人不同用户名、不同安装目录也能用"：
  * 脚本在 dashboard/ 里（跟着分发包走，不在 tools/）；
  * command 由 __file__ / sys.executable 推导，不写死开发机路径；
  * 安装器只认自己的条目，幂等、可卸载、不碰别人的钩子；
  * 换 HOME 能指向另一个目录（模拟另一台机器）。
"""
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))


DASH = os.path.join(ROOT, "dashboard")
sys.path.insert(0, DASH)
import workbuddy_hook as H          # noqa: E402

# ---- 1. 随包分发 ----
ok("脚本在 dashboard/ 不在 tools/",
   os.path.isfile(os.path.join(DASH, "workbuddy_notify.py")) and
   not os.path.exists(os.path.join(ROOT, "tools", "workbuddy_notify.py")))
ok("安装模块在 dashboard/", os.path.isfile(os.path.join(DASH, "workbuddy_hook.py")))
src = open(os.path.join(DASH, "workbuddy_hook.py"), encoding="utf-8").read()
ok("command 不写死开发机路径",
   "E:/Projects" not in src and "E:\\Projects" not in src and "C:/Users" not in src)
ok("脚本路径从 __file__ 推导",
   "os.path.dirname(os.path.abspath(__file__))" in src)
ok("Python 路径用 sys.executable 兜底", "sys.executable" in src)
ok("Windows 路径转 Git Bash 正斜杠", 'replace("\\\\", "/")' in src)

# ---- 2. 模拟另一台机器：不同 HOME + 不同安装目录 ----
tmp = tempfile.mkdtemp(prefix="wbhook-")
fake_home = os.path.join(tmp, "Users", "OtherUser", ".workbuddy-ai")
os.makedirs(fake_home)
fake_settings = os.path.join(fake_home, "settings.json")
# 别人的原有钩子，必须原样保留
other = {"hooks": {"SessionStart": [{"hooks": [{
    "type": "command", "command": "echo other-user-hook", "description": "keep me"}]}]},
    "otherConfig": {"keep": True}}
with open(fake_settings, "w", encoding="utf-8") as f:
    json.dump(other, f, ensure_ascii=False, indent=2)

os.environ["WORKBUDDY_HOME"] = fake_home
try:
    p = H.paths()
    ok("HOME 覆盖生效", p["settings"] == fake_settings, p["settings"])
    cmd = H._command()
    ok("command 指向本机包内路径",
       os.path.join("dashboard", "workbuddy_notify.py").replace("\\", "/") in cmd, cmd)
    # 注意：在这台机器上 command 理应指向 E:/Projects —— 那是"动态算出的本机路径"，
    # 不是硬编码。要验的是它等于 ROOT 推导值，而不是某个写死的字面量。
    ok("command 等于本机推导值",
       ROOT.replace("\\", "/") in cmd and cmd.count('"') == 4, cmd)

    r = H.install()
    ok("异机安装成功", r.get("ok"), str(r.get("error")))
    cfg = json.load(open(fake_settings, encoding="utf-8"))
    ok("三个事件都注册", all(e in cfg["hooks"] for e in H.EVENTS))
    ok("别人的 SessionStart 原样保留",
       cfg["hooks"]["SessionStart"] == other["hooks"]["SessionStart"])
    ok("其它顶层配置保留", cfg.get("otherConfig") == {"keep": True})
    ok("路径自检通过", H.status()["ready"])
    ok("安装前有备份",
       any(n.startswith("settings.json.bak-agentdash-") for n in os.listdir(fake_home)))

    r2 = H.install()
    ok("二次安装幂等", r2.get("ok"))
    cfg2 = json.load(open(fake_settings, encoding="utf-8"))
    ok("事件条数不增长", all(len(cfg2["hooks"][e]) == 1 for e in H.EVENTS))

    ru = H.uninstall()
    ok("卸载成功", ru.get("ok"), str(ru))
    cfg3 = json.load(open(fake_settings, encoding="utf-8"))
    ok("卸载后只剩别人的钩子", list(cfg3["hooks"].keys()) == ["SessionStart"])
    ok("卸载后 ready=false", H.status()["ready"] is False)
finally:
    os.environ.pop("WORKBUDDY_HOME", None)
    shutil.rmtree(tmp, ignore_errors=True)

# ---- 3. 界面与中英同步 ----
html = open(os.path.join(DASH, "index.html"), encoding="utf-8").read()
ok("设置页有 WorkBuddy 卡片", 'id="wbCard"' in html)
ok("卡片走 data-i18n", 'data-i18n="set_sec_workbuddy"' in html)
ok("接入按钮绑事件", "wbInstall" in html and "addEventListener" in html)
srv = open(os.path.join(DASH, "server.py"), encoding="utf-8").read()
ok("服务端有三个接口",
   all(("/api/workbuddy/hook" + x) in srv for x in ("", "/install", "/uninstall")))

import i18n                                        # noqa: E402
p = i18n.check_parity()
ok("i18n 四项全空", not any(p.values()), str(p))
for k in ("set_sec_workbuddy", "wb_hook", "wb_connect", "wb_disconnect",
          "wb_state_on", "wb_state_off", "wb_state_partial", "wb_no_workbuddy",
          "wb_hint_on", "wb_hint_off", "wb_confirm_install", "wb_confirm_remove",
          "wb_ok_new_session", "wb_failed"):
    ok("文案中英都有: " + k, bool(i18n.UI_ZH.get(k)) and bool(i18n.UI_EN.get(k)))

# 界面里不许裸中文（注释除外）：只看新加的卡片块
card = html[html.find('id="wbCard"'):html.find('id="wbCard"') + 900]
naked = [ln for ln in card.splitlines()
         if ln.strip() and "data-i18n" not in ln and "<!--" not in ln
         and re.search(r"[\u4e00-\u9fff]", ln)]
ok("卡片内无裸中文", not naked, str(naked))

total = len(PASS) + len(FAIL)
print("=" * 60)
for n, d in FAIL:
    print("  [FAIL] %s | %s" % (n, d))
for n, d in PASS:
    print("  [OK] %s" % n)
print("=" * 60)
print("v1.65 WorkBuddy 通用化闸门：%d/%d 通过" % (len(PASS), total))
if FAIL:
    sys.exit(1)
