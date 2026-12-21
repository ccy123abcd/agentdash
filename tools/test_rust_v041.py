#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.41 闸门：Rust 自动更新循环对齐 Python v1.04 `_auto_update_loop`。

用户需求（2026-12-20）：「按照以前 Python 的这种逻辑去做这个 Rust 版本」。

Python 逻辑（dashboard/server.py `_auto_update_loop`）：
  auto_update 开关打开时每小时检查一次；有新版（available）且不忙 → 后台自动下载；
  真正切换/安装仍需用户确认（不自动 install）；开关默认关。

Rust 实现：
  - updater.rs 新增 `auto_update_enabled()`（读 apps.json 的 auto_update，默认 false）、
    `should_auto_download(auto_on, available, busy_now)`（纯函数）、
    `start_auto_update()`（线程名 auto-update，循环 auto_update_tick + 睡 3600s）、
    `auto_update_tick()`（开关关直接返回；开 → check_json() → available 且不忙 → start_download()；
    绝不调用 install_json()）；
  - main.rs 在后台线程启动区调用 `updater::start_auto_update()`；
  - 单测 2 项（开关读取 / 自动下载真值表）。

验证：
  1) 版本 >= r0.41 / CHANGELOG；
  2) updater.rs / main.rs 源码断言（含「不自动 install」）；
  3) 双语 auto_update 文案齐 + parity 四项空；
  4) 敏感扫描零命中；
  5) cargo test 全量串行（>= 136 项）；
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
UPD = os.path.join(RUST, "src", "updater.rs")
MAIN = os.path.join(RUST, "src", "main.rs")
SERVER = os.path.join(ROOT, "dashboard", "server.py")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.41.zip")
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


def fn_body(src, sig):
    """取以 sig 开头的函数体（到下一个顶层 fn/pub fn 前，粗略但够用）。"""
    start = src.index(sig)
    rest = src[start + len(sig):]
    m = re.search(r"\n(?:pub )?fn ", rest)
    return rest[:m.start()] if m else rest


def main():
    global OK, FAIL
    print("== r0.41 rust auto-update loop (align Python v1.04 _auto_update_loop) ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.41", digits.isdigit() and int(digits) >= 41, rv)
    check("CHANGELOG 已记 r0.41", "## r0.41" in text(os.path.join(RUST, "CHANGELOG.md")))

    # 对齐参照仍在
    check("Python 参照 _auto_update_loop 仍在 dashboard/server.py",
          "def _auto_update_loop()" in text(SERVER) and "time.sleep(3600)" in text(SERVER))

    usrc = text(UPD)
    check("auto_update_enabled 读 apps.json 的 auto_update（默认 false）",
          "pub fn auto_update_enabled() -> bool" in usrc and 'get("auto_update")' in usrc
          and "unwrap_or(false)" in usrc)
    check("should_auto_download 纯函数（auto_on && available && !busy）",
          "pub fn should_auto_download(auto_on: bool, available: bool, busy_now: bool) -> bool" in usrc
          and "auto_on && available && !busy_now" in usrc)
    check("start_auto_update 线程名 auto-update + 每小时 3600s 循环",
          "pub fn start_auto_update()" in usrc and 'name("auto-update"' in usrc
          and "Duration::from_secs(3600)" in usrc and "auto_update_tick()" in usrc)
    tick = fn_body(usrc, "fn auto_update_tick()")
    check("auto_update_tick：开关关直接返回", "if !auto_update_enabled() { return; }" in tick)
    check("auto_update_tick：先 check_json() 再判断", "check_json()" in tick)
    check("auto_update_tick：available 且不忙才 start_download()",
          'status == "available"' in tick and "should_auto_download" in tick and "start_download()" in tick)
    check("auto_update_tick：绝不自动 install_json()", "install_json" not in tick)
    check("main.rs 启动后台 auto-update 循环", "updater::start_auto_update();" in text(MAIN))

    # 单测
    check("新增 2 项单测（开关读取 / 自动下载真值表）",
          "fn auto_update_enabled_reads_switch()" in usrc and "fn auto_download_truth_table()" in usrc)

    # 双语 key + parity
    keys = ["set_auto_update", "set_auto_update_hint"]
    for f in ("ui_zh.json", "ui_en.json"):
        d = json.load(open(os.path.join(RUST, "assets", f), encoding="utf-8"))
        check("%s 含自动更新文案 key" % f, all(d.get(k) for k in keys))
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n
    check("i18n UI_ZH/UI_EN 两边都有自动更新 key",
          all(k in i18n.UI_ZH and k in i18n.UI_EN for k in keys))
    parity = i18n.check_parity()
    check("i18n parity 四项全空", all(not x for x in parity.values()), str(parity))

    # 敏感扫描
    # 兑换码前缀区分大小写（避免把 agentdash-rust-install-*.ps1 文件名误报成兑换码）
    priv = re.compile(r'((?i:sk-[A-Za-z0-9]{16,})|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for p in (UPD, MAIN, os.path.join(RUST, "assets", "ui_zh.json"), os.path.join(RUST, "assets", "ui_en.json")):
        check("敏感零命中: " + os.path.basename(p), not priv.search(text(p)))

    # cargo test 全量串行
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
    m = re.search(r"(\d+) passed; 0 failed; (\d+) ignored", p.stdout)
    check("单测数 >= 136（含 2 项新单测；live 测 ignored）",
          bool(m) and int(m.group(1)) >= 136 and int(m.group(2)) >= 1, tail)

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            check("zip 内 VERSION = r0.41",
                  "AgentDash-Rust-r0.41/VERSION" in names and
                  z.read("AgentDash-Rust-r0.41/VERSION").decode().strip() == "r0.41")
            # 防呆：package_rust.py 只复制 target/release 的 exe，不会自己 cargo build。
            # 只跑 cargo test 不会更新主 exe，必须 cargo build --release 后再打包，
            # 否则新包会悄悄带上旧版 exe（2026-12-20 r0.41 首次打包踩过）。
            # 仅在仓库版本仍是 r0.41 时比较（后续版本 target/release 已是新版，历史闸门不假失败）。
            import hashlib
            rel_exe = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
            if rv == "r0.41" and os.path.isfile(rel_exe):
                a = hashlib.md5(open(rel_exe, "rb").read()).hexdigest()
                b = hashlib.md5(z.read("AgentDash-Rust-r0.41/agentdash-rust.exe")).hexdigest()
                check("zip 内 exe 与 target/release 一致（已 cargo build --release）", a == b, a + " vs " + b)
    else:
        print("SKIP zip 未构建（打包后重跑本闸门）")

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
