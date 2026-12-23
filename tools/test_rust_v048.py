#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.48 闸门：内存整理策略放宽（只跳过有可见窗口进程）+ 主显示改为「已用 / 全部」。

验证：
  1) rust/VERSION >= r0.48 / CHANGELOG / SPEC / RELEASE 已记；
  2) memory.rs 用 EnumWindows + IsWindowVisible 收集可见窗口 PID，只跳过 is_protected + 可见 PID，
     不再连坐同应用子进程/同名进程；EmptyWorkingSet 权限仍 0x1000 | 0x0100，不杀进程；
  3) 托盘通知带 Trimmed/已用/全部，tray.rs 填充 {total}/{trimmed}/{processed}/{skipped}；
  4) index.html memResultTip 传 total/trimmed/processed/skipped；
  5) i18n.py 与 rust/assets/ui_*.json 中英同步，check_parity() 四项空，主显已用/全部，「释放」改「整理」；
  6) 隔离实例：/api/memory/status 含 total/avail/in_use；/api/memory/free 返回 trimmed/processed/skipped 与带符号 delta_mb；
  7) 若 r0.48 zip 已打，复核包内 VERSION / 前端 / i18n / 资产表 / exe 一致 + 隐私扫描零命中。
说明：cargo test 在收尾单独串行跑；本闸门默认不重复跑。
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
TOOLS = os.path.join(RUST, "tools")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.48.zip")
MEM = os.path.join(RUST, "src", "memory.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
INDEX = os.path.join(DASH, "index.html")
I18N = os.path.join(DASH, "i18n.py")
UI_ZH = os.path.join(RUST, "assets", "ui_zh.json")
UI_EN = os.path.join(RUST, "assets", "ui_en.json")
OK = FAIL = 0

MEM_KEYS = ("mem_status", "mem_free", "mem_deep", "mem_tip_free", "mem_tip_deep",
            "mem_section_sub", "mem_section_title", "mem_tip_deep_fail", "mem_tip_saved")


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
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def live_smoke():
    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
        return
    td = tempfile.mkdtemp(prefix="agentdash-v048-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    for name in ("index.html", "i18n.py"):
        shutil.copy2(os.path.join(DASH, name), os.path.join(dash, name))
    token = "v048" + "x" * 28
    apps = os.path.join(td, "apps.json")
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
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "u.json"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_PYTHON": os.path.join(ROOT, "runtime", "python", "python.exe"),
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_ZOOMCAM", "AGENTDASH_RUST_INTENT"):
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
            with urllib.request.urlopen(req, timeout=20) as r:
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
        check("GET /api/memory/status 含 total/avail/in_use",
              code == 200 and st.get("ok") is True
              and all(isinstance(mem.get(k), (int, float))
                      for k in ("total_gb", "avail_gb", "in_use_gb")), raw[:240])

        code, raw = call("/api/memory/free", "POST", {})
        fr = json.loads(raw) if code == 200 else {}
        before, after = fr.get("before", {}), fr.get("after", {})
        check("POST /api/memory/free 返回 ok + trimmed/processed/skipped",
              code == 200 and fr.get("ok") is True
              and all(isinstance(fr.get(k), (int, float)) and not isinstance(fr.get(k), bool)
                      for k in ("trimmed_mb", "processed", "skipped")), raw[:260])
        check("处理+跳过覆盖整张进程表（策略未连坐）",
              isinstance(fr.get("processed"), int) and isinstance(fr.get("skipped"), int)
              and fr["processed"] + fr["skipped"] > 0, raw[:200])
        check("结果含前后可用/已用真实数值",
              all(isinstance(x.get(k), (int, float))
                  for x in (before, after) for k in ("avail_gb", "in_use_gb", "total_gb")),
              raw[:240])
        delta = fr.get("delta_mb")
        check("delta_mb 仍为带符号整数",
              isinstance(delta, int) and not isinstance(delta, bool), str(delta))
        check("released_mb 仍为非负口径（兼容旧调用方）",
              isinstance(fr.get("released_mb"), (int, float)) and fr["released_mb"] >= 0,
              str(fr.get("released_mb")))
        print("INFO trimmed=%s processed=%s skipped=%s before in_use=%s after in_use=%s delta=%s MB" %
              (fr.get("trimmed_mb"), fr.get("processed"), fr.get("skipped"),
               before.get("in_use_gb"), after.get("in_use_gb"), delta))
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        out.close()
        err.close()
        shutil.rmtree(td, ignore_errors=True)


def zip_checks():
    import zipfile
    if not os.path.isfile(ZIP):
        print("INFO r0.48 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.48/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.48", ver == "r0.48", ver)
        html = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 内前端 memResultTip 传 total/trimmed/processed/skipped",
              all(k in html for k in ("total: b.total_gb", "trimmed: Math.round",
                                      "processed: Number(j.processed", "skipped: Number(j.skipped")))
        i18n_raw = z.read(prefix + "dashboard/i18n.py").decode("utf-8", "replace")
        check("zip 内 i18n 主显已用/全部且改称整理",
              "已用 {used} / {total} GB" in i18n_raw and "一键整理内存" in i18n_raw
              and "In use {used} / {total} GB" in i18n_raw and "Tidy memory now" in i18n_raw)
        zh = json.loads(z.read(prefix + "assets/ui_zh.json").decode("utf-8"))
        en = json.loads(z.read(prefix + "assets/ui_en.json").decode("utf-8"))
        check("zip 内 ui_zh 主显已用/全部", "已用 {used} / {total} GB" in zh.get("mem_status", ""))
        check("zip 内 ui_en 主显已用/全部", "In use {used} / {total} GB" in en.get("mem_status", ""))
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())
    r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                        os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("隐私扫描零命中（r0.48 zip）", r.returncode == 0, (r.stdout + r.stderr)[-400:])


