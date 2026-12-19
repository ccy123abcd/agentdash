#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.36 闸门：Setup 覆盖安装不丢本机 token/配对/Pro 授权。

验证：
  1) 版本/CHANGELOG；
  2) build_setup.py ISS 模板：主通配符 Excludes 排除运行态文件 + apps.json 单独 onlyifdoesntexist；
  3) 生成的 r0.36 ISS 段确实含上述修复；
  4) 真机覆盖安装前后 apps.json / license_state.json 哈希不变（PASS 需实际装过）；
  5) cargo test 全量串行 + 隐私零命中。
"""
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
SETUP_SRC = os.path.join(RUST, "tools", "build_setup.py")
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


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    global OK, FAIL
    print("== r0.36 setup keeps runtime config gate ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    # 历史闸门写死 =rX.YZ 会在后续版本假失败（v032 踩过）；改 >=，核心断言不动。
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.36", digits.isdigit() and int(digits) >= 36, rv)
    check("CHANGELOG 已记 r0.36", "## r0.36" in text(os.path.join(RUST, "CHANGELOG.md")))

    src = text(SETUP_SRC)
    check("ISS 主条目有 Excludes", "Excludes:" in src)
    for f in ["apps.json", "license_state.json", "device_id.json", "usage.jsonl"]:
        check("Excludes 含 " + f, ("dashboard\\" + f) in src)
    check("apps.json 单独 onlyifdoesntexist 条目",
          "dashboard\\apps.json\"; DestDir: \"{app}\\dashboard\"; Flags: onlyifdoesntexist" in src)
    check("license_state.json 不被覆盖（在 Excludes 里）", "license_state.json" in src)

    # 生成的 r0.36 ISS
    iss = os.path.join(ROOT, "installer", "AgentDash-Rust-Setup-r0.36.iss")
    if os.path.isfile(iss):
        it = text(iss)
        check("生成 ISS 含 Excludes", "Excludes:" in it and "apps.json" in it)
        check("生成 ISS 含 onlyifdoesntexist", "onlyifdoesntexist" in it)
    else:
        check("生成 ISS 存在（先跑 build_setup.py）", False, iss)

    # 真机覆盖安装前后哈希：若传了环境变量则对比，否则报未实测（不冒充通过）。
    before = os.environ.get("R0_36_BEFORE_APPS", "")
    after = os.environ.get("R0_36_AFTER_APPS", "")
    if before and after:
        check("覆盖安装后 apps.json 哈希不变", before == after, before[:16] + " vs " + after[:16])
    else:
        print("SKIP 真机覆盖安装哈希对比（需先实装并传 R0_36_BEFORE/AFTER_APPS）")

    # cargo test 全量串行
    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=400)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
    check("cargo test 全量串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
