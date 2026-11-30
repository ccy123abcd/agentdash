# -*- coding: utf-8 -*-
"""v1.18 回归：/keys 账户页中英双语。

背景（2026-11-29 用户报「英文你又不对了，语言两个都要测试过」）：
    dashboard/keys.html 是 v1.13 单独写的页面，整页 40 行硬编码中文、没有 data-i18n、
    没有 __I18N__ 占位符。设置页「AI 额度账户 → Set up」就是跳这里，
    所以**英文模式下点进去是一整页中文**。这是"英文不对"的实证。

本测试：
  1. keys.html 必须有 __I18N__ 与 __AGENT_THEME__ 占位符（服务端才会注入）。
  2. 页面里每个 data-i18n / data-i18n-ph 键，中英文案表都必须有。
  3. <script> 里不许再留硬编码中文（注释除外）——文案必须走 T()。
  4. 英文表里 kp_* 不得含中文。
  5. 线上（服务在线才跑）：?lang=zh / ?lang=en 注入的 kp_title 必须分别是中/英。
"""
import io
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYS = os.path.join(ROOT, "dashboard", "keys.html")

ROWS = []


def check(name, cond, detail=""):
    ROWS.append((name, bool(cond), detail))
    print(("  [OK] " if cond else "  [FAIL] ") + name + (("  -> " + detail) if detail and not cond else ""))


def read(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


print("=" * 60)
print("v1.18 回归：/keys 页双语")
print("=" * 60)

html = read(KEYS)
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
import i18n  # noqa: E402

CJK = re.compile(r"[\u4e00-\u9fff]")

print("\n== 1. 占位符（服务端靠它注入） ==")
check("有 __I18N__ 占位符", "__I18N__" in html)
check("有 __AGENT_THEME__ 占位符", "__AGENT_THEME__" in html)
check("有 STR 解析", "STR = __I18N__" in html)
check("有 T() 与 hasStr()", "function T(k, p)" in html and "function hasStr(k)" in html)

print("\n== 2. 页面用到的键双语都要有 ==")
keys = set()
for attr in ("data-i18n", "data-i18n-ph"):
    keys |= set(re.findall(r'%s="([^"]+)"' % attr, html))
check("引用键数量 >= 15", len(keys) >= 15, "实际 %d" % len(keys))
miss_zh = sorted(k for k in keys if k not in i18n.UI_ZH)
miss_en = sorted(k for k in keys if k not in i18n.UI_EN)
check("全部键在 UI_ZH", not miss_zh, str(miss_zh[:6]))
check("全部键在 UI_EN", not miss_en, str(miss_en[:6]))

print("\n== 3. script 里不许留硬编码中文（注释除外） ==")
m = re.search(r"<script>(.*?)</script>", html, re.S)
script = m.group(1) if m else ""


def strip_js_comment(line):
    """剔掉行尾 // 注释；含 :// 的行（URL）不截，避免把字符串切坏。"""
    s = line.strip()
    if s.startswith("//") or s.startswith("*"):
        return ""
    if "://" in line:
        return line
    return line.split("//")[0]


code_lines = [l for l in (strip_js_comment(x) for x in script.splitlines()) if l.strip()]
hard = [l.strip() for l in code_lines if CJK.search(l)]
check("script 无硬编码中文", not hard, "残留: %s" % hard[:3])
check("状态文案走 T()", "T('kp_set')" in script and "T('kp_unset')" in script)
check("显示/隐藏走 T()", "T('kp_hide')" in script and "T('kp_show')" in script)
check("保存流程文案走 T()", "T('kp_saving')" in script and "T('kp_save_fail'" in script)

print("\n== 4. 英文表里 kp_* 不含中文 ==")
kp_en = {k: v for k, v in i18n.UI_EN.items() if k.startswith("kp_")}
bad = [(k, v) for k, v in kp_en.items() if CJK.search(str(v))]
check("kp_* 英文无中文", not bad, str(bad[:3]))
check("kp_* 中英键数一致",
      len([k for k in i18n.UI_ZH if k.startswith("kp_")]) == len(kp_en),
      "zh=%d en=%d" % (len([k for k in i18n.UI_ZH if k.startswith("kp_")]), len(kp_en)))
check("check_parity 四项空", all(not v for v in i18n.check_parity().values()),
      str(i18n.check_parity()))

print("\n== 5. 线上按 lang 注入不同文案 ==")
try:
    import json
    tok = (json.load(io.open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8")).get("token") or "")
    for lang, expect in (("zh", "AI 额度账户"), ("en", "AI quota account")):
        req = urllib.request.Request(
            "http://127.0.0.1:8865/keys?lang=%s&k=%s" % (lang, tok),
            headers={"X-Token": tok, "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        body = urllib.request.urlopen(req, timeout=8).read().decode("utf-8", "replace")
        got = re.search(r'"kp_title": "([^"]*)"', body)
        check("lang=%s 注入 kp_title 正确" % lang,
              bool(got) and got.group(1) == expect,
              "实际 %s" % (got.group(1) if got else "缺失"))
        check("lang=%s 占位符已替换" % lang, "__I18N__" not in body)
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
