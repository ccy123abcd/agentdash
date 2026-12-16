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

        # r0.17：d.procs 对齐 Python collect_procs（白名单 exe 运行状态），
        # 进程 CPU/内存榜看 d.proc_top5 / d.top。
        procs = d.get("procs", [])
        chk("应用运行状态列表非空", len(procs) >= 1, "count=%d" % len(procs))
        ptop = d.get("proc_top5", [])
        chk("进程 CPU 榜非空且有字段",
            len(ptop) >= 1 and all("cpu" in p and "mem" in p and "disk_r" in p for p in ptop),
            "count=%d" % len(ptop))
        chk("进程 CPU 已排序（降序）",
            all(ptop[i].get("cpu", 0) >= ptop[i+1].get("cpu", 0) for i in range(len(ptop)-1)),
            "top=%s" % [p.get("cpu") for p in ptop[:4]])

        # r0.17：GPU / hw 已搬真采集（读不到如实为 null + notes 原因对象）
        g = d.get("gpu")
        chk("GPU 字段对齐 Python（null 或含 temp/util/mem 的对象）",
            g is None or (isinstance(g, dict) and all(k in g for k in ("temp", "util", "mem_used", "mem_total"))),
            repr(g))
        hw = d.get("hw", {})
        chk("hw 是真快照且 notes 为对象", isinstance(hw, dict) and isinstance(hw.get("notes"), dict),
            type(hw.get("notes")).__name__)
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
