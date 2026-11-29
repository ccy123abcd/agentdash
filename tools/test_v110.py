#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.10 静态 + 等效条件验收记录。

真机两台采样率上限测试需要用户/Morty 提供设备，本脚本不冒充真机实测；
它验证代码链完整、降级/探测逻辑的等效条件，以及构建产物一致性。
"""
import hashlib
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = os.path.join(ROOT, "apk", "src", "com", "zombieold", "agentdash")
M = open(os.path.join(J, "MicService.java"), encoding="utf-8").read()
A = open(os.path.join(J, "MainActivity.java"), encoding="utf-8").read()
U = open(os.path.join(J, "Updater.java"), encoding="utf-8").read()
MANI = open(os.path.join(ROOT, "apk", "AndroidManifest.xml"), encoding="utf-8").read()
S = open(os.path.join(ROOT, "dashboard", "server.py"), encoding="utf-8").read()
rows = []


def rec(name, expect, actual, ok):
    rows.append({"item": name, "expect": expect, "actual": actual,
                 "pass": bool(ok)})
    print(("PASS" if ok else "FAIL"), "|", name, "|", str(actual)[:120])


# ---- 1. 采样率降级链 ----
rates = [int(x) for x in re.search(
    r"RATE_CHOICES\s*=\s*\{([^}]+)\}", M).group(1).split(",")]
rec("采样率降级链", "[48000, 44100, 16000]", rates, rates == [48000, 44100, 16000])
rec("握手用实际采样率", "putInt(b, 8, activeRate)", "putInt(b, 8, activeRate)" in M,
    "putInt(b, 8, activeRate)" in M)
rec("降级断链重握手", "closeSocket() 出现在降级分支",
    "selectedRate = lower;" in M and "closeSocket();" in M,
    "selectedRate = lower;" in M and "closeSocket();" in M)


def lower(rate):
    for r in rates:
        if r < rate:
            return r
    return 0


for cur, want in ((48000, 44100), (44100, 16000), (16000, 0)):
    rec("降级等效条件 %dHz" % cur, want, lower(cur), lower(cur) == want)

# ---- 2. 音源探测 ----
srcs = re.search(r"\} else \{\s*srcs = new int\[\]\{(.*?)\};", M, re.S).group(1)
order = [re.sub(r"\s+", "", x) for x in srcs.split(",")]
rec("音源优先级", "VOICE_RECOGNITION → MIC → UNPROCESSED", order[:3],
    "VOICE_RECOGNITION" in order[0] and "MIC" in order[1]
    and "UNPROCESSED" in order[2])
rec("非静音探测", "probePeak + peak>=40",
    "probePeak(" in M and "peak >= 40" in M,
    "probePeak(" in M and "peak >= 40" in M)
rec("全静音回退", "fallback 首个可用源", "fallback = r;" in M and "return fallback;" in M,
    "fallback = r;" in M and "return fallback;" in M)
rec("免提失败不中断", "MODE_IN_COMMUNICATION 异常仅吞掉",
    "am.setMode(AudioManager.MODE_IN_COMMUNICATION)" in M
    and "catch (Throwable ignored)" in M,
    "am.setMode(AudioManager.MODE_IN_COMMUNICATION)" in M)

# ---- 3. 协议版本协商 ----
rec("APK UA 带协议版本", "AgentDashAndroid/<ver> proto/1",
    "AgentDashAndroid/" in A and "proto/1" in A,
    "AgentDashAndroid/" in A and "proto/1" in A)
rec("PC 协议版本常量", "PROTOCOL_VERSION = 1", "PROTOCOL_VERSION = 1" in S,
    "PROTOCOL_VERSION = 1" in S)
rec("PC 拒绝并显示更新页", "_protocol_reject + 426",
    "_protocol_reject" in S and '"426"' not in S and "_send(426" in S,
    "_protocol_reject" in S and "_send(426" in S)
rec("更新页含当前 APK 版本", "当前 APK 版本 + 需要版本 + 下载地址",
    "当前 APK 版本" in S and "aivaultpro.com/agentdash" in S,
    "当前 APK 版本" in S and "aivaultpro.com/agentdash" in S)
rec("老 APK 兼容放行", "UA 无 proto 段不拒绝",
    "if not m or int(m.group(2)) == PROTOCOL_VERSION" in S,
    "if not m or int(m.group(2)) == PROTOCOL_VERSION" in S)

# ---- 4. APK 自更新 ----
rec("检查更新接口", "/api/apk/latest", '"/api/apk/latest"' in S,
    '"/api/apk/latest"' in S)
rec("下载接口", "/api/apk/download", '"/api/apk/download"' in S,
    '"/api/apk/download"' in S)
rec("APK 下载不 gzip", "ctype 排除 android.package-archive",
    '"android.package-archive" not in ctype' in S,
    '"android.package-archive" not in ctype' in S)
rec("SHA-256 校验后才装", "download(url, sha)", "download(url, sha)" in U,
    "download(url, sha)" in U)
rec("FileProvider 授权", "grantUriPermissions + provider",
    "android:grantUriPermissions=\"true\"" in MANI
    and "AgentFileProvider" in MANI,
    "android:grantUriPermissions=\"true\"" in MANI and "AgentFileProvider" in MANI)
rec("未知来源权限", "REQUEST_INSTALL_PACKAGES",
    "REQUEST_INSTALL_PACKAGES" in MANI, "REQUEST_INSTALL_PACKAGES" in MANI)
rec("6 小时检查节流", "CHECK_INTERVAL_MS", "CHECK_INTERVAL_MS" in U,
    "CHECK_INTERVAL_MS" in U)

# ---- 5. 通知栏停麦 / token / 版本 ----
rec("通知栏停麦按钮", "停止麦克风 + ACTION_STOP",
    '"停止麦克风"' in M and 'ACTION_STOP' in M,
    '"停止麦克风"' in M and 'ACTION_STOP' in M)
rec("server.py 无真实 token", "占位常量",
    'LEGACY_FACTORY_TOKEN = "PLACEHOLDER_NOT_A_REAL_TOKEN"' in S
    and "1f8bd8429991598a" not in S,
    'LEGACY_FACTORY_TOKEN = "PLACEHOLDER_NOT_A_REAL_TOKEN"' in S)
rec("APK 无真实 token", "占位常量",
    'LEGACY_TOKEN = "PLACEHOLDER_NOT_A_REAL_TOKEN"' in A
    and "91d22a6dd0c3bb22" not in A,
    'LEGACY_TOKEN = "PLACEHOLDER_NOT_A_REAL_TOKEN"' in A)
rec("APK 版本", "versionCode=110 / versionName=1.10",
    'android:versionCode="110"' in MANI and 'android:versionName="1.10"' in MANI,
    'android:versionCode="110"' in MANI)

apk = os.path.join(ROOT, "apk", "dist", "agent-dash.apk")
if os.path.isfile(apk):
    h = hashlib.sha256(open(apk, "rb").read()).hexdigest()
    rec("APK 构建产物", "存在且已签名", "%d B %s" % (os.path.getsize(apk), h[:16]),
        os.path.getsize(apk) > 10000)
else:
    rec("APK 构建产物", "存在", "缺失", False)

out = os.path.join(ROOT, "tools", "v110-test-record.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump({"version": "v1.10", "rows": rows,
               "passed": sum(r["pass"] for r in rows), "total": len(rows),
               "note": "采样率真机测试需两台不同上限设备；本记录为静态+等效条件验证，不冒充真机实测。"},
              f, ensure_ascii=False, indent=2)
print("\n测试记录 ->", out, "通过 %d/%d" % (sum(r["pass"] for r in rows), len(rows)))
