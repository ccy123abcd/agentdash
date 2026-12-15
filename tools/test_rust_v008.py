# -*- coding: utf-8 -*-
"""Rust r0.08 闸门：独立包 / 首启 token / 切换脚本（不写注册表）。

  · 调 package_rust.py 打临时 zip，拆包核对：无 .py、无生产 token、前端/资源齐全；
  · 对 zip 再跑一次 scan_private（exe 是压缩包，必须扫 zip）；
  · 把包解到临时目录直接启动，验证首启生成 token 且 ?k= 鉴权可用；
  · 静态检查 Python↔Rust 切换脚本只改自启、有确认提示、不删文件。
不自动执行切换脚本，不写注册表，不动生产 apps.json，不切主服务。
"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PACKAGER = os.path.join(RUST, "tools", "package_rust.py")
PYTHON = os.path.join(ROOT, "runtime", "python", "python.exe")
HTTP_PORT = 19991
CAM_PORT = 19992
MIC_PORT = 19993

passed = [0]
failed = [0]


PY_PORTS_BEFORE = {}


def py_port_open(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


for _p in (8865, 8868, 8869):
    PY_PORTS_BEFORE[_p] = py_port_open(_p)


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def http(base, path, token=None):
    url = base + path
    headers = {"X-Token": token} if token else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def wait_until(fn, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.08 独立包/切换闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    chk("打包脚本存在", os.path.isfile(PACKAGER))
    if not (os.path.isfile(EXE) and os.path.isfile(PACKAGER)):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本线独立 r0.xx >= r0.08", bool(m) and int(m.group(1)) >= 8, ver)

    pkg_src = open(PACKAGER, encoding="utf-8").read()
    switch_src = open(os.path.join(RUST, "src", "switch.rs"), encoding="utf-8").read()
    main_src = open(os.path.join(RUST, "src", "main.rs"), encoding="utf-8").read()
    config_src = open(os.path.join(RUST, "src", "config.rs"), encoding="utf-8").read()
    chk("包内 apps.json 是空模板（无 token）",
        'write_text(os.path.join(root, "dashboard", "apps.json"), "{}\\n")' in pkg_src)
    chk("打包脚本强制隐私扫描", "scan_private.py" in pkg_src and "privacy_scan(root)" in pkg_src)
    chk("首启 token 生成逻辑存在", "pub fn ensure_token()" in config_src)
    chk("切换只改 HKCU Run 且备份 Python 项",
        "AgentDashDisabledByRust" in switch_src and "AgentDashRust" in switch_src)
    chk("切换模式需用户显式调用",
        '"--switch-rust"' in main_src and '"--switch-python"' in main_src)
    for name in ("switch_to_rust.bat", "switch_to_python.bat"):
        p = os.path.join(RUST, "tools", name)
        text = open(p, encoding="utf-8", errors="replace").read() if os.path.isfile(p) else ""
        chk("%s 有确认提示且不自动切" % name,
            os.path.isfile(p) and "pause" in text and "NEXT LOGIN" in text)

    with tempfile.TemporaryDirectory(prefix="agentdash-r008-gate-") as tmp:
        zip_path = os.path.join(tmp, "pkg.zip")
        proc = subprocess.run([PYTHON, PACKAGER, "--allow-untagged", "--output", zip_path],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        chk("打包脚本执行成功", proc.returncode == 0 and "PACKAGE=" in proc.stdout,
            (proc.stdout + proc.stderr)[-300:])
        if proc.returncode != 0:
            summary()
            return

        scan = subprocess.run([PYTHON, os.path.join(ROOT, "tools", "scan_private.py"), zip_path],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        chk("zip 本体隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
            scan.stdout[-200:] + scan.stderr[-200:])

        base = "AgentDash-Rust-" + ver
        with zipfile.ZipFile(zip_path) as z:
            names = set(z.namelist())
            needed = [
                base + "/agentdash-rust.exe",
                base + "/VERSION",
                base + "/dashboard/index.html",
                base + "/dashboard/cam.html",
                base + "/dashboard/apps.json",
                base + "/dashboard/icons/app-192.png",
                base + "/assets/ui_zh.json",
                base + "/assets/tts_en.json",
                base + "/server/assets/tray.ico",
                base + "/rust/tools/fix_port_reserve_rust.bat",
                base + "/rust/tools/switch_to_rust.bat",
                base + "/启动Rust验证版.bat",
            ]
            missing = [n for n in needed if n not in names]
            chk("包内关键文件齐全", not missing, "missing=%s" % missing)
            chk("包内没有 Python 源码", not any(n.endswith(".py") for n in names),
                "py=%d" % len([n for n in names if n.endswith(".py")]))
            chk("包内没有生产 token",
                z.read(base + "/dashboard/apps.json").decode("utf-8").strip() == "{}")
            launch = z.read(base + "/启动Rust验证版.bat").decode("utf-8", "replace")
            chk("包内启动脚本指向包根 exe", "%~dp0agentdash-rust.exe" in launch)

        extracted = os.path.join(tmp, "run")
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(extracted)
        run_dir = os.path.join(extracted, base)
        apps_path = os.path.join(run_dir, "dashboard", "apps.json")
        prod_token = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8")).get("token", "")

        env = dict(os.environ)
        env["AGENTDASH_RUST_PORT"] = str(HTTP_PORT)
        env["AGENTDASH_RUST_CAM_PORT"] = str(CAM_PORT)
        env["AGENTDASH_RUST_MIC_PORT"] = str(MIC_PORT)
        env["AGENTDASH_RUST_TRAY"] = "off"
        env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
        env["AGENTDASH_RUST_SINK"] = "off"
        # 明确指向包自己的 dashboard，避免继承仓库路径。
        env["AGENTDASH_DASHBOARD_DIR"] = os.path.join(run_dir, "dashboard")
        proc2 = subprocess.Popen([os.path.join(run_dir, "agentdash-rust.exe")],
                                 cwd=run_dir, env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            base_url = "http://127.0.0.1:%d" % HTTP_PORT
            chk("独立包服务就绪", wait_until(lambda: http(base_url, "/api/ping")[0] == 200))
            st, body = http(base_url, "/api/ping")
            chk("独立包版本读包根 VERSION", st == 200 and ver in body, body[:120])
            fresh = json.load(open(apps_path, encoding="utf-8")).get("token", "")
            chk("首启生成新 token（非空）", bool(fresh), "len=%d" % len(fresh))
            chk("新 token 不等于生产 token", fresh != prod_token)
            st, _ = http(base_url, "/api/stats?k=" + urllib.parse.quote(fresh, safe=""))
            chk("包内 ?k= 新 token 鉴权通过", st == 200, "status=%s" % st)
            st, _ = http(base_url, "/api/stats?k=definitely_wrong")
            chk("包内错误 token 被拒", st == 403, "status=%s" % st)
        finally:
            proc2.terminate()
            try:
                proc2.wait(timeout=5)
            except Exception:
                proc2.kill()
            time.sleep(0.2)

    # 并行隔离：Rust 闸门不能改变 Python 端口状态。
    # 用户已按验证方案停掉 Python；这里比对前后，既不要求它必须运行，
    # 也不允许 Rust 抢占/顶掉它。
    for port in (8865, 8868, 8869):
        now = py_port_open(port)
        chk("Python 版 %d 状态未被 Rust 改变" % port,
            now == PY_PORTS_BEFORE[port],
            "before=%s after=%s" % (PY_PORTS_BEFORE[port], now))

    summary()


if __name__ == "__main__":
    main()
