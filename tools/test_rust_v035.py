#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.35 闸门：托盘精简（一级5项+二级收纳13项）+ 记忆窗口位置小工具并入。

验证：
  1) 版本/CHANGELOG；
  2) tray.rs 一级只留 5 项（打开看板/Pro状态/记忆窗口位置小工具▸/连接与修复▸/退出）；
  3) 原 13 项逐项在二级可达（按 ID 在 show_menu 内出现回归）；
  4) 窗口管家二级四项逐字、无暂停；动作 handler 齐；
  5) 配置与独立版 window-keeper.json 兼容（apps[{process,x,y,w,h}]）；
  6) 单实例不双跑（作为 mod 编进 agentdash-rust.exe，不另起 exe）；
  7) 文案 key 双语在 + i18n parity 四项全空；
  8) cargo test 全过（含 window_keeper 5 单测）；
  9) 敏感扫描零命中（源码/文案无 token/私钥/内网IP）。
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
    """取 show_menu 函数体（到 TrackPopupMenu 前），用于判断一级/二级归属。"""
    start = src.index("unsafe fn show_menu(hwnd: HWND)")
    end = src.index("TrackPopupMenu(menu", start)
    return src[start:end]


def main():
    global OK, FAIL
    print("== r0.35 tray slim + window keeper gate ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    # r0.36 起版本断言改为 >=，避免后续版本假失败（v032 踩过这个坑）；核心断言不动。
    check("rust/VERSION >= r0.35", rv.replace("r", "").replace(".", "").isdigit()
          and int(rv.replace("r", "").replace(".", "")) >= 35, rv)
    check("CHANGELOG 已记 r0.35", "## r0.35" in text(os.path.join(RUST, "CHANGELOG.md")))

    src = text(TRAY)
    body = show_menu_body(src)
    # 一级项 = 所有 add_item(menu, ...) + 两个 AppendMenuW(menu, MF_POPUP, ...)。
    # 注意 AppendMenuW 的 MF_POPUP 也把子菜单挂到主菜单上，都是一级入口。
    main_items = re.findall(r"add_item\(menu, (ID_[A-Z_]+)", body)
    popups = re.findall(r"AppendMenuW\(menu, MF_POPUP", body)

    # 一级 5 项：打开看板(ID_OPEN_DASH) / Pro状态(ID_LICENSE) / 两个二级▸ / 退出(ID_QUIT)。
    check("一级 ID_OPEN_DASH（打开看板）", "ID_OPEN_DASH" in main_items)
    check("一级 ID_LICENSE（Pro 状态）", "ID_LICENSE" in main_items)
    check("一级有两个 MF_POPUP 子菜单", len(popups) == 2, str(len(popups)))
    check("一级 ID_QUIT（退出）", "ID_QUIT" in main_items)
    check("一级没有把 13 项平铺（无 ID_COPY_URL/ID_RESTART 在主菜单）",
          "ID_COPY_URL" not in main_items and "ID_RESTART" not in main_items)
    check("Pro 状态随授权显示（已激活用 desk_state_activated）",
          'if buy_grey { t("desk_state_activated") } else { t("tray_pro_state") }' in body)

    # 原 13 项逐项在二级可达（按 ID；打开看板/Pro状态/退出已在一级，其余 10 项必在二级）。
    conn_keys = ["ID_OPEN_DESKTOP", "ID_OPEN_SETUP", "ID_COPY_URL", "ID_USB_TETHER",
                 "ID_PAIR", "ID_RESTART", "ID_RETRY_INSTALL", "ID_OPEN_LOGS",
                 "ID_AUDIO_FIX", "ID_FIREWALL_FIX", "ID_PORT_FIX", "ID_AUTOSTART",
                 "ID_BUY", "ID_LICENSE"]
    for k in conn_keys:
        check("连接与修复二级含 " + k, ("add_item(conn, %s" % k) in body)
    for k in ["ID_COPY_URL", "ID_RESTART", "ID_AUDIO_FIX", "ID_PORT_FIX", "ID_AUTOSTART"]:
        check("该项只出现在二级不重复一级: " + k, k not in main_items)

    # 窗口管家二级四项逐字 + 无暂停（只看实际菜单项，不含注释里的「无暂停」说明）。
    wk_adds = re.findall(r"add_item\(wk, (ID_WK_[A-Z_]+), &t\(\"([a-z_]+)\"\)", body)
    for k in ["wk_restore", "wk_remember", "wk_forget", "wk_quit"]:
        check("窗口管家二级四项 key: " + k, any(label == k for _, label in wk_adds))
    check("窗口管家恰好四项（无暂停）", len(wk_adds) == 4, str(wk_adds))
    check("窗口管家无暂停文案 key", not any("pause" in k.lower() for _, k in wk_adds))
    for fn in ["fn wk_restore()", "fn wk_remember()", "fn wk_forget()", "fn wk_quit()"]:
        check("窗口管家动作 handler: " + fn, fn in src)
    for ident in ["ID_WK_RESTORE as i32", "ID_WK_REMEMBER as i32", "ID_WK_FORGET as i32", "ID_WK_QUIT as i32"]:
        check("命令分发含 " + ident, ident in src)

    # 窗口管家模块：配置兼容 / 按 APP 记忆 / 多显示器 / 拉回主屏 / 黑名单 / 单实例。
    wsrc = text(WK)
    check("配置 apps[{process,x,y,w,h}] 兼容",
          '"apps"' in wsrc and '"process"' in wsrc and '"x"' in wsrc and '"y"' in wsrc
          and '"w"' in wsrc and '"h"' in wsrc)
    check("按 process 记忆（HashMap process→Rect）", "HashMap<String, Rect>" in wsrc)
    check("全屏/最小化跳过（w<300/h<200 不记）", "w < 300 || h < 200" in wsrc)
    check("多显示器绝对坐标 + 拉回主屏", "clamp_to_primary" in wsrc and "GetSystemMetrics" in wsrc)
    check("系统进程黑名单", "fn is_blacklisted" in wsrc and "explorer" in wsrc)
    check("单实例不双跑（作为 mod 编进主 exe，STOP 闸门可停）",
          "mod window_keeper;" in text(os.path.join(RUST, "src", "main.rs"))
          and "fn stop()" in wsrc and "STOP" in wsrc)
    check("不另起 window-keeper.exe（打包清单无独立 exe）",
          "window-keeper.exe" not in text(os.path.join(RUST, "tools", "package_rust.py")))

    # 文案 key 双语在 + parity。
    newkeys = ["tray_pro_state", "tray_wk", "tray_connect", "wk_restore", "wk_remember",
               "wk_forget", "wk_quit", "wk_tip_click", "wk_tip_saved", "wk_tip_restored",
               "wk_tip_forgot", "wk_tip_nofocus"]
    for f in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", f), encoding="utf-8"))
        check("%s 新增 12 个 key 齐" % f, all(d.get(k) for k in newkeys))
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项全空", all(not x for x in parity.values()), str(parity))

    # 敏感扫描：源码/文案无 token/私钥/内网IP/真实码。
    priv = re.compile(r'(?i)(sk-[A-Za-z0-9]{16,}|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for p in (TRAY, WK, os.path.join(RUST, "assets", "ui_zh.json"), os.path.join(RUST, "assets", "ui_en.json")):
        check("敏感零命中: " + os.path.basename(p), not priv.search(text(p)))

    # cargo test 全量串行。
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
    m = re.search(r"(\d+) passed; 0 failed", p.stdout)
    check("单测数 >= 128（含窗口管家 5 项）", bool(m) and int(m.group(1)) >= 128, tail)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
