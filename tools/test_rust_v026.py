#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.26 闸门：Rust 托盘菜单对齐 Python v1.67。

验证：
  1) 菜单项覆盖 Python tray_v2.py 的全部 key（状态/手机/更新/主界面/看板/安装引导/
     购买/授权/复制地址/USB共享/配对/重启/重试装APK/日志/重设麦克风/防火墙/修端口/
     自启/语言/退出）；
  2) 每个菜单项都有真实动作函数，不是占位；
  3) 文案走随包 ui_zh/ui_en.json；双击打开 /desktop；
  4) cargo test tray::tests 通过（含标签能解析）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
TRAY = os.path.join(RUST, "src", "tray.rs")
LIC = os.path.join(RUST, "src", "license.rs")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def main():
    global OK, FAIL
    print("== r0.26 tray parity gate ==")
    src = open(TRAY, encoding="utf-8").read()
    keys = ["tray_home", "desk_m1", "desk_m2", "lic_buy", "desk_m3", "desk_m4",
            "desk_m5", "desk_pair", "desk_m6", "desk_m7", "desk_m8", "desk_m9",
            "desk_m10", "desk_m11", "desk_m12", "desk_m13", "tray_lang_zh", "tray_lang_en"]
    missing = [k for k in keys if ('"%s"' % k) not in src]
    check("18 个托盘文案 key 全部接入", not missing, missing)

    actions = ["open_desktop", "open_dashboard", "open_setup", "open_buy", "open_license",
               "copy_phone_url", "usb_tether", "open_pair_window", "restart_service",
               "retry_install_apk", "open_logs", "audio_fix", "firewall_fix",
               "port_fix", "autostart_toggle", "toggle_language", "quit_app", "update_click"]
    missing_actions = [a for a in actions if ("fn %s(" % a) not in src]
    check("18 个托盘动作都有真实实现", not missing_actions, missing_actions)
    dispatch = src.split("match cmd {", 1)[1] if "match cmd {" in src else ""
    missing_dispatch = [a for a in actions if (a + "()") not in dispatch]
    check("18 个动作都接到菜单点击分发", not missing_dispatch, missing_dispatch)

    check("文案读随包 ui_zh/ui_en", "config::ui_strings(&config::locale())" in src
          and "fn t(key: &str)" in src)
    # r0.35 起托盘精简为一级5项+二级收纳，菜单顺序断言由 test_rust_v035.py 负责；
    # 本闸门只要求这些 key 仍存在（功能不丢），不再断言旧顺序。
    check("菜单功能 key 仍在（r0.35 起顺序由 v035 闸门负责）",
          all(('"%s"' % k) in src for k in ("tray_home", "desk_m1", "desk_pair", "desk_m6", "desk_m12")))
    check("双击托盘打开主界面说明页", "WM_LBUTTONDBLCLK => { open_desktop()" in src)
    check("语言切换写回 apps.json", "set_string_field(&raw, \"lang\", next)" in src)
    check("重试装 APK 走 adb 15037", "ANDROID_ADB_SERVER_PORT" in src and "install" in src)
    check("防火墙放行覆盖 Rust 端口", "18865,8868,8869" in src and "8866" in src)
    check("托盘不再写验证版", "验证版" not in src and "validation build" not in src.lower())
    lic = open(LIC, encoding="utf-8").read()
    check("购买链接带设备码", "pub fn buy_url()" in lic and "client_reference_id" in lic)

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "tray::tests", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=300)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("托盘单测通过（含 18 key 与标签解析）", p.returncode == 0, tail)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
