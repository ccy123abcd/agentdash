#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.39 闸门：窗口管家「记忆当前窗口位置」点击无效/不保存修复。

根因：点托盘菜单那一刻前台已经变成 shell/托盘菜单（explorer 在黑名单），
旧实现直接 GetForegroundWindow() 只能拿到 explorer → None，点了没反应；
save() 失败也返回 Some 把失败当成功。

修法：后台线程 150ms 记录最近一个可记忆的前台窗口快照（FocusSnap，300s 有效），
「记忆 / 不再记忆」用快照；写盘失败回滚内存表并明确返回 SaveFailed。

验证：
  1) 版本 >= r0.39 / CHANGELOG；
  2) window_keeper.rs 快照/回滚/新 API 源码断言 + tray.rs 新提示接线；
  3) 双语 key 齐（wk_tip_savefail / wk_tip_notmemorized）+ parity 四项空；
  4) 敏感扫描零命中；
  5) cargo test 全量串行（含 3 项新单测，132 项；真机 live 测 ignored）；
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
WK = os.path.join(RUST, "src", "window_keeper.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.39.zip")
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
    print("== r0.39 window keeper remember: foreground snapshot + save-failure rollback ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.39", digits.isdigit() and int(digits) >= 39, rv)
    check("CHANGELOG 已记 r0.39", "## r0.39" in text(os.path.join(RUST, "CHANGELOG.md")))

    wsrc = text(WK)
    tsrc = text(TRAY)

    # —— 快照机制 ——
    check("新增 FocusSnap 快照结构", "struct FocusSnap" in wsrc)
    check("快照 300s 过期（FOCUS_TTL）", "const FOCUS_TTL" in wsrc and "FOCUS_TTL" in wsrc)
    check("capture_foreground 读前台窗口（可见/未最小化/黑名单/尺寸）",
          "unsafe fn capture_foreground()" in wsrc and "IsIconic(hwnd)" in wsrc
          and "is_blacklisted(&proc)" in wsrc and "w < 300 || h < 200" in wsrc)
    check("后台线程持续记录快照（wk-focus / store_snapshot）",
          'name("wk-focus"' in wsrc and "store_snapshot(proc, rect)" in wsrc)
    check("last_target 读取未过期快照", "pub fn last_target()" in wsrc and "s.at.elapsed() > FOCUS_TTL" in wsrc)
    check("remember_current 用快照不再现读前台",
          "pub fn remember_current()" in wsrc and "last_target().ok_or(RememberErr::NoTarget)" in wsrc)
    check("remember_foreground 已移除", "remember_foreground" not in wsrc and "remember_foreground" not in tsrc)

    # —— 保存失败回滚/提示 ——
    check("RememberErr::{NoTarget,SaveFailed} 区分结果",
          "pub enum RememberErr" in wsrc and "NoTarget," in wsrc and "SaveFailed," in wsrc)
    check("写盘失败回滚内存表（恢复旧值/移除新值）",
          "Err(RememberErr::SaveFailed)" in wsrc and "s.remove(&proc);" in wsrc
          and "s.insert(proc.clone(), old);" in wsrc)
    check("forget_current 走快照 + 区分未记忆/保存失败",
          "pub fn forget_current()" in wsrc and "pub enum ForgetErr" in wsrc
          and "Err(ForgetErr::NotMemorized)" in wsrc)
    check("tray wk_remember 用 remember_current 并提示 savefail",
          "remember_current()" in tsrc and "RememberErr::SaveFailed" in tsrc and "wk_tip_savefail" in tsrc)
    check("tray wk_forget 用 forget_current 并提示 notmemorized",
          "forget_current()" in tsrc and "ForgetErr::NotMemorized" in tsrc and "wk_tip_notmemorized" in tsrc)
    check("新单测齐（快照记忆/过期/保存失败回滚/真机联调）",
          "fn snapshot_remember_and_forget_persist()" in wsrc
          and "fn stale_snapshot_is_ignored()" in wsrc
          and "fn save_failure_rolls_back_and_reports()" in wsrc
          and "fn live_capture_remember_restore()" in wsrc and "#[ignore]" in wsrc)

    # —— 双语 key + parity ——
    newkeys = ["wk_tip_savefail", "wk_tip_notmemorized"]
    for f in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", f), encoding="utf-8"))
        check("%s 新增 2 个 key 齐" % f, all(d.get(k) for k in newkeys))
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    check("i18n UI_ZH/UI_EN 两边都有新 key",
          all(k in i18n.UI_ZH and k in i18n.UI_EN for k in newkeys))
    parity = i18n.check_parity()
    check("i18n parity 四项全空", all(not x for x in parity.values()), str(parity))

    # —— 敏感扫描 ——
    priv = re.compile(r'(?i)(sk-[A-Za-z0-9]{16,}|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for p in (WK, TRAY, os.path.join(RUST, "assets", "ui_zh.json"), os.path.join(RUST, "assets", "ui_en.json")):
        check("敏感零命中: " + os.path.basename(p), not priv.search(text(p)))

    # —— cargo test 全量串行 ——
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
    m = re.search(r"(\d+) passed; 0 failed; (\d+) ignored", p.stdout)
    check("单测数 >= 132（含 3 项新单测；live 测 ignored）",
          bool(m) and int(m.group(1)) >= 132 and int(m.group(2)) >= 1, tail)

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            check("zip 内 VERSION = r0.39",
                  "AgentDash-Rust-r0.39/VERSION" in names and
                  z.read("AgentDash-Rust-r0.39/VERSION").decode().strip() == "r0.39")
    else:
        print("SKIP zip 未构建（打包后重跑本闸门）")

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
