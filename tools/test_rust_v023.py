#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.23 闸门：mic 唤醒由 mic_auto 驱动，不再被空意图文件挡住。

r0.22 真机终验发现：双击新装 r0.22 后手机服务没被主动唤醒——
wake_once() 读的是新版安装目录下新建的空 device_intent.json，
intent.mic=false 导致不 push，手机停在待机，必须手动关开。
前端 loadConfig 的 micStart 只在 WebView 重载时跑，救不了"手机页面一直开着"的场景。

r0.23：mic 唤醒条件从 `intent.mic && mic_auto` 改成只看 `mic_auto`
（用户设置页的持久开关，关麦仍不唤）；cam 仍严格按意图，隐私红线不变。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAKE = os.path.join(ROOT, "rust", "src", "wake.rs")
CARGO = os.path.join(ROOT, "rust", "Cargo.toml")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def main():
    s = open(WAKE, encoding="utf-8").read()
    check("wake 文件存在且含 wake_once", "pub fn wake_once" in s)
    # mic 唤醒那一行不能再用 intent.mic 作条件
    mic_lines = [l for l in s.splitlines() if "MIC_SVC, \"mic.start\"" in l]
    check("mic push 条件不依赖 intent.mic",
          bool(mic_lines) and all("intent.mic" not in l for l in mic_lines), mic_lines)
    check("mic push 由 mic_auto 驱动", any("mic_auto && push(MIC_SVC" in l for l in s.splitlines()))
    # 摄像头隐私红线不能动
    cam_lines = [l for l in s.splitlines() if "CAM_SVC, \"cam.start\"" in l]
    check("cam 仍按 intent.cam 且 pro 唤醒",
          any("intent.cam" in l for l in cam_lines) and any("pro &&" in l for l in cam_lines), cam_lines)

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", CARGO, "--release", "--", "--test-threads=1"],
        cwd=ROOT, capture_output=True, text=True, timeout=600)
    check("Rust 串行单测全过", p.returncode == 0 and "test result: ok" in p.stdout,
          p.stdout[-600:])

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
