#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.40 闸门：托盘语言切换提到一级菜单 + 未设置时自动跟随系统语言。

用户需求（2026-12-20）：
  1) 托盘右键菜单「切换语言」从二级「连接与修复」提到一级菜单；
  2) 自动检测系统语言：系统英文默认英文、系统中文默认中文。

实现：
  - tray.rs：ID_LANG 菜单项从 conn 二级移到主菜单 menu 一级（连接与修复▸ 之后、退出之前）；
  - config.rs：新增 lang_from_langid(0x04→zh 否则 en) 与 system_lang()
    （GetUserDefaultUILanguage，OnceLock 缓存）；locale() 显式 lang 优先，
    没设过（无字段或空串）按 system_lang() 默认；
  - config_store.rs：summary_of 的 lang 默认跟随 config::locale()（与页面注入一致）；
  - Cargo.toml：windows-sys 加 Win32_Globalization feature；
  - 双语复用已有 tray_lang_zh / tray_lang_en，不改 i18n.py。

验证：
  1) 版本 >= r0.40 / CHANGELOG；
  2) 菜单归属 / 分发 / 系统语言检测源码断言 + 单测存在；
  3) 双语 key 齐 + parity 四项空；
  4) 敏感扫描零命中；
  5) cargo test 全量串行（含 2 项新单测，>= 134 项）；
  6) 若 zip 已构建，核对包内 VERSION。
"""
import json
import os
import re
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
TRAY = os.path.join(RUST, "src", "tray.rs")
CONFIG = os.path.join(RUST, "src", "config.rs")
CSTORE = os.path.join(RUST, "src", "config_store.rs")
CARGO = os.path.join(RUST, "Cargo.toml")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.40.zip")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def show_menu_body(src):
    start = src.index("unsafe fn show_menu(hwnd: HWND)")
    end = src.index("TrackPopupMenu(menu", start)
    return src[start:end]


def main():
    global OK, FAIL
    print("== r0.40 tray language in top-level menu + auto-detect system language ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.40", digits.isdigit() and int(digits) >= 40, rv)
    check("CHANGELOG 已记 r0.40", "## r0.40" in text(os.path.join(RUST, "CHANGELOG.md")))

    tsrc = text(TRAY)
    body = show_menu_body(tsrc)

    # —— 菜单归属：语言项在一级，不在二级 ——
    check("一级菜单含 ID_LANG 语言项", "add_item(menu, ID_LANG" in body)
    check("二级连接与修复不再有 ID_LANG", "add_item(conn, ID_LANG" not in body)
    check("语言项在连接与修复▸之后、退出之前",
          body.index("add_item(menu, ID_LANG") > body.index("AppendMenuW(menu, MF_POPUP, conn")
          and body.index("add_item(menu, ID_LANG") < body.index("add_item(menu, ID_QUIT"))
    main_items = re.findall(r"add_item\(menu, (ID_[A-Z_]+)", body)
    check("一级仍含打开看板/Pro状态/退出",
          all(k in main_items for k in ("ID_OPEN_DASH", "ID_LICENSE", "ID_QUIT")))
    check("一级仍只有两个 MF_POPUP 二级", len(re.findall(r"AppendMenuW\(menu, MF_POPUP", body)) == 2)
    check("一级未把 13 项平铺（无 ID_COPY_URL/ID_RESTART）",
          "ID_COPY_URL" not in main_items and "ID_RESTART" not in main_items)
    check("语言项文案按当前 locale 取 tray_lang_en/zh",
          "tray_lang_en" in body and "tray_lang_zh" in body and "config::locale()" in body)
    check("命令分发仍处理 ID_LANG → toggle_language",
          "x if x == ID_LANG as i32 => toggle_language()" in tsrc)

    # —— 自动检测系统语言 ——
    csrc = text(CONFIG)
    check("lang_from_langid：中文 primary 0x04 → zh，其它 → en",
          "pub fn lang_from_langid" in csrc and "(langid & 0x03ff) == 0x04" in csrc
          and '"zh"' in csrc and '"en"' in csrc)
    check("system_lang 调 GetUserDefaultUILanguage 并缓存",
          "pub fn system_lang" in csrc and "GetUserDefaultUILanguage" in csrc
          and "OnceLock" in csrc)
    check("locale() 显式 lang 优先、未设按 system_lang() 回落",
          "pub fn locale()" in csrc and "system_lang().to_string()" in csrc
          and "get_string_field(&s, \"lang\")" in csrc)
    check("Cargo.toml 已加 Win32_Globalization feature",
          '"Win32_Globalization"' in text(CARGO))
    cs = text(CSTORE)
    check("config_store summary_of 默认 lang 跟随 config::locale()",
          "crate::config::locale()" in cs and 'pick(cfg, "lang"' in cs)
    check("新增 2 项单测（langid 映射 / system_lang 取值）",
          "fn lang_from_langid_maps_zh_and_others()" in csrc
          and "fn system_lang_is_zh_or_en()" in csrc)

    # —— 双语 key + parity ——
    keys = ["tray_lang_zh", "tray_lang_en"]
    for f in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", f), encoding="utf-8"))
        check("%s 含语言切换 key" % f, all(d.get(k) for k in keys))
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    check("i18n UI_ZH/UI_EN 两边都有语言切换 key",
          all(k in i18n.UI_ZH and k in i18n.UI_EN for k in keys))
    parity = i18n.check_parity()
    check("i18n parity 四项全空", all(not x for x in parity.values()), str(parity))

    # —— 敏感扫描 ——
    priv = re.compile(r'(?i)(sk-[A-Za-z0-9]{16,}|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for p in (TRAY, CONFIG, CSTORE, CARGO,
              os.path.join(RUST, "assets", "ui_zh.json"),
              os.path.join(RUST, "assets", "ui_en.json")):
        check("敏感零命中: " + os.path.basename(p), not priv.search(text(p)))

    # —— cargo test 全量串行 ——
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
    m = re.search(r"(\d+) passed; 0 failed; (\d+) ignored", p.stdout)
    check("单测数 >= 134（含 2 项新单测；live 测 ignored）",
          bool(m) and int(m.group(1)) >= 134 and int(m.group(2)) >= 1, tail)

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            check("zip 内 VERSION = r0.40",
                  "AgentDash-Rust-r0.40/VERSION" in names and
                  z.read("AgentDash-Rust-r0.40/VERSION").decode().strip() == "r0.40")
    else:
        print("SKIP zip 未构建（打包后重跑本闸门）")

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