def main():
    print("== r0.48 rust memory strategy + used/total display ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.48", digits.isdigit() and int(digits) >= 48, rv)
    check("CHANGELOG 已记 r0.48", "## r0.48" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.48", "### r0.48" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.48 红线", "test_rust_v048.py" in text(os.path.join(ROOT, "RELEASE.md")))

    mem = text(MEM)
    check("memory.rs 用 EnumWindows + IsWindowVisible 收集可见窗口 PID",
          all(k in mem for k in ("fn visible_window_pids", "EnumWindows(Some(visible_enum_cb)",
                                 "IsWindowVisible(hwnd)", "GetWindowThreadProcessId(hwnd, &mut pid)")))
    check("memory.rs 只跳过 is_protected + 可见窗口 PID（不再连坐）",
          "is_protected(name, pid, fg, me) || visible.contains(&pid)" in mem
          and "expand_visible_pids" not in mem
          and "HashSet<u32>" in mem)
    check("EmptyWorkingSet 权限仍为 0x1000 | 0x0100，且不杀进程",
          "OpenProcess(0x1000 | 0x0100, 0, pid)" in mem
          and "TerminateProcess" not in mem)
    check("托盘/自动整理通知改报 trimmed/processed/skipped + 已用/全部",
          all(k in mem for k in ("Trimmed: {} MB", "已用内存 In use: {} → {} GB / 全部 total {} GB",
                                 "可用内存 Available: {} → {} GB ({}{} MB，短时 brief)",
                                 "只整理无可见窗口后台进程")))

    tray = text(TRAY)
    tray_mem = tray[tray.find("fn mem_free_click"):tray.find("fn mem_deep_click") + 2500]
    check("tray.rs 两个通知路径都填 {total}/{trimmed}/{processed}/{skipped}",
          tray_mem.count('.replace("{total}"') >= 2
          and tray_mem.count('.replace("{trimmed}"') >= 2
          and tray_mem.count('.replace("{processed}"') >= 2
          and tray_mem.count('.replace("{skipped}"') >= 2)

    html = text(INDEX)
    tip_block = html[html.find("function memResultTip"):html.find("function renderMemory")]
    check("index.html memResultTip 传 total/trimmed/processed/skipped",
          all(k in tip_block for k in ("total: b.total_gb", "trimmed: Math.round(Number(j.trimmed_mb",
                                      "processed: Number(j.processed", "skipped: Number(j.skipped")))

    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))
    check("中文主显已用/全部", "已用 {used} / {total} GB" in i18n.UI_ZH["mem_status"],
          i18n.UI_ZH["mem_status"])
    check("英文主显已用/全部", "In use {used} / {total} GB" in i18n.UI_EN["mem_status"],
          i18n.UI_EN["mem_status"])
    check("按钮/提示措辞改为「整理」（中英）",
          "一键整理内存" in i18n.UI_ZH["mem_free"] and "深度整理" in i18n.UI_ZH["mem_deep"]
          and "Tidy memory now" in i18n.UI_EN["mem_free"]
          and "Deep tidy" in i18n.UI_EN["mem_deep"])
    for k in ("mem_tip_free", "mem_tip_deep"):
        for ph in ("{trimmed}", "{processed}", "{skipped}", "{total}", "{used}", "{used2}", "{gb}", "{gb2}", "{mb}"):
            check("%s 中文含占位符 %s" % (k, ph), ph in i18n.UI_ZH[k], i18n.UI_ZH[k])
            check("%s 英文含占位符 %s" % (k, ph), ph in i18n.UI_EN[k], i18n.UI_EN[k])
    zh_assets = json.loads(text(UI_ZH))
    en_assets = json.loads(text(UI_EN))
    check("ui_zh/ui_en 与 i18n.py 内存 key 逐字一致",
          all(zh_assets.get(k) == i18n.UI_ZH[k] and en_assets.get(k) == i18n.UI_EN[k]
              for k in MEM_KEYS))

    live_smoke()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
