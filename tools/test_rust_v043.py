#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.43 闸门：内存清理工具（安全子集 + 三语菜单 + 设置页 + 真实前后数值）。

验证：
  1) rust/VERSION >= r0.43 / CHANGELOG / SPEC 已记；
  2) memory.rs 只用 EmptyWorkingSet 修剪后台工作集；跳过前台/系统进程；
     自动清理默认关；深度清理走一次性 runas 子进程，不常驻管理员；
     无 TerminateProcess / 压缩内存 / 玄学加速文案；
  3) main.rs 接入 CLI 与后台线程；api.rs 三个接口；config_store 五个键带 clamp；
     tray.rs 二级 + 三级菜单；i18n.py 与 rust/assets/ui_*.json 双语齐；
  4) 隐私零命中；
  5) 隔离实例回读 /api/memory/status、POST /api/memory/free 的真实前后数值，
     以及 /api/config 对内存字段的 clamp。
说明：cargo test 已在收尾单独串行跑过；本闸门默认不再重复跑，避免重复长命令。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
MEM = os.path.join(RUST, "src", "memory.rs")
MAIN = os.path.join(RUST, "src", "main.rs")
API = os.path.join(RUST, "src", "api.rs")
CFG = os.path.join(RUST, "src", "config_store.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
I18N = os.path.join(DASH, "i18n.py")
INDEX = os.path.join(DASH, "index.html")
UI_ZH = os.path.join(RUST, "assets", "ui_zh.json")
UI_EN = os.path.join(RUST, "assets", "ui_en.json")
OK = FAIL = 0


def check(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS", name)
    else:
        FAIL += 1
        print("FAIL", name, detail)


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def live_smoke():
    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
        return
    td = tempfile.mkdtemp(prefix="agentdash-v043-")
    apps = os.path.join(td, "apps.json")
    token = "v043" + "x" * 28
    with open(apps, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh"}, f)
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_CONFIG_PATH": apps,
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_DASHBOARD_DIR": DASH,
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM"):
        env.pop(k, None)
    out = open(os.path.join(td, "out.log"), "wb")
    err = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=out, stderr=err)
    base = "http://127.0.0.1:%d" % port

    def call(path, method="GET", body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base + path, method=method, data=data,
                                     headers={"X-Token": token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    try:
        up = False
        for _ in range(100):
            try:
                if call("/api/ping")[0] == 200:
                    up = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离服务启动", up)
        if not up:
            return
        code, raw = call("/api/memory/status")
        st = json.loads(raw) if code == 200 else {}
        check("GET /api/memory/status 返回真实快照",
              code == 200 and st.get("ok") is True
              and st.get("memory", {}).get("total_gb", 0) > 0
              and 0 <= st.get("memory", {}).get("avail_pct", 101) <= 100, raw[:200])
        cfg = st.get("config", {})
        check("自动清理默认关 / 阈值默认 20% / 最小释放 100MB",
              cfg.get("mem_auto") is False and cfg.get("mem_threshold") == 20
              and cfg.get("mem_min_release_mb") == 100
              and cfg.get("mem_cpu_idle") is True
              and cfg.get("mem_clear_clipboard") is False, str(cfg))
        code, raw = call("/api/memory/free", "POST", {})
        fr = json.loads(raw) if code == 200 else {}
        before = fr.get("before", {}).get("avail_gb")
        after = fr.get("after", {}).get("avail_gb")
        check("POST /api/memory/free 返回前后真实可用内存",
              code == 200 and fr.get("ok") is True
              and isinstance(before, (int, float)) and isinstance(after, (int, float))
              and isinstance(fr.get("released_mb"), (int, float))
              and isinstance(fr.get("skipped"), int) and isinstance(fr.get("processed"), int),
              raw[:240])
        print("INFO memory before=%s GB (%s%%) after=%s GB (%s%%) released=%s MB trimmed=%s MB skipped=%s processed=%s" %
              (before, fr.get("before", {}).get("avail_pct"), after,
               fr.get("after", {}).get("avail_pct"), fr.get("released_mb"),
               fr.get("trimmed_mb"), fr.get("skipped"), fr.get("processed")))
        code, raw = call("/api/config", "POST", {
            "mem_auto": True, "mem_threshold": 999, "mem_min_release_mb": 9999,
            "mem_cpu_idle": False, "mem_clear_clipboard": True})
        sc = json.loads(raw) if code == 200 else {}
        check("配置字段写盘并 clamp 到 80% / 4096MB",
              code == 200 and sc.get("mem_auto") is True
              and sc.get("mem_threshold") == 80 and sc.get("mem_min_release_mb") == 4096
              and sc.get("mem_cpu_idle") is False
              and sc.get("mem_clear_clipboard") is True, raw[:240])
        saved = json.load(open(apps, encoding="utf-8"))
        check("真实落盘 apps.json 含内存字段",
              saved.get("mem_auto") is True and saved.get("mem_threshold") == 80
              and saved.get("mem_min_release_mb") == 4096, str(saved)[:200])
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        out.close()
        err.close()


def main():
    print("== r0.43 rust memory tool ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.43", digits.isdigit() and int(digits) >= 43, rv)
    check("CHANGELOG 已记 r0.43", "## r0.43" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.43", "### r0.43" in text(os.path.join(RUST, "SPEC.md")))

    m = text(MEM)
    check("memory.rs 存在真实快照与安全修剪",
          all(k in m for k in ("GlobalMemoryStatusEx", "GetPerformanceInfo",
                               "EmptyWorkingSet", "GetProcessMemoryInfo",
                               "pub fn snapshot", "pub fn free_up_safe")))
    check("跳过前台/系统/自身进程且小工作集不动",
          all(k in m for k in ("pub fn is_protected", "fg_pid", "self_pid", "MIN_WS",
                               "svchost.exe", "agentdash-rust.exe")))
    check("EmptyWorkingSet 句柄权限含 PROCESS_SET_QUOTA（0x0100）",
          "OpenProcess(0x1000 | 0x0100, 0, pid)" in m and "0x0008" not in m)
    check("自动清理默认关 + 每 5 分钟 + 阈值/最小释放/CPU 空闲",
          all(k in m for k in ('config_bool("mem_auto", false)', "Duration::from_secs(300)",
                               'config_num("mem_threshold", 20, 5, 80)',
                               'config_num("mem_min_release_mb", 100, 0, 4096)',
                               "cpu_idle_enabled()")))
    check("深度清理仅 opt-in 一次性提权子进程",
          all(k in m for k in ("--memory-deep-free", '"runas"', "IsUserAnAdmin",
                               "NtSetSystemInformation", "MemoryPurgeStandbyList")))
    check("不杀进程 / 不写玄学加速文案",
          "TerminateProcess" not in m and "加速" not in m and "碎片整理" not in m)

    mn = text(MAIN)
    check("main.rs 接入 CLI 与后台线程",
          "mod memory;" in mn and "memory::cli_deep_free(&args)" in mn and "memory::start();" in mn)
    a = text(API)
    check("api.rs 三个内存接口",
          all(k in a for k in ('"/api/memory/status"', '"/api/memory/free"', '"/api/memory/deep"')))
    cs = text(CFG)
    check("config_store 五个内存键且后端 clamp",
          all(k in cs for k in ('"mem_auto"', '"mem_threshold"', '"mem_min_release_mb"',
                                '"mem_cpu_idle"', '"mem_clear_clipboard"',
                                "num_field(&body, \"mem_threshold\", &mut cfg, 5, 80)",
                                "num_field(&body, \"mem_min_release_mb\", &mut cfg, 0, 4096)")))
    tr = text(TRAY)
    check("托盘二级 + 三级菜单",
          all(k in tr for k in ('"tray_memory"', 'ID_MEM_FREE', 'ID_MEM_DEEP', 'ID_MEM_AUTO',
                                '"mem_settings"', 'ID_MEM_THRESHOLD_UP', 'ID_MEM_MIN_UP',
                                'ID_MEM_CPU_IDLE', 'ID_MEM_CLIPBOARD')))
    check("托盘刷新只实时读取，不缓存假数值", "pub fn refresh_memory_tip() {}" in tr)

    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))
    keys = ["tray_memory", "mem_status", "mem_free", "mem_deep", "mem_auto_on", "mem_auto_off",
            "mem_settings", "mem_threshold", "mem_min_release", "mem_cpu_idle", "mem_clipboard",
            "mem_threshold_up", "mem_threshold_down", "mem_min_up", "mem_min_down",
            "mem_tip_free", "mem_tip_deep", "mem_tip_deep_fail", "mem_tip_saved",
            "mem_section_title", "mem_section_sub"]
    zh = json.load(open(UI_ZH, encoding="utf-8"))
    en = json.load(open(UI_EN, encoding="utf-8"))
    check("ui_zh/ui_en 同步 21 个 key",
          all(k in zh and k in en and i18n.UI_ZH[k] == zh[k] and i18n.UI_EN[k] == en[k] for k in keys))
    html = text(INDEX)
    check("设置页接线到 saveCfg 与三个接口",
          all(k in html for k in ('id="memFreeBtn"', 'id="memDeepBtn"', 'id="memAutoGrid"',
                                  'renderMemory()', 'saveCfg({mem_auto', '/api/memory/free',
                                  '/api/memory/deep', '/api/memory/status')))

    priv = re.compile(r'((?i:sk-[A-Za-z0-9]{16,})|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for path in (MEM, MAIN, API, CFG, TRAY, I18N, INDEX, UI_ZH, UI_EN):
        check("敏感零命中: " + os.path.basename(path), not priv.search(text(path)))

    if "--skip-cargo-tests" in sys.argv:
        print("SKIP cargo test（本轮已在收尾单独串行跑过）")
    else:
        p = subprocess.run(
            ["cargo", "test", "--manifest-path", os.path.join(RUST, "Cargo.toml"),
             "--", "--test-threads=1"],
            cwd=RUST, capture_output=True, text=True, timeout=400)
        tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-6:])
        check("cargo test 串行全过", p.returncode == 0 and "test result: ok" in p.stdout, tail)
        mtest = re.search(r"(\d+) passed; 0 failed; (\d+) ignored", p.stdout)
        check("单测数 >= 140", bool(mtest) and int(mtest.group(1)) >= 140, tail)

    live_smoke()
    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
