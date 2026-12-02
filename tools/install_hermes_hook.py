#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令行入口：HERMES 接入 AgentDash 的安装 / 卸载 / 状态（v1.36）。

真正的实现在 `dashboard/hermes_hook.py`（v1.36 从本文件挪过去）——
原因：`package_pc.py` 只复制 `dashboard/ runtime/ platform-tools/ zoomcam/`，
**`tools/` 不进分发包**。v1.34/v1.35 把安装器放在这里，别人装完 AgentDash
根本拿不到，所以逻辑必须跟着 dashboard/ 走；这个文件只是给开发机/文档用的壳。

用法：
  python tools/install_hermes_hook.py             # 安装（幂等）
  python tools/install_hermes_hook.py --dry-run   # 只看要改什么
  python tools/install_hermes_hook.py --uninstall
  python tools/install_hermes_hook.py --status
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

import hermes_hook as H  # noqa: E402


def _print_status():
    s = H.status()
    print("HERMES 目录     : %s" % s["hermes_home"])
    print("HERMES 已安装   : %s" % ("是" if s["hermes_installed"] else "否"))
    print("通知脚本        : %s%s" % ("已装" if s["script_installed"] else "未装",
                                    "（旧了，建议重装）" if s["script_stale"] else ""))
    print("config.yaml 段  : %s" % ("已写" if s["hook_written"] else "未写"))
    for e in s["events"]:
        print("白名单 %-20s: %s" % (e, "已登记" if s["allowed"][e] else "未登记"))
    print("整体可用        : %s" % ("是" if s["ready"] else "否"))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="HERMES -> AgentDash 接入安装器")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args(argv)
    if a.status:
        return _print_status()
    res = H.uninstall() if a.uninstall else H.install(dry=a.dry_run)
    for m in res.get("messages", []):
        print(m)
    if not res.get("ok"):
        print(res.get("error"), file=sys.stderr)
        return res.get("code", 1)
    if a.dry_run:
        return 0
    if a.uninstall:
        print("卸载完成（config.yaml 的备份保留着，需要可自行还原）")
        return 0
    print("\n装好了。生效条件：")
    print("  * Desktop / TUI 需要**开新会话**（钩子在构建 agent 时注册）")
    print("  * 审批：事件日志出现「待确认：…」，手机 TTS 念「需要你确认」")
    print("  * 完成：每轮回答结束出现「已完成：…」，TTS 念「任务完成了」")
    print("  * 都只是通知——HERMES 那边的确认还得你在电脑上点")
    return 0


if __name__ == "__main__":
    sys.exit(main())
