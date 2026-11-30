# -*- coding: utf-8 -*-
"""v1.17 回归：页面上用到的每个 i18n 键都必须真的在文案表里。

背景（2026-11-29 用户报「设置页面很多乱码」）：
    新加的分组标题 set_sec_look / set_sec_net / set_sec_upd / set_sec_misc 写进了
    dashboard/i18n.py，但 8865 是 13:05 启动的、i18n.py 是 19:10 改的 ——
    Python 只在启动时 import 一次，运行中的进程内存里还是旧文案表，
    于是 applyI18n() 拿不到键，把**键名本身**写进页面，用户看到的就是
    "set_sec_look" 这种乱码。

本测试做两件事：
  1. 静态：扫 index.html 所有 data-i18n / data-i18n-ph / data-i18n-title，
     逐个断言在 UI_ZH 与 UI_EN 里都存在（不用起服务就能发现漏键）。
  2. 运行时（服务在线才跑）：抓一次真实首页，断言注入的文案表里有这些键，
     防止"文件改了但进程没重启"这种只在线上才暴露的情况。
"""
import io
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "dashboard", "index.html")
CFG = os.path.join(ROOT, "dashboard", "apps.json")

ROWS = []


def check(name, cond, detail=""):
    ROWS.append((name, bool(cond), detail))
    print(("  [OK] " if cond else "  [FAIL] ") + name + (("  -> " + detail) if detail and not cond else ""))


def read(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


print("=" * 60)
print("v1.17 回归：i18n 键覆盖")
print("=" * 60)

web = read(WEB)
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
import i18n  # noqa: E402

print("\n== 1. 页面用到的键必须在文案表里 ==")
keys = set()
for attr in ("data-i18n", "data-i18n-ph", "data-i18n-title"):
    keys |= set(re.findall(r'%s="([^"]+)"' % attr, web))
check("页面引用 i18n 键数量合理(>80)", len(keys) > 80, "实际 %d" % len(keys))

miss_zh = sorted(k for k in keys if k not in i18n.UI_ZH)
miss_en = sorted(k for k in keys if k not in i18n.UI_EN)
check("全部键在 UI_ZH 里", not miss_zh, "缺: %s" % miss_zh[:8])
check("全部键在 UI_EN 里", not miss_en, "缺: %s" % miss_en[:8])

print("\n== 2. 本轮新增的设置页分组标题 ==")
for k in ("set_sec_look", "set_sec_net", "set_sec_upd", "set_sec_misc"):
    check("%s 双语齐" % k, k in i18n.UI_ZH and k in i18n.UI_EN)

print("\n== 3. 缺键时不许把键名写进页面（前端兜底） ==")
check("T() 用 hasStr 判存在", "function hasStr(k)" in web)
check("applyI18n 缺键时保留中文", "if (!hasStr(k)) { MISSING_I18N.push(k); return; }" in web)
check("缺键会收集到 MISSING_I18N", "const MISSING_I18N = [];" in web)
check("document.title 也不再写键名", "if (hasStr('app_title')) document.title" in web)

print("\n== 4. TTS 缺 kind 时不念键名 ==")
check("speak_for 有 fallback 兜底", 'TTS_ZH["fallback"]' in read(os.path.join(ROOT, "dashboard", "i18n.py")))
check("TTS 中英键一致", not i18n.check_parity()["tts_zh_only"] and
      not i18n.check_parity()["tts_en_only"])

print("\n== 5. 运行中的服务真的加载了新文案表 ==")
try:
    tok = (json.load(io.open(CFG, encoding="utf-8")).get("token") or "")
    req = urllib.request.Request("http://127.0.0.1:8865/",
                                 headers={"X-Token": tok,
                                          "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    html = urllib.request.urlopen(req, timeout=8).read().decode("utf-8", "replace")
    # 注意：必须找 JSON 里的 `"key": "`，不能只找 `"key"` ——
    # 页面标记里本来就有 data-i18n="set_sec_look"，那样永远误判成"已注入"。
    missing = [k for k in ("set_sec_look", "set_sec_net", "set_sec_upd", "set_sec_misc")
               if ('"%s": "' % k) not in html]
    check("线上注入的文案表含新键", not missing, "缺: %s（多半是服务没重启）" % missing)
    check("线上页面无 U+FFFD", "\ufffd" not in html)
except Exception as e:  # noqa
    print("  [SKIP] 8865 未响应，跳过线上校验：%r" % (e,))

PASS = sum(1 for _, ok, _ in ROWS if ok)
FAIL = len(ROWS) - PASS
print("\n" + "=" * 60)
print("%d passed, %d failed" % (PASS, FAIL))
if FAIL:
    for n, ok, d in ROWS:
        if not ok:
            print("  FAIL:", n, d)
sys.exit(1 if FAIL else 0)
