#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v1.49 闸门：看门狗必须监护托盘，且判据严格、拉起脱离作业对象。

起因：2026-12-03 托盘消失没人拉（看门狗只管 server/mic/zoomcam），
用户「有 BUG 肯定要修复」。本闸门保证：
  1. watchdog.py 有 find_tray_pids / ensure_tray / once() 调用
  2. 判据是**路径 + 进程名**，不是裸 tray_v2.py 字样（会误伤别的 Python 进程）
  3. 拉起用 BREAKAWAY_FROM_JOB，否则从 WorkBuddy 对话起的托盘会被作业对象回收
  4. 升级暂停标记之后才拉托盘（不在安装器切目录时插一脚）
  5. 有 cooldown，不让失败时每 15 秒狂拉
  6. 不动 server 的健康判定逻辑（只增量）
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(ROOT, "dashboard", "watchdog.py")

passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print("  PASS  " + name)
    else:
        failed += 1
        print("  FAIL  " + name)


def main():
    s = io.open(P, encoding="utf-8").read()
    print("v1.49 watchdog-tray gate: %s" % P)

    check("TRAY 常量指向本项目 tray_v2.py",
          'TRAY = os.path.join(DASH, "tray_v2.py")' in s)

    check("find_tray_pids 存在", "def find_tray_pids():" in s)
    check("托盘判据含 tray_v2.py 字样",
          '"tray_v2.py" not in cl' in s)
    check("托盘判据含路径过滤（不误伤别的 pythonw）",
          "here not in os.path.normcase(cl)" in s and
          'os.path.normcase(os.path.dirname(os.path.abspath(TRAY)))' in s)
    check("托盘判据含进程名 python 过滤",
          '"python" not in name' in s)

    check("ensure_tray 存在", "def ensure_tray():" in s)
    check("拉起用 BREAKAWAY_FROM_JOB（脱离父作业对象）",
          "0x01000000 | 0x00000008 | 0x00000200" in s)
    check("拉起有三档降级兜底",
          s.count("0x01000000 | 0x00000008 | 0x00000200") >= 2 and
          "0x00000008 | 0x00000200" in s)
    check("拉起 cwd=ROOT（托盘相对路径能找到 runtime）",
          "subprocess.Popen([PYW, TRAY], cwd=ROOT" in s)
    check("拉完二次确认进程真的在",
          'return "relaunched" if find_tray_pids() else "launch-no-process"' in s)
    check("有 cooldown 防止狂拉",
          "_TRAY_COOLDOWN = 30" in s and "now - _last_tray_try < _TRAY_COOLDOWN" in s)
    check("拉起过程写独立日志",
          "watchdog-tray-spawn.log" in s)

    check("once() 里调用了 ensure_tray()",
          "tray_state = ensure_tray()" in s)
    # 顺序：升级标记检查 -> USB -> 托盘 -> server 健康
    i_up = s.index(".agentdash-updating")
    i_tr = s.index("tray_state = ensure_tray()")
    i_sp = s.index("split = is_split()")
    check("升级暂停先于托盘；托盘先于 server 检查", i_up < i_tr < i_sp)

    # 不动原有 server 逻辑
    for name, needle in [
        ("原 is_healthy() 保留", "def is_healthy():"),
        ("原 find_server_pids() 保留", "def find_server_pids():"),
        ("原 is_split() 保留", "def is_split():"),
        ("原 kill_server() 保留", "def kill_server():"),
        ("原 launch_server() 保留", "def launch_server():"),
        ("原跨进程锁保留", "def _acquire_lock():"),
        ("原升级暂停钩子保留", "watchdog paused"),
    ]:
        check(name, needle in s)

    print("\n%d passed, %d failed" % (passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
