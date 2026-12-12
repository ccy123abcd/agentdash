# -*- coding: utf-8 -*-
"""v1.64 WorkBuddy 语音提示闸门：钩子注册表 + 事件分类映射。

只读源码 + 本机 settings.json，不联网、不改配置。
"""
import importlib.util
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))


script = io.open(os.path.join(ROOT, "dashboard", "workbuddy_notify.py"),
                 encoding="utf-8").read()

# 只发本机、token 运行时读、不写死密钥
ok("只 POST 127.0.0.1", "http://127.0.0.1:%d/api/events" in script)
ok("token 运行时从 apps.json 读", "apps.json" in script and "_token()" in script)
ok("不写死 token", "X-Token" in script and "TOKEN = \"" not in script)
ok("端口跟随 .port", '"..", ".port"' in script.replace("os.path.join(DASH, \".port\")", '"..", ".port"') or
   "os.path.join(DASH, \".port\")" in script)
ok("source 是 WORKBUDDY", 'SOURCE = "WORKBUDDY"' in script)
ok("失败不影响钩子本体", "sys.exit(0)" in script)

# 事件映射：直接调模块的纯函数，不发网络
spec = importlib.util.spec_from_file_location(
    "wb_notify", os.path.join(ROOT, "dashboard", "workbuddy_notify.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

k, _ = mod._kind({"hook_event_name": "Stop", "stop_hook_active": False})
ok("Stop -> done", k == "done", k)
k, _ = mod._kind({"hook_event_name": "Stop", "stop_hook_active": True})
ok("stop_hook_active 不播报", k == "", k)
k, _ = mod._kind({"hook_event_name": "PermissionRequest"})
ok("PermissionRequest -> approval", k == "approval", k)
k, _ = mod._kind({"hook_event_name": "PermissionDenied"})
ok("PermissionDenied -> approval", k == "approval", k)
k, _ = mod._kind({"hook_event_name": "Notification",
                  "notification_type": "permission_prompt", "message": "needs permission"})
ok("权限通知 -> approval", k == "approval", k)
k, _ = mod._kind({"hook_event_name": "Notification",
                  "notification_type": "idle_prompt", "message": "idle"})
ok("闲置通知保持安静", k == "", k)
k, _ = mod._kind({"hook_event_name": "SessionStart"})
ok("其它事件保持安静", k == "", k)

# 脱敏
text = mod._clean("sk-abcdef123456 Bearer abcdef123456 token=abcdef123456 " + "a" * 50)
ok("凭证脱敏", "sk-" not in text and "abcdef123456" not in text and "a" * 50 not in text, text)

# 用户级钩子注册表（若机器上已装则验，未装不误报失败）
settings = os.path.join(os.path.expanduser("~"), ".workbuddy-ai", "settings.json")
if os.path.exists(settings):
    d = json.load(io.open(settings, encoding="utf-8"))
    hooks = d.get("hooks", {})
    for ev in ("Stop", "PermissionRequest", "Notification"):
        reg = json.dumps(hooks.get(ev, []), ensure_ascii=False)
        ok("钩子已注册: " + ev, "workbuddy_notify.py" in reg, reg[:120])
    ok("原 SessionStart 钩子未被覆盖",
       any("workbench.md" in json.dumps(x, ensure_ascii=False)
           for x in hooks.get("SessionStart", [])))
else:
    print("  [SKIP] 本机无 settings.json，跳过注册表检查")

total = len(PASS) + len(FAIL)
print("=" * 60)
for n, d in PASS:
    print("  [OK] %s" % n)
for n, d in FAIL:
    print("  [FAIL] %s | %s" % (n, d))
print("=" * 60)
print("v1.64 WorkBuddy 语音提示闸门：%d/%d 通过" % (len(PASS), total))
if FAIL:
    sys.exit(1)
