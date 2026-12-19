#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.37 闸门：窗口管家三级菜单「当前记忆位置的软件」+ 配置迁到用户数据目录。

验证：
  1) 版本 >= r0.37 / CHANGELOG；
  2) 二级 WK 菜单新增「当前记忆位置的软件」MF_POPUP 三级，非暂停项；
  3) window_keeper::list_memorized() 返回排序软件名，三级项 ID 反查只提示不改配置；
  4) 配置主路径 = 用户数据目录（repo_root/dashboard_dir.parent），兼容 exe 同目录旧文件；
  5) 包里仍不带 window-keeper.json（Setup 覆盖装不冲掉用户记忆）；
  6) 双语 key 齐 + parity 四项空；
  7) 敏感扫描零命中；
  8) cargo test 全量串行（含 window_keeper 6 项）。
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
TRAY = os.path.join(RUST, "src", "tray.rs")
WK = os.path.join(RUST, "src", "window_keeper.rs")
PKG = os.path.join(RUST, "tools", "package_rust.py")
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
    print("== r0.37 window keeper third-level list + user-data config gate ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.37", digits.isdigit() and int(digits) >= 37, rv)
    check("CHANGELOG 已记 r0.37", "## r0.37" in text(os.path.join(RUST, "CHANGELOG.md")))

    src = text(TRAY)
    body = show_menu_body(src)
    wsrc = text(WK)

    # —— 三级菜单 ——
    check("二级新增 wk_list 三级弹出（AppendMenuW(wk, MF_POPUP）",
          "AppendMenuW(wk, MF_POPUP" in body)
    check("三级菜单标题走 wk_list 文案 key", '&t("wk_list")' in body)
    check("空表显示 wk_list_empty 灰字", "wk_list_empty" in body and "MF_GRAYED" in body)
    check("三级列表项 ID 从 300 起", "ID_WK_LIST_ITEM_BASE" in src and "ID_WK_LIST_ITEM_BASE: i32 = 300" in src)
    check("点列表项只弹提示不改配置（wk_list_item → notify）",
          "fn wk_list_item" in src and "wk_list_tip" in src and "notify(" in src)
    check("命令分发覆盖三级项 ID 范围",
          "x >= ID_WK_LIST_ITEM_BASE" in src and "wk_list_item(" in src)
    # 原四项仍在、无暂停。
    for k in ("wk_restore", "wk_remember", "wk_forget", "wk_quit"):
        check("WK 原有项仍在: " + k, ('add_item(wk, ID_WK_' in body) and ('t("%s")' % k) in body)
    # 只检查实际 add_item(wk, ...) 菜单项，不扫注释（注释里「无暂停」会误报，v035 踩过）。
    wk_items = re.findall(r"add_item\(wk, (?:ID_[A-Z_]+|0), &t\(\"([a-z_]+)\"\)", body)
    check("无暂停项（实际菜单项）", "wk_pause" not in wk_items and "pause" not in wk_items, str(wk_items))

    # —— 配置路径 ——
    check("list_memorized() 返回排序软件名",
          "pub fn list_memorized()" in wsrc and "names.sort()" in wsrc)
    check("配置主路径 = 用户数据目录（repo_root）",
          "crate::config::repo_root()" in wsrc and "window-keeper.json" in wsrc)
    check("兼容 exe 同目录旧文件（迁移）",
          "legacy" in wsrc and "parent.join(\"window-keeper.json\")" in wsrc)
    check("闸门 env 仍可指配置", "AGENTDASH_RUST_WK_CONFIG" in wsrc)
    check("包里不带 window-keeper.json（覆盖装不冲掉用户记忆）",
          "window-keeper.json" not in text(PKG))
    # 源码头注释写清 r0.37 迁移。
    check("源码头注释标注 r0.37 迁移", "r0.37" in wsrc)

    # —— 双语 key + parity ——
    newkeys = ["wk_list", "wk_list_empty", "wk_list_tip"]
    for f in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", f), encoding="utf-8"))
        check("%s 新增 3 个 key 齐" % f, all(d.get(k) for k in newkeys))
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项全空", all(not x for x in parity.values()), str(parity))

    # —— 敏感扫描 ——
    priv = re.compile(r'(?i)(sk-[A-Za-z0-9]{16,}|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for p in (TRAY, WK, os.path.join(RUST, "assets", "ui_zh.json"), os.path.join(RUST, "assets", "ui_en.json")):
        check("敏感零命中: " + os.path.basename(p), not priv.search(text(p)))

    # —— cargo test 全量串行 ——
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
    m = re.search(r"(\d+) passed; 0 failed", p.stdout)
    check("单测数 >= 129（含 window_keeper 6 项）", bool(m) and int(m.group(1)) >= 129, tail)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
