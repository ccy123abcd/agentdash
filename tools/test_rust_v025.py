#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.25 闸门：桌面应用图标 + 安装后自动创建电脑端快捷方式。

验证：
  1) dashboard/agent.ico 是多尺寸（16..256）新图标，不是旧的 64px 单尺寸绿点；
  2) make_shortcuts.bat 是 CRLF + 纯 ASCII + 单行 PowerShell；
  3) 打包脚本把快捷方式脚本打进包、启动器首次运行会调用它、并写 ASCII 启动器副本；
  4) 干跑（重定向到临时目录，不碰真实桌面）：生成的 .lnk 目标/图标/工作目录正确。
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON = os.path.join(ROOT, "dashboard", "agent.ico")
GEN = os.path.join(ROOT, "tools", "make_app_icon.py")
SC = os.path.join(ROOT, "rust", "tools", "make_shortcuts.bat")
PKG = os.path.join(ROOT, "rust", "tools", "package_rust.py")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def main():
    global OK, FAIL
    print("== r0.25 desktop icon + shortcut gate ==")
    raw = open(ICON, "rb").read()
    # ICO 头：reserved(2)+type(2)+count(2)，count 即尺寸帧数
    count = int.from_bytes(raw[4:6], "little") if len(raw) >= 6 else 0
    check("agent.ico 是多尺寸图标（>=6 帧）", count >= 6, count)
    check("agent.ico 体积合理（不是旧 64px 绿点）", len(raw) > 8000, len(raw))
    gen = open(GEN, encoding="utf-8").read()
    check("图标由脚本可复现生成", "SIZES = [16, 20, 24, 32, 48, 64, 128, 256]" in gen
          and "dashboard" in gen and "agent.ico" in gen)

    sc = open(SC, "rb").read()
    txt = sc.decode("utf-8", "replace")
    check("快捷方式脚本是 CRLF", sc.count(b"\r\n") > 0 and sc.count(b"\r\n") == sc.count(b"\n"))
    check("快捷方式脚本纯 ASCII", all(b < 128 for b in sc))
    check("快捷方式脚本无 caret 折行", "^\r\n" not in txt and "^\n" not in txt)
    check("快捷方式脚本建桌面 + 开始菜单快捷方式",
          "GetFolderPath('Desktop')" in txt and "GetFolderPath('Programs')" in txt
          and "WScript.Shell" in txt and "agent.ico" in txt)
    check("快捷方式名称 AgentDash 灵枢", "0x7075" in txt and "0x67A2" in txt)
    check("快捷方式只补缺不覆盖", "if (-not (Test-Path $p))" in txt)

    pkg = open(PKG, encoding="utf-8").read()
    check("打包带上 make_shortcuts.bat", '"make_shortcuts.bat"' in pkg)
    check("启动器调用快捷方式脚本",
          'make_shortcuts.bat" call "%~dp0rust\\\\tools\\\\make_shortcuts.bat' in pkg)
    check("打包写 ASCII 启动器副本", 'write_bat(os.path.join(root, "start-rust-test.bat"), launch)' in pkg)

    # 干跑：临时目录，不碰真实桌面
    with tempfile.TemporaryDirectory(prefix="agentdash-shortcut-") as td:
        root = os.path.join(td, "AgentDash-Test")
        tools = os.path.join(root, "rust", "tools")
        dash = os.path.join(root, "dashboard")
        out = os.path.join(td, "out")
        os.makedirs(tools); os.makedirs(dash); os.makedirs(out)
        shutil.copyfile(SC, os.path.join(tools, "make_shortcuts.bat"))
        shutil.copyfile(ICON, os.path.join(dash, "agent.ico"))
        open(os.path.join(root, "start-rust-test.bat"), "wb").write(b"@echo off\r\n")
        env = dict(os.environ)
        env["AGENTDASH_SHORTCUT_DIR"] = out
        p = subprocess.run(["cmd", "/c", os.path.join(tools, "make_shortcuts.bat")],
                           cwd=tools, env=env, capture_output=True, timeout=30)
        out_txt = p.stdout.decode("utf-8", "replace")
        err_txt = p.stderr.decode("utf-8", "replace")
        check("干跑无解析错误", "not recognized" not in err_txt and "CommandNotFound" not in err_txt,
              err_txt[-300:])
        lnks = [f for f in os.listdir(out) if f.endswith(".lnk")]
        check("干跑生成快捷方式", len(lnks) == 1, (lnks, out_txt[-200:]))
        if lnks:
            check("快捷方式文件名是 AgentDash 灵枢.lnk", lnks[0] == "AgentDash \u7075\u67a2.lnk", lnks[0])
            lnk_path = os.path.join(out, lnks[0]).replace("'", "''")
            ps = ("$ws=New-Object -ComObject WScript.Shell; $s=$ws.CreateShortcut('%s'); "
                  "Write-Output ($s.TargetPath+'|'+$s.IconLocation+'|'+$s.WorkingDirectory)" % lnk_path)
            r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                               capture_output=True, text=True, timeout=20)
            line = r.stdout.strip()
            check("快捷方式指向启动器", "start-rust-test.bat" in line, line)
            check("快捷方式带自定义图标", "dashboard\\agent.ico" in line.lower(), line)
            check("快捷方式工作目录是安装根", root.lower() in line.lower(), line)

    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
