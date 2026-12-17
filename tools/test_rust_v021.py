#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.21 闸门：修 r0.20 启动器闪退（bat 换行/编码/PowerShell 折行）。

根因：cleanup_old.bat 当时是 LF + 中文注释 + caret 折行，cmd 在 chcp 65001 下
把 rem/taskkill 行解析乱，清理整段没跑，双击窗口一闪就退。

本闸门验证：
  1) 源脚本是 CRLF + 纯 ASCII + 无 caret 折行；
  2) PowerShell 单行命令语法正确，干跑能识别 watchdog 且继续执行到 taskkill；
  3) 打包模板用 write_bat() 写 CRLF 的 .bat，不再用 write_text()。
不碰生产进程：干跑把 Stop-Process / taskkill 替换成 echo。
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
CLEANUP = os.path.join(RUST, "tools", "cleanup_old.bat")
PACKAGE = os.path.join(RUST, "tools", "package_rust.py")
OK = FAIL = SKIP = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("PASS", name)
    else:
        FAIL += 1; print("FAIL", name, detail)


def skip(name, why):
    global SKIP
    SKIP += 1; print("SKIP", name, why)


def main():
    global OK, FAIL
    print("== r0.21 bat parser gate ==")
    data = open(CLEANUP, "rb").read()
    text = data.decode("utf-8", "replace")

    check("清理脚本是 CRLF", data.count(b"\r\n") > 0
          and data.count(b"\r\n") == data.count(b"\n"),
          (data.count(b"\r\n"), data.count(b"\n")))
    check("清理脚本纯 ASCII（无中文注释）", all(b < 128 for b in data),
          sum(1 for b in data if b > 127))
    check("无 caret 折行", "^\r\n" not in text and "^\n" not in text)
    check("PowerShell 命令是单行", "Where-Object" in text
          and "Get-CimInstance Win32_Process" in text)

    pkg = open(PACKAGE, encoding="utf-8").read()
    check("打包模板用 write_bat 写 .bat",
          "def write_bat(" in pkg
          and 'write_bat(os.path.join(root, "启动AgentDash.bat"), launch)' in pkg)

    dry = text.replace("Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue",
                       "Write-Output ('WOULD_KILL=' + $p.ProcessId)")
    dry = dry.replace("taskkill /IM agentdash-rust.exe /F >nul 2>&1", "echo WOULD_TASKKILL")
    dry = dry.replace("Remove-ItemProperty -Path $k -Name $x.Name -ErrorAction SilentlyContinue",
                      "Write-Output ('WOULD_DEL_RUN=' + $x.Name)")
    dry = dry.replace("& reg.exe export 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run' $bk /y | Out-Null;",
                      "Write-Output 'WOULD_BACKUP_RUN';")
    dry = dry.replace(' } }" >nul 2>&1', ' } }"')
    dry = dry.replace(' } } }" >nul 2>&1', ' } } }"')
    tmp = os.path.join(tempfile.gettempdir(), "v021_cleanup_gate.bat")
    with open(tmp, "wb") as f:
        f.write(dry.encode("utf-8"))
    p = subprocess.run(["cmd", "/c", tmp], cwd=os.path.dirname(CLEANUP),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")

    check("干跑无 cmd/PowerShell 解析错误", "not recognized" not in err and "CommandNotFound" not in err,
          err[-500:])
    check("干跑执行到 taskkill", "WOULD_TASKKILL" in out, out[-300:])
    if "WOULD_KILL=" in out:
        check("干跑识别到进程", True, out.strip().splitlines()[0][:120])
    else:
        skip("干跑识别到进程", "本机当前无 agentdash-rust watchdog 进程")
    if "WOULD_DEL_RUN=" in out:
        check("干跑识别到旧 Python 自启值", True,
              [l for l in out.splitlines() if "WOULD_DEL_RUN=" in l][0][:120])
    else:
        skip("干跑识别到旧 Python 自启值", "本机 Run 中已无旧 Python 项")
    check("干跑不误删 AgentDashRust 自启值", "WOULD_DEL_RUN=AgentDashRust" not in out, out[-300:])

    print("RESULT pass=%d fail=%d skip=%d" % (OK, FAIL, SKIP))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
