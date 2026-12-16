#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.22 闸门：修「打开 AgentDash 后麦克风默认不自动连上」。

根因两条：
  1) 页面加载只 syncMicAutoNative()，从不重新 micStart()；原生 autoStartMic
     只在 App 进程起来后 1.2s 跑一次，电脑晚开机 / WebView 重载就错过。
  2) MicService 待机被 UI 算作 on，micTick 的 10 拍重连只在 !on 分支跑，
     于是待机永远不自愈，必须手动关开一次。
  另：Rust 版没移植 Python wake.py 的「意图记录 + 开机 adb 唤醒」，
     手机先开、电脑后开时同样卡在待机。

验证：静态检查两处前端修复 + wake 模块接线 + cargo 单测（含临时文件落盘/回读）。
不碰生产服务、不写真码、不碰生产 logs（单测用临时路径 + 环境变量覆盖）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
FRONTEND = os.path.join(ROOT, "dashboard", "index.html")
MAIN = os.path.join(RUST, "src", "main.rs")
WAKE = os.path.join(RUST, "src", "wake.rs")
CARGO = os.path.join(RUST, "Cargo.toml")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def main():
    global OK, FAIL
    print("== r0.22 mic auto-connect gate ==")
    html = open(FRONTEND, encoding="utf-8").read()
    main_rs = open(MAIN, encoding="utf-8").read()
    wake_rs = open(WAKE, encoding="utf-8").read()

    # 前端：配置加载后按 mic_auto 主动 micStart（只在 loadConfig 里）
    check("页面加载后主动重试麦克风",
          "syncMicAutoNative();" in html
          and "if (prefOn('mic_auto'))" in html
          and "api.micStart(camHosts || location.hostname); } catch(e){}" in html)
    # 前端：standby 且服务端没收到流时限频重连
    check("待机状态单独限频重连",
          "micStandbyMiss" in html
          and "st.standby && micWanted && ++micStandbyMiss >= 8" in html
          and "micStandbyMiss = 0;" in html)
    check("开关切换时清待机计数",
          "micWanted = false; micMiss = 0; micStandbyMiss = 0;" in html)

    # Rust：wake 模块接线与隐私闸门
    check("wake 模块已声明", "mod wake;" in main_rs)
    check("非闸门启动时记录意图并唤醒", "wake::start();" in main_rs)
    check("摄像头只在意图为真时唤", "intent.cam && push(CAM_SVC" in wake_rs)
    # r0.23 修正：mic 唤醒改由 mic_auto 驱动，不再看空意图文件；cam 隐私条件不变。
    check("麦克风由 mic_auto 驱动且已授权",
          "mic_auto && push(MIC_SVC" in wake_rs
          and "let pro = pro_allowed();" in wake_rs)
    check("host 从本机网卡探测，不写固定 IP", "netinfo::refresh().usb" in wake_rs)
    check("闸门可覆盖意图路径", "AGENTDASH_RUST_INTENT" in wake_rs)

    p = subprocess.run(
        ["cargo", "test", "--manifest-path", CARGO, "--release",
         "wake::tests", "--", "--test-threads=1"],
        cwd=RUST, capture_output=True, text=True, timeout=300,
    )
    out = p.stdout + p.stderr
    tail = "\n".join(out.strip().splitlines()[-8:])
    check("wake 单测通过（含临时文件落盘）", p.returncode == 0, tail)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
