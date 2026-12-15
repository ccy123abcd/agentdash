# -*- coding: utf-8 -*-
"""Rust r0.02 闸门：真实数据采集对齐 stats 口径。

验证 /api/stats 返回真实数字（非 0 占位）、结构对齐、系统信息正确、
进程列表有内容。临时启动 Rust 服务在独立端口，结束即关。
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PORT = 19966
BASE = "http://127.0.0.1:%d" % PORT

passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def get(path, token):
    req = urllib.request.Request(BASE + path, headers={"X-Token": token})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def main():
    print("=== Rust r0.02 数据采集闸门 ===\n")
    if not os.path.isfile(EXE):
        chk("可执行文件存在", False, "先 cargo build --release")
        summary(); return
    chk("可执行文件存在", True)

    # 静态检查：确认真实采集已接入（占位已替换）
    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    hw = open(os.path.join(RUST, "src", "hardware.rs"), encoding="utf-8").read()
    sys_mod = open(os.path.join(RUST, "src", "sysinfo.rs"), encoding="utf-8").read()
    chk("stats 接入 cpu_snapshot", "cpu_snapshot()" in api)
    chk("stats 接入 memory", "sysinfo::memory()" in api)
    chk("stats 接入 sysinfo/procs", "hardware::sysinfo_json()" in api and "hardware::procs_json(" in api)
    chk("系统信息走注册表", "RegOpenKeyExW" in hw and "ProcessorNameString" in hw)
    chk("进程 RSS 走 GetProcessMemoryInfo", "GetProcessMemoryInfo" in hw)
    chk("CPU 走 GetSystemTimes", "GetSystemTimes" in sys_mod)

    cfg = json.load(open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8"))
    token = cfg.get("token", "")
    env = dict(os.environ); env["AGENTDASH_RUST_PORT"] = str(PORT)
    env["AGENTDASH_RUST_TRAY"] = "off"
    env["AGENTDASH_RUST_NO_WATCHDOG"] = "1"
    proc = subprocess.Popen([EXE], cwd=RUST, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            try:
                urllib.request.urlopen(BASE + "/api/ping", timeout=2).read()
                break
            except Exception:
                time.sleep(0.1)

        # 采样两次（CPU 首次建基线）
        get("/api/stats", token)
        time.sleep(1.5)
        d = get("/api/stats", token)

        mem = d.get("mem", {})
        chk("内存总量真实（>1GB）", mem.get("total", 0) > 1, "total=%s GB" % mem.get("total"))
        chk("内存已用真实（>0）", 0 < mem.get("used", 0) <= mem.get("total", 0),
            "used=%s" % mem.get("used"))
        chk("内存百分比合理", 0 <= mem.get("pct", -1) <= 100, "pct=%s" % mem.get("pct"))

        cpu = d.get("cpu", {})
        chk("CPU src=rust（非占位）", cpu.get("src") == "rust", "src=%s" % cpu.get("src"))
        chk("CPU 有每核数据", len(cpu.get("cores", [])) >= 2, "cores=%d" % len(cpu.get("cores", [])))

        si = d.get("sys", {})
        chk("CPU 型号真实", len(si.get("cpu", "")) > 5, "cpu=%s" % si.get("cpu", "")[:35])
        chk("核心/线程数真实", si.get("threads", 0) >= 2, "threads=%s" % si.get("threads"))
        chk("主板信息真实", len(si.get("board", "")) > 2, "board=%s" % si.get("board", ""))
        chk("系统内存总量对齐", si.get("mem_total", 0) > 1, "mem_total=%s" % si.get("mem_total"))

        procs = d.get("procs", [])
        chk("进程列表非空", len(procs) >= 3, "count=%d" % len(procs))
        chk("进程有 CPU 或内存数据",
            any(p.get("cpu", 0) > 0 or p.get("mem", 0) > 0 for p in procs),
            "sample=%s" % (procs[0] if procs else None))
        chk("进程 CPU 已排序（降序）",
            all(procs[i].get("cpu", 0) >= procs[i+1].get("cpu", 0) for i in range(len(procs)-1)),
            "top=%s" % [p.get("cpu") for p in procs[:4]])

        # 诚实标注：未搬的字段仍在
        chk("GPU 温度诚实标注未搬", d.get("gpu", {}).get("temp") is None)
        chk("hw notes 标注待搬", any("待搬" in n for n in d.get("hw", {}).get("notes", [])))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    summary()


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


if __name__ == "__main__":
    main()
