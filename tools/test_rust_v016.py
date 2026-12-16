# -*- coding: utf-8 -*-
"""Rust r0.16 闸门：USB 网络共享自动开启（对齐 Python watchdog::ensure_usb_tether +
「已 root 手机默认每次都自动开」规则）。

背景：Python 版 watchdog.ensure_usb_tether 只有三态 auto/always/never，没有 root 判定；
Rust 版此前完全没有 adb / tether 逻辑。本版新增 rust/src/tether.rs，由 Rust watchdog
每轮巡检调用：
  · never  → 什么都不做（不主动关已开的 RNDIS，麦克风走 USB_ONLY）；
  · always → 手机在线且 rndis0 无 IP 就 `svc usb setFunctions rndis`；
  · auto   → 已 root 手机（adb shell 能找到 su/magisk，只查存在不执行 su）等同 always，
             跳过 WiFi 探测直接开；未 root 手机沿用 Python 行为（WiFi ping 通就不开）。

本闸门：
  · 静态锁住接线（tether.rs / main.rs --tether-once / watchdog 调用 / netinfo::refresh /
    adb 端口 15037 / 不执行 su / 打包带 adb / i18n 中英同步）；
  · 用假 adb.cmd + 假 ping.cmd 真跑 exe --tether-once 覆盖 12 个场景；
  · 改动文件隐私零命中。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PYTHON = os.path.join(ROOT, "runtime", "python", "python.exe")
passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


FAKE_ADB_PY = r'''# -*- coding: utf-8 -*-
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
port = os.environ.get("ANDROID_ADB_SERVER_PORT", "-")
args = sys.argv[1:]
with open(os.path.join(d, "adb_calls.log"), "a", encoding="utf-8") as f:
    f.write("port=%s | %s\n" % (port, " ".join(args)))
if args and args[0] == "devices":
    p = os.path.join(d, "devices.txt")
    if os.path.isfile(p):
        sys.stdout.write(open(p, encoding="utf-8").read())
    sys.exit(0)
if len(args) >= 4 and args[0] == "-s" and args[2] == "shell":
    cmd = args[3]
    with open(os.path.join(d, "shell_cmds.log"), "a", encoding="utf-8") as f:
        f.write(cmd + "\n")
    if "rndis0" in cmd:
        out = "rndis.txt"
    elif "wlan0" in cmd:
        out = "wlan.txt"
    elif "setFunctions" in cmd:
        sys.stdout.write("ok\n")
        sys.exit(0)
    elif "which su" in cmd:
        out = "root.txt"
    else:
        sys.exit(0)
    p = os.path.join(d, out)
    if os.path.isfile(p):
        sys.stdout.write(open(p, encoding="utf-8").read())
    sys.exit(0)
sys.exit(0)
'''

FAKE_PING_PY = r'''# -*- coding: utf-8 -*-
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(d, "ping_calls.log"), "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
sys.exit(0 if os.path.isfile(os.path.join(d, "ping_ok.flag")) else 1)
'''


def write_cmd(path, text):
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


def main():
    print("=== Rust r0.16 USB 共享自动开启闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.16", bool(m) and int(m.group(1)) >= 16, ver)

    # ---------- 静态检查 ----------
    tether_rs = os.path.join(RUST, "src", "tether.rs")
    chk("tether.rs 存在", os.path.isfile(tether_rs))
    src = open(tether_rs, encoding="utf-8").read() if os.path.isfile(tether_rs) else ""
    chk("adb 端口固定 15037", 'ADB_PORT: &str = "15037"' in src and "ANDROID_ADB_SERVER_PORT" in src)
    chk("下发命令对齐 Python（svc usb setFunctions rndis）", '"svc usb setFunctions rndis"' in src)
    chk("rndis0 已有 inet 时跳过", "ip -4 addr show rndis0" in src and 'contains("inet ")' in src)
    chk("冷却 15s", "COOLDOWN_SECS: u64 = 15" in src)
    chk("root 判定查 su / magisk", "which su" in src and "which magisk" in src)
    prod_src = src.split("#[cfg(test)]")[0]
    chk("root 判定绝不执行 su",
        "su -c" not in prod_src and "su 0" not in prod_src and 'Command::new("su")' not in prod_src)
    chk("adb 离线看 Windows RNDIS", "netinfo::refresh" in src)
    chk("三态解析 auto/always/never", all(x in src for x in ('"always"', '"never"', '"auto"')))
    chk("root 缓存 + 单测覆盖 rooted", "ROOT_CACHE_SECS" in src and "rooted_auto_enables_without_wifi_probe" in src)

    main_rs = open(os.path.join(RUST, "src", "main.rs"), encoding="utf-8").read()
    chk("main.rs 注册 tether 模块", "mod tether;" in main_rs)
    chk("main.rs 有 --tether-once 分支且早于 watchdog",
        "--tether-once" in main_rs and main_rs.find("--tether-once") < main_rs.find("--watchdog-loop"))
    chk("--tether-once 调 tether::cli_once", "tether::cli_once" in main_rs)

    wd_rs = open(os.path.join(RUST, "src", "watchdog.rs"), encoding="utf-8").read()
    chk("watchdog 每轮巡检调用 tether::ensure(false)", "crate::tether::ensure(false)" in wd_rs)
    net_rs = open(os.path.join(RUST, "src", "netinfo.rs"), encoding="utf-8").read()
    chk("netinfo 提供 refresh()（对齐 force=True）", "pub fn refresh() -> Info" in net_rs)

    pkg = open(os.path.join(RUST, "tools", "package_rust.py"), encoding="utf-8").read()
    chk("打包脚本带 platform-tools/adb.exe + 两个 DLL",
        all(x in pkg for x in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"))
        and "platform-tools/" in pkg)
    for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
        chk("仓库 platform-tools/%s 存在" % name,
            os.path.isfile(os.path.join(ROOT, "platform-tools", name)))

    # i18n：中英一起改，i18n.py 与 rust/assets 一致
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import i18n  # noqa: E402
    parity = i18n.check_parity()
    chk("i18n check_parity 四项全空",
        all(not v for v in parity.values()), repr(parity))
    zh_hint = i18n.UI_ZH.get("usb_tether_hint_auto", "")
    en_hint = i18n.UI_EN.get("usb_tether_hint_auto", "")
    chk("中文提示写明已 root 自动开", "root" in zh_hint and "自动" in zh_hint, zh_hint)
    chk("英文提示写明 rooted auto", "Rooted" in en_hint and "automatically" in en_hint, en_hint)
    for name, want in (("ui_zh.json", zh_hint), ("ui_en.json", en_hint)):
        d = json.load(open(os.path.join(RUST, "assets", name), encoding="utf-8"))
        chk("rust/assets/%s 提示同步" % name, d.get("usb_tether_hint_auto") == want)

    # ---------- 运行闸门：假 adb + 假 ping 真跑 exe --tether-once ----------
    tmp = tempfile.mkdtemp(prefix="r016-gate-")
    try:
        open(os.path.join(tmp, "fake_adb.py"), "w", encoding="utf-8").write(FAKE_ADB_PY)
        open(os.path.join(tmp, "fake_ping.py"), "w", encoding="utf-8").write(FAKE_PING_PY)
        write_cmd(os.path.join(tmp, "adb.cmd"),
                  '@echo off\r\n"%s" "%%~dp0fake_adb.py" %%*' % PYTHON)
        write_cmd(os.path.join(tmp, "ping.cmd"),
                  '@echo off\r\n"%s" "%%~dp0fake_ping.py" %%*' % PYTHON)
        adb_cmd = os.path.join(tmp, "adb.cmd")
        ping_cmd = os.path.join(tmp, "ping.cmd")
        apps = os.path.join(tmp, "apps.json")

        def reset(mode, devices="List of devices attached\nGATESER001\tdevice\n",
                  root="", rndis="", wlan="    inet 192.168.1.1/24 scope global wlan0\n",
                  ping_ok=True):
            for n in ("adb_calls.log", "shell_cmds.log", "ping_calls.log", "ping_ok.flag"):
                p = os.path.join(tmp, n)
                if os.path.exists(p):
                    os.remove(p)
            if ping_ok:
                open(os.path.join(tmp, "ping_ok.flag"), "w").write("1")
            open(os.path.join(tmp, "devices.txt"), "w", encoding="utf-8").write(devices)
            open(os.path.join(tmp, "root.txt"), "w", encoding="utf-8").write(root)
            open(os.path.join(tmp, "rndis.txt"), "w", encoding="utf-8").write(rndis)
            open(os.path.join(tmp, "wlan.txt"), "w", encoding="utf-8").write(wlan)
            cfg = {"token": "gate-r016-token"}
            if mode is not None:
                cfg["usb_tether"] = mode
            open(apps, "w", encoding="utf-8").write(json.dumps(cfg))

        def run(adb=adb_cmd):
            env = dict(os.environ)
            env["AGENTDASH_RUST_ADB"] = adb
            env["AGENTDASH_RUST_PING"] = ping_cmd
            env["AGENTDASH_RUST_CONFIG_PATH"] = apps
            env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
            env["AGENTDASH_RUST_TRAY"] = "off"
            env.pop("ANDROID_ADB_SERVER_PORT", None)
            r = subprocess.run([EXE, "--tether-once"], cwd=tmp, env=env,
                               capture_output=True, timeout=25)
            return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")

        def read_log(name):
            p = os.path.join(tmp, name)
            if not os.path.isfile(p):
                return ""
            return open(p, encoding="utf-8").read()

        # 1. rooted + auto → 跳过 WiFi 探测直接开
        reset("auto", root="/system/bin/su\n", ping_ok=True)
        rc, out = run()
        chk("rooted+auto → enable reason=rooted",
            rc == 0 and "decision=enable reason=rooted mode=auto rooted=true serial=GATESER001" in out,
            out.strip()[:160])
        cmds = read_log("shell_cmds.log")
        chk("rooted+auto 下发 setFunctions rndis", "svc usb setFunctions rndis" in cmds)
        chk("rooted+auto 探测过 root（which su）", "which su" in cmds)
        chk("rooted+auto 不探 wlan0、不 ping", "wlan0" not in cmds and read_log("ping_calls.log") == "")
        chk("adb 调用带 ANDROID_ADB_SERVER_PORT=15037",
            "port=15037" in read_log("adb_calls.log"))
        chk("adb shell 指定物理机序列号", "-s GATESER001 shell" in read_log("adb_calls.log"))

        # 2. 未 root + auto + WiFi 通 → 跳过
        reset("auto", root="", ping_ok=True)
        rc, out = run()
        cmds = read_log("shell_cmds.log")
        chk("未 root+auto+WiFi 通 → skip wifi_ok",
            "decision=skip reason=wifi_ok mode=auto rooted=false" in out, out.strip()[:160])
        chk("未 root+auto+WiFi 通 不下发 setFunctions", "setFunctions" not in cmds)
        chk("未 root+auto+WiFi 通 探过 wlan0 并 ping 192.168.1.1",
            "wlan0" in cmds and "192.168.1.1" in read_log("ping_calls.log"))

        # 3. 未 root + auto + WiFi 不通 → 兜底开
        reset("auto", root="", ping_ok=False)
        rc, out = run()
        chk("未 root+auto+WiFi 不通 → enable wifi_down",
            "decision=enable reason=wifi_down mode=auto rooted=false" in out, out.strip()[:160])
        chk("未 root+auto+WiFi 不通 下发 setFunctions",
            "svc usb setFunctions rndis" in read_log("shell_cmds.log"))

        # 4. 未 root + auto + wlan0 无 IP → 兜底开（不 ping）
        reset("auto", root="", wlan="", ping_ok=True)
        rc, out = run()
        chk("未 root+auto+wlan0 无 IP → enable wifi_down",
            "decision=enable reason=wifi_down" in out, out.strip()[:160])
        chk("wlan0 无 IP 时未 ping", read_log("ping_calls.log") == "")

        # 5. always → 不查 root 不探 WiFi 直接开
        reset("always", root="", ping_ok=True)
        rc, out = run()
        cmds = read_log("shell_cmds.log")
        chk("always → enable reason=always",
            "decision=enable reason=always mode=always rooted=-" in out, out.strip()[:160])
        chk("always 不查 root、不探 wlan0", "which su" not in cmds and "wlan0" not in cmds)
        chk("always 下发 setFunctions", "svc usb setFunctions rndis" in cmds)

        # 6. never → 完全不动 adb
        reset("never", root="/system/bin/su\n")
        rc, out = run()
        chk("never → skip reason=never",
            "decision=skip reason=never mode=never" in out, out.strip()[:160])
        chk("never 不调用 adb", read_log("adb_calls.log") == "")

        # 7. rooted 但 rndis0 已有 IP → 已开，不重复下发
        reset("auto", root="/system/bin/su\n", rndis="    inet 192.168.1.1/24 scope global rndis0\n")
        rc, out = run()
        cmds = read_log("shell_cmds.log")
        chk("rndis0 已有 inet → skip already_on",
            "decision=skip reason=already_on" in out, out.strip()[:160])
        chk("already_on 不下发 setFunctions、不查 root",
            "setFunctions" not in cmds and "which su" not in cmds)

        # 8. adb 离线 → 看 Windows RNDIS 决定 skip 原因，不下发
        reset("auto", devices="List of devices attached\n")
        rc, out = run()
        chk("adb 离线 → skip adb_offline_* 且不下发",
            ("reason=adb_offline_rndis_up" in out or "reason=adb_offline_no_rndis" in out)
            and "setFunctions" not in read_log("shell_cmds.log"), out.strip()[:160])

        # 9. 坏值回落 auto
        reset("weird", root="/system/bin/su\n")
        rc, out = run()
        chk("坏值回落 auto（rooted 仍开）",
            "decision=enable reason=rooted mode=auto" in out, out.strip()[:160])

        # 10. 缺 usb_tether 键回落 auto
        reset(None, root="/system/bin/su\n")
        rc, out = run()
        chk("缺 usb_tether 键回落 auto", "decision=enable reason=rooted mode=auto" in out, out.strip()[:160])

        # 11. 没有 adb → skip no_adb
        reset("auto")
        rc, out = run(adb=os.path.join(tmp, "no_such_adb.exe"))
        chk("显式 adb 不存在 → skip no_adb（不回落真机）",
            "decision=skip reason=no_adb" in out, out.strip()[:160])

        # 12. 两台物理机 → 不瞎猜，skip no_device
        reset("auto", devices="List of devices attached\nAAA111\tdevice\nBBB222\tdevice\n")
        rc, out = run()
        chk("多台物理机 → skip no_device 且不下发",
            "decision=skip reason=no_device" in out and "setFunctions" not in read_log("shell_cmds.log"),
            out.strip()[:160])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---------- 隐私扫描 ----------
    scan_files = [
        tether_rs,
        os.path.join(RUST, "src", "main.rs"),
        os.path.join(RUST, "src", "watchdog.rs"),
        os.path.join(RUST, "src", "netinfo.rs"),
        os.path.join(RUST, "tools", "package_rust.py"),
        os.path.join(ROOT, "dashboard", "i18n.py"),
        os.path.join(RUST, "assets", "ui_zh.json"),
        os.path.join(RUST, "assets", "ui_en.json"),
        os.path.join(RUST, "VERSION"),
        os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"),
        os.path.join(RUST, "BENCHMARK.md"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run(
        [PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-300:] + scan.stderr[-200:])
    summary()


if __name__ == "__main__":
    main()
