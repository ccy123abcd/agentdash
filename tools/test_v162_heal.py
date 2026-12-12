# -*- coding: utf-8 -*-
"""v1.62 手机自愈静态闸门：单一重连入口 + 标志必清 + 有限退避 + RNDIS 事件源。

只读源码、不连真机。真机证据（重启自连、iptables 模拟网络晚到）写在 CHANGELOG，
这里守的是「以后别把结构改回去」。任一项不过 → sys.exit(1)。
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "apk", "src", "com", "agentdash", "app", "MainActivity.java")
MANIFEST = os.path.join(ROOT, "apk", "AndroidManifest.xml")

PASS = []
FAIL = []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))


def read(p):
    with io.open(p, encoding="utf-8", errors="ignore") as f:
        return f.read()


src = read(MAIN)
man = read(MANIFEST)

# ---------- 1. 重连只有一个入口，并发标志只有一个清除点 ----------
ok("discovering 置真只有一处", src.count("discovering = true") == 1,
   "count=%d" % src.count("discovering = true"))
_clears = len(re.findall(r"(?m)^\s+discovering = false;", src))
ok("discovering 清假只有一处（字段声明不算）", _clears == 1, "count=%d" % _clears)
ok("清标志在 reconnectAsync 的收尾 post 里",
   re.search(r"discovering = false;.*?// 成功 / 失败 / 异常", src, re.S) is not None)
ok("discover 用 try/catch(Throwable)",
   re.search(r"try \{\s*found = discover\(\);", src) is not None
   and "catch (Throwable t)" in src)

# ---------- 2. discover 是纯查找，不再自己 post / load ----------
body = src[src.index("private String discover()"):]
body = body[:body.index("private void sendProbe")]
ok("discover 返回 String", "private String discover()" in src)
ok("discover 里没有 handler.post", "handler.post" not in body)
ok("discover 里没有 load()", "load();" not in body)
ok("discover 里没有改 base", "base = " not in body)

# ---------- 3. 失败页不许当成功 ----------
ok("load() 每轮清 loadFailed", "loadFailed = false;" in src)
ok("onPageFinished 判 loadFailed",
   re.search(r'url\.startsWith\("http"\) && !loadFailed', src) is not None)
ok("主框架 onReceivedError 置 loadFailed",
   src.count("loadFailed = true;") == 2, "count=%d" % src.count("loadFailed = true;"))

# ---------- 4. 有限退避：只在未连接时排，连上清零 ----------
m = re.search(r"HEAL_DELAYS = \{([^}]*)\}", src)
delays = [int(x) for x in m.group(1).split(",")] if m else []
ok("退避档位 8 个", len(delays) == 8, str(delays))
ok("退避单调不减", all(b >= a for a, b in zip(delays, delays[1:])), str(delays))
ok("退避总时长 2~5 分钟", 120 <= sum(delays) / 1000.0 <= 300,
   "%.1fs" % (sum(delays) / 1000.0))
ok("scheduleHeal 连上就不排", re.search(
    r"private void scheduleHeal\(\) \{\s*if \(connected \|\|", src) is not None)
ok("markConnected 清 healAttempt", re.search(
    r"private void markConnected\(String why\).*?healAttempt = 0;", src, re.S) is not None)
ok("markConnected 撤掉两个定时器",
   "removeCallbacks(healRunnable)" in src and "removeCallbacks(verifyRunnable)" in src)
ok("applyFound 不重置 healAttempt（防 8 秒死循环）",
   "不重置 healAttempt" in src)

# ---------- 5. RNDIS 事件源 ----------
ok("注册 TETHER_STATE_CHANGED",
   '"android.net.conn.TETHER_STATE_CHANGED"' in src)
ok("33+ 用 RECEIVER_EXPORTED", "Context.RECEIVER_EXPORTED" in src)
ok("onDestroy 注销广播", "unregisterTetherReceiver();" in src)
ok("网络回调改走 reconnectAsync",
   re.search(r"network available.*?reconnectAsync\(\);", src, re.S) is not None)
ok("网络回调不在 UI 线程直调 discover",
   re.search(r"(?m)^\s+discover\(\);", src) is None)

# ---------- 6. 离线页可重试 ----------
off = src[src.index("private String offlineHtml()"):]
off = off[:off.index("private String guideHtml()")]
ok("离线页能调回原生重连", "AgentDash.offline()" in off)
ok("离线页中英成对", "点一下立即重试" in off and "Tap to retry" in off)

# ---------- 7. 版本戳 ----------
# v1.63 起改成跟 VERSION 对齐，不再写死数字 —— 否则每出一版这条闸门都要改一次。
_ver = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
_vc = str(int(round(float(_ver) * 100)))
ok("versionCode 跟 VERSION 一致",
   'android:versionCode="%s"' % _vc in man, "期望 %s / %s" % (_vc, _ver))
ok("versionName 跟 VERSION 一致",
   'android:versionName="%s"' % _ver in man, "期望 %s" % _ver)

# ---------- 8. 桥 token 必须能到独立音频进程 ----------
# 事故（2026-12-11）：mic_worker 是独立进程，server.py 的 bridge_auth.configure()
# 只作用于看板进程；worker 里 token 为空 → 新 APK 的 AGENTAUTH 握手一律验不过，
# 现象是「手机在推、电脑收不到」，桥报 magic 不对。
ba = read(os.path.join(ROOT, "dashboard", "bridge_auth.py"))
srv = read(os.path.join(ROOT, "dashboard", "server.py"))
mw = read(os.path.join(ROOT, "dashboard", "mic_worker.py"))
mb = read(os.path.join(ROOT, "dashboard", "mic_bridge.py"))
ok("bridge_auth 支持从环境变量取 token", "def configure_from_env()" in ba)
ok("server 把 token 写进环境变量", 'os.environ["AGENTDASH_TOKEN"] = TOKEN' in srv)
ok("mic_worker 起桥前配置 token", "configure_from_env()" in mw)
ok("mic_bridge 导入时兜底配置", "configure_from_env()" in mb)

# ---------- 9. 服务被 adb / 开机跳板拉起也要能握手 ----------
for name, rel in (("MicService", "apk/src/com/agentdash/app/MicService.java"),
                  ("CamService", "apk/src/com/agentdash/app/CamService.java")):
    s = read(os.path.join(ROOT, rel))
    ok(name + " 空 token 时从偏好兜底", "authToken = savedToken(" in s)
    ok(name + " 有 savedToken 实现",
       'getString("token_" + host, "")' in s)

# ---------- 汇总 ----------
for name, detail in PASS:
    print("  [OK] %s%s" % (name, ("  (" + detail + ")") if detail else ""))
for name, detail in FAIL:
    print("  [!!] %s%s" % (name, ("  (" + detail + ")") if detail else ""))
print("\n%d/%d 通过" % (len(PASS), len(PASS) + len(FAIL)))
if FAIL:
    sys.exit(1)
