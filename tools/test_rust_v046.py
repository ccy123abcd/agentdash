#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.46 闸门：内存释放提示显示口径修复（不改释放算法）。

验证：
  1) rust/VERSION >= r0.46 / CHANGELOG / SPEC 已记；
  2) memory.rs 结果 JSON 带带符号 delta_mb，不再 saturating 掉回落；
  3) tray.rs 托盘状态/通知补可用与已用，前端 memResultTip 显示带符号差值；
     一键/深度释放后立刻 tick() 刷新顶部卡片；
  4) i18n.py 与 rust/assets/ui_*.json 中英同步，check_parity() 四项空；
  5) 隐私零命中；
  6) 隔离实例回读 /api/memory/free 的 delta_mb 与前后可用/已用数值自洽。
说明：cargo test 已在收尾单独串行跑过；本闸门默认不再重复跑，避免重复长命令。
"""
import hashlib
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
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.46.zip")
MEM = os.path.join(RUST, "src", "memory.rs")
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
    td = tempfile.mkdtemp(prefix="agentdash-v046-")
    apps = os.path.join(td, "apps.json")
    token = "v046" + "x" * 28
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
        mem = st.get("memory", {})
        check("GET /api/memory/status 含可用与已用",
              code == 200 and st.get("ok") is True
              and isinstance(mem.get("avail_gb"), (int, float))
              and isinstance(mem.get("in_use_gb"), (int, float)), raw[:220])

        code, raw = call("/api/memory/free", "POST", {})
        fr = json.loads(raw) if code == 200 else {}
        before, after = fr.get("before", {}), fr.get("after", {})
        delta = fr.get("delta_mb")
        check("POST /api/memory/free 返回 delta_mb 带符号字段",
              code == 200 and fr.get("ok") is True
              and isinstance(delta, int) and not isinstance(delta, bool),
              raw[:240])
        check("结果含前后可用/已用真实数值",
              all(isinstance(x.get(k), (int, float))
                  for x in (before, after) for k in ("avail_gb", "in_use_gb")),
              raw[:240])
        check("released_mb 仍为非负口径（兼容旧调用方）",
              isinstance(fr.get("released_mb"), (int, float)) and fr["released_mb"] >= 0,
              str(fr.get("released_mb")))
        if isinstance(delta, int):
            approx = (after.get("avail_gb", 0) - before.get("avail_gb", 0)) * 1024.0
            # 快照 avail_gb 按 0.1 GB 四舍五入，两端合计最多 ±102.4 MB；再留 8MB 抖动。
            tol = 110.0
            check("delta_mb 与 avl 前后差值同号且量级一致",
                  abs(delta - approx) <= tol and (delta == 0 or (delta > 0) == (approx > 0)),
                  "delta=%s approx=%s" % (delta, approx))
        print("INFO before avail=%s in_use=%s after avail=%s in_use=%s delta=%s MB released=%s MB" %
              (before.get("avail_gb"), before.get("in_use_gb"),
               after.get("avail_gb"), after.get("in_use_gb"),
               delta, fr.get("released_mb")))
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        out.close()
        err.close()


def zip_checks():
    import zipfile
    if not os.path.isfile(ZIP):
        print("INFO r0.46 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        names = set(z.namelist())
        prefix = "AgentDash-Rust-r0.46/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.46", ver == "r0.46", ver)
        html = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 内前端含 delta_mb 与立即刷新",
              "j.delta_mb" in html and "tick();  // r0.46" in html)
        i18n_raw = z.read(prefix + "dashboard/i18n.py").decode("utf-8", "replace")
        check("zip 内 i18n 含可用/已用文案", "可用内存" in i18n_raw and "已用内存" in i18n_raw)
        zh_raw = z.read(prefix + "assets/ui_zh.json").decode("utf-8", "replace")
        check("zip 内托盘中文含已用", "已用 {used} GB" in zh_raw)
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())


def main():
    print("== r0.46 rust memory display fix ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.46", digits.isdigit() and int(digits) >= 46, rv)
    check("CHANGELOG 已记 r0.46", "## r0.46" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.46", "### r0.46" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.46 红线", "delta_mb" in text(os.path.join(ROOT, "RELEASE.md")))

    m = text(MEM)
    check("memory.rs 加带符号 delta 且不再截断负值",
          all(k in m for k in ("fn avail_delta_mb", "delta_mb", "after as i64 - before as i64",
                               "avail_delta_keeps_negative_when_apps_reclaim_memory"))
          and "saturating_sub" not in m)
    check("释放算法未改（仍只 EmptyWorkingSet + 权限组合）",
          all(k in m for k in ("EmptyWorkingSet", "OpenProcess(0x1000 | 0x0100, 0, pid)",
                               "pub fn is_protected", "MIN_WS"))
          and "TerminateProcess" not in m)

    tr = text(TRAY)
    check("托盘状态与通知补已用/带符号差值",
          all(k in tr for k in ("fn mem_result_delta", '"delta_mb"',
                                '"in_use_gb"', '"{used}"', '"{used2}"',
                                '.replace("{used}"', '.replace("{used2}"')))

    html = text(INDEX)
    check("前端 memResultTip 用 delta_mb 且显示可用/已用",
          all(k in html for k in ("j.delta_mb", "in_use_gb", "used: b.in_use_gb",
                                  "used2: a.in_use_gb", "mb: ds")))
    check("一键/深度释放后立即刷新顶部卡片",
          html.count("tick();  // r0.46") == 2)

    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))
    for k, needle in (
        ("mem_tip_free", "可用内存"),
        ("mem_tip_free", "已用内存"),
        ("mem_status", "已用"),
        ("mem_section_sub", "数字回升"),
    ):
        check("UI_ZH %s 含「%s」" % (k, needle), needle in i18n.UI_ZH[k], i18n.UI_ZH[k])
    for k, needle in (
        ("mem_tip_free", "Available RAM"),
        ("mem_tip_free", "In use"),
        ("mem_status", "in use"),
        ("mem_section_sub", "later rise"),
    ):
        check("UI_EN %s 含「%s」" % (k, needle), needle in i18n.UI_EN[k], i18n.UI_EN[k])
    check("提示文案不再写死 + 号",
          "+{mb}" not in i18n.UI_ZH["mem_tip_free"] and "+{mb}" not in i18n.UI_EN["mem_tip_free"])

    zh = json.load(open(UI_ZH, encoding="utf-8"))
    en = json.load(open(UI_EN, encoding="utf-8"))
    keys = ["tray_memory", "mem_status", "mem_free", "mem_deep", "mem_auto_on", "mem_auto_off",
            "mem_settings", "mem_threshold", "mem_min_release", "mem_cpu_idle", "mem_clipboard",
            "mem_threshold_up", "mem_threshold_down", "mem_min_up", "mem_min_down",
            "mem_tip_free", "mem_tip_deep", "mem_tip_deep_fail", "mem_tip_saved",
            "mem_section_title", "mem_section_sub"]
    check("ui_zh/ui_en 与 i18n.py 21 个 key 逐字一致",
          all(k in zh and k in en and i18n.UI_ZH[k] == zh[k] and i18n.UI_EN[k] == en[k]
              for k in keys))

    priv = re.compile(r'((?i:sk-[A-Za-z0-9]{16,})|AGENTDASH-[A-Z0-9]{4}-|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+)')
    for path in (MEM, TRAY, I18N, INDEX, UI_ZH, UI_EN):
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
        check("单测数 >= 142", bool(mtest) and int(mtest.group(1)) >= 142, tail)

    zip_checks()
    live_smoke()
    print("RESULT pass=%d fail=%d" % (OK, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
