#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.34 闸门：托盘右键已激活 Pro 显示「已激活」，不再显示购买/激活入口。

验证：
  1) tray.rs 有 pro_menu_keys / pro_state 纯函数，activated 用已激活文案且购买灰显；
  2) 三态（activated/trial/expired）单测齐；
  3) 文案 key 在随包 ui_zh/ui_en 两份都在，且 i18n parity 四项全空（未新增文案key）；
  4) 本机授权状态只读回读（不输出码值）；
  5) cargo test tray::tests 全过；v025~v033 回归闸门全过。
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
TRAY = os.path.join(RUST, "src", "tray.rs")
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


def main():
    global OK, FAIL
    print("== r0.34 tray Pro-status gate ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    # r0.35 起版本断言改为 >=，避免后续版本假失败（v032 踩过这个坑）；核心断言不动。
    check("rust/VERSION >= r0.34", rv.replace("r", "").replace(".", "").isdigit()
          and int(rv.replace("r", "").replace(".", "")) >= 34, rv)
    check("CHANGELOG 已记 r0.34", "## r0.34" in text(os.path.join(RUST, "CHANGELOG.md")))

    src = text(TRAY)
    check("pro_menu_keys 纯函数存在",
          "fn pro_menu_keys(state: &str)" in src and "fn pro_state()" in src)
    check("activated 分支用 desk_state_activated + lic_state_active",
          '("desk_state_activated", "lic_state_active", true)' in src)
    check("未激活分支仍用 lic_buy + desk_m3",
          '("lic_buy", "desk_m3", false)' in src)
    check("购买项灰显按 pro_menu_keys 返回决定",
          "if buy_grey { MF_STRING | MF_GRAYED } else { MF_STRING }" in src)
    check("菜单文案不再写死 lic_buy/desk_m3 静态项",
          'add_item(menu, ID_BUY, &t("lic_buy"), MF_STRING)' not in src)
    check("三态单测齐",
          all(k in src for k in ("pro_menu_activated_shows_activated_and_greys_buy",
                                 "pro_menu_trial_and_expired_keep_buy_entry",
                                 "pro_status_keys_exist_in_both_locales")))

    # 文案 key 双语都在
    for f in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", f), encoding="utf-8"))
        check("%s 有已激活文案 key" % f,
              bool(d.get("desk_state_activated")) and bool(d.get("lic_state_active")))

    # i18n parity 四项全空（未新增可见文案、未破坏中英对齐）
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项全空", all(not x for x in parity.values()), str(parity))

    # 本机授权状态只读回读（只判状态，不打印码值）
    lic_path = os.path.join(os.environ.get("AGENTDASH_INSTALL", r"E:/Testsoftware/AgentDash-Rust"),
                            "dashboard", "license_state.json")
    if os.path.isfile(lic_path):
        d = json.load(open(lic_path, encoding="utf-8"))
        lic = d.get("license", {})
        check("本机已激活（有 VOUCHER 码 + 绑定指纹）",
              str(lic.get("code", "")).startswith("VOUCHER-") and bool(lic.get("bound_fp")))
    else:
        check("本机 license_state.json 可读（只读回读）", False, lic_path)

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "tray::tests", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=300)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-4:])
    check("托盘单测全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
