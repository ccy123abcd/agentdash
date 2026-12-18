#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.31 闸门：修 IMMDevice.GetId vtable 槽位，默认播放设备识别恢复。

r0.30 的 audio_guard 把 IMMDevice.GetId 误当 vtable 索引 4（实为索引 5），
拿到的端点 ID 一直是空串，guard_once 因此误报 default:"" 且不会识别虚拟线占用。
本闸门用三条独立证据锁住：源码槽位 + 单测 offset_of + 实机 CLI 与 Python 工具对齐。
"""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
GUARD = os.path.join(RUST, "src", "audio_guard.rs")
CHANGELOG = os.path.join(RUST, "CHANGELOG.md")
VERSION = os.path.join(RUST, "VERSION")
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


def python_default_render():
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "tools", "audio_route.py"), "render"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    for line in (r.stdout or "").splitlines():
        if "默认设备 (eConsole)" in line and ":" in line:
            return line.split(":", 1)[1].strip()
    return ""


def main():
    global OK, FAIL
    print("== r0.31 IMMDevice.GetId vtable slot fix ==")
    g = text(GUARD)
    check("DeviceVtbl 补上 GetId 前的填充槽",
          "_activate: usize," in g and "_pad: usize," in g
          and "get_id: unsafe extern" in g,
          "DeviceVtbl 结构")
    check("GetId 槽位注释写明索引 5",
          "索引 5" in g and "r0.31" in g)
    check("临时调试输出已移除", "[dbg]" not in g and 'eprintln!("[dbg]' not in g)
    check("单测锁住 offset_of(GetId)=5",
          "offset_of!(DeviceVtbl, get_id)" in g
          and "device_get_id_vtable_slot" in g)

    rv = text(os.path.join(RUST, "VERSION")).strip()
    check("rust/VERSION 至少 r0.31",
          rv.startswith("r0.") and int(rv[3:]) >= 31, rv)
    check("rust/CHANGELOG.md 已记 r0.31", "## r0.31" in text(CHANGELOG))

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
         "--release", "audio_guard", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=300)
    tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-8:])
    check("audio_guard 单测全过（含槽位回归）",
          p.returncode == 0 and "device_get_id_vtable_slot ... ok" in p.stdout,
          tail)

    # 实机 CLI：当前默认不是虚拟线时应原样报告真实设备名，不能空、不能误改。
    rc, out, err, j = run_guard("--render-guard-once")
    py_default = python_default_render()
    check("--render-guard-once 返回 ok 且不改设备",
          rc == 0 and isinstance(j, dict) and j.get("ok") is True
          and j.get("restored") is False,
          (out + err)[:300])
    check("默认播放设备名不再为空",
          isinstance(j, dict) and bool(j.get("default")),
          out[:300])
    check("Rust 与 Python 工具看到的默认设备一致",
          bool(py_default) and j.get("default") == py_default,
          "rust=%r python=%r" % (j.get("default"), py_default))
    check("实跑无临时调试输出", "[dbg]" not in err, err[:300])

    rc, out, err, j = run_guard("--restore-audio")
    check("--restore-audio 仍安全返回 ok",
          rc == 0 and isinstance(j, dict) and j.get("ok") is True
          and j.get("restored") is False,
          (out + err)[:300])
    check("恢复路径无临时调试输出", "[dbg]" not in err, err[:300])

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


def run_guard(flag):
    r = subprocess.run(
        [EXE, flag], cwd=RUST, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=20)
    data = {}
    try:
        data = json.loads(r.stdout.strip())
    except Exception:
        pass
    return r.returncode, r.stdout.strip(), (r.stderr or ""), data


if __name__ == "__main__":
    main()
