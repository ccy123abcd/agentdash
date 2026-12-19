#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.32 闸门：随包看板的摄像头关闭态修正（关闭 ≠ 异常）。

Rust 源码未改，只重打包共享 dashboard/index.html；本闸门确认版本号、源码判定、
专项闸门与(zip 构建后的)包内文件一致。
"""
import os
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
INDEX = os.path.join(ROOT, "dashboard", "index.html")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.32.zip")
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
    print("== r0.32 camera closed-state package gate ==")
    # 历史闸门：后续版本会继续推进 VERSION，这里只断言它不低于 r0.32。
    rv = text(os.path.join(RUST, "VERSION")).strip()
    def _ge(a, b):
        return tuple(int(x) for x in a.lstrip("r").split(".")) >= tuple(int(x) for x in b.split("."))
    check("rust/VERSION >= r0.32", rv.startswith("r") and _ge(rv, "0.32"), rv)
    check("CHANGELOG 已记 r0.32", "## r0.32" in text(os.path.join(RUST, "CHANGELOG.md")))
    html = text(INDEX)
    check("看板只在 on=true 时把 error 当异常",
          "if (c.on && c.error)" in html and "if (c.error)" not in html)
    check("看板关闭态是黄色 st_closed",
          "rset('riCam', 'warn', T('st_closed'))" in html)

    p = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "test_cam_rail_closed_v169.py")],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=60)
    check("v1.69 摄像头关闭态闸门 11/11",
          p.returncode == 0 and "RESULT pass=11 fail=0" in p.stdout,
          (p.stdout + p.stderr)[-400:])

    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            names = z.namelist()
            member = "AgentDash-Rust-r0.32/dashboard/index.html"
            check("zip 内带修正后的看板",
                  member in names and "if (c.on && c.error)" in
                  z.read(member).decode("utf-8", "replace"))
            check("zip 内 VERSION = r0.32",
                  "AgentDash-Rust-r0.32/VERSION" in names and
                  z.read("AgentDash-Rust-r0.32/VERSION").decode().strip() == "r0.32")
    else:
        check("zip 已构建（构建后重跑本闸门）", False, ZIP)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
