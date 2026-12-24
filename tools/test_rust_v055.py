#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.55 闸门：桌面「小管家」+「连接」页、设置页瘦身、手机内存页一屏重排。

验证：
  1) 根 VERSION / rust/VERSION / APK versionName = r0.55，versionCode=174；
     CHANGELOG / SPEC / RELEASE 已记 r0.55；
  2) 托盘 show_menu 未被改动（关键菜单字符串/项数不变）；
  3) 前端静态契约：桌面 #wkDesk / #p-conn / 连接 tab 仅 APP、小管家圆环/滑块/开关、
     手机 #wkPhone 两栏一屏 + #wkMemDeep + 隐藏 #wkDesk/#btList、设置页瘦身；
  4) i18n 新键双语 + check_parity 四项空 + rust/assets/ui_*.json 全量一致；
  5) Rust conn_ops.rs 与 api.rs 路由对应，全部 /api/conn/* 要 token；
  6) 隔离实例 e2e：GET /api/conn/status 字段与无 token 403；
     POST /api/conn/copy-url / restart 鉴权 403（不带 token 不触发真重启）；
     /api/memory/status 配置字段 + POST /api/config 往返落盘；/api/wk/status 正常；
  7) 若 r0.55 zip 已打，复核包内 VERSION / exe 一致 / 隐私扫描零命中。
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
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUST = os.path.join(ROOT, "rust")
DASH = os.path.join(ROOT, "dashboard")
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.55.zip")
OK = FAIL = 0

NEW_KEYS = (
    "tab_butler", "tab_conn", "butler_mem_title", "butler_auto_title", "butler_auto_hint",
    "mem_auto_watch", "mem_auto_off_state", "mem_auto_cur", "mem_auto_below",
    "mem_auto_above", "mem_threshold_lbl", "mem_min_lbl", "bt_thresh_cap", "bt_min_cap",
    "mem_deep_btn", "mem_deep_confirm", "conn_page_title", "conn_page_sub", "conn_status",
    "conn_ports", "conn_phone", "conn_phone_on", "conn_phone_off", "conn_addr", "conn_copy",
    "conn_copy_ok", "conn_pair", "conn_pair_ok", "conn_setup", "conn_usb", "conn_usb_ok",
    "conn_repair", "conn_restart", "conn_restart_confirm", "conn_restart_ok", "conn_retry",
    "conn_logs", "conn_audio", "conn_firewall", "conn_portfix", "conn_autostart",
    "conn_done", "conn_started", "conn_fail", "wk_remember_s", "wk_restore_s", "wk_forget_s",
)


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
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def run_isolated():
    td = tempfile.mkdtemp(prefix="agentdash-v055-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    token = "v055" + "d" * 28
    apps_p = os.path.join(dash, "apps.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual"}, f)
    shutil.copyfile(os.path.join(DASH, "index.html"), os.path.join(dash, "index.html"))
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_WK": "off",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps_p,
    })
    for k in ("AGENTDASH_RUST_BRIDGE", "AGENTDASH_PYTHON", "AGENTDASH_ZOOMCAM",
              "AGENTDASH_RUST_INTENT", "AGENTDASH_RUST_UPDATE_TEST"):
        env.pop(k, None)
    outf = open(os.path.join(td, "out.log"), "wb")
    errf = open(os.path.join(td, "err.log"), "wb")
    p = subprocess.Popen([EXE, "--server"], cwd=td, env=env, stdout=outf, stderr=errf)
    base = "http://127.0.0.1:%d" % port

    def call(path, body=None, auth=True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"X-Token": token} if auth else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        r = urllib.request.Request(base + path, data=data, headers=headers,
                                   method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    try:
        up = False
        for _ in range(120):
            try:
                with urllib.request.urlopen(base + "/api/ping", timeout=2) as r:
                    if r.status == 200:
                        up = True
                        break
            except Exception:
                pass
            time.sleep(0.1)
        check("隔离服务启动", up)
        if not up:
            return

        st, j = call("/api/conn/status")
        check("GET /api/conn/status 返回 autostart/url/version/ports",
              st == 200 and isinstance(j, dict) and j.get("ok") is True
              and isinstance(j.get("autostart"), bool)
              and all(k in j for k in ("url", "version", "http_port", "cam_port", "mic_port"))
              and "token" not in j and str(j.get("url", "")).startswith("http://"),
              str(j)[:200])
        st, _ = call("/api/conn/status", auth=False)
        check("GET /api/conn/status 无 token → 403", st == 403, "st=%s" % st)
        st, _ = call("/api/conn/restart", {}, auth=False)
        check("POST /api/conn/restart 无 token → 403（不触发真重启）", st == 403, "st=%s" % st)
        st, j = call("/api/conn/copy-url", {})
        check("POST /api/conn/copy-url 返回 {ok} 布尔", st == 200 and isinstance(j.get("ok"), bool), str(j))
        st, j = call("/api/conn/nope", {})
        check("未知 /api/conn/* 返回 not found", st == 200 and j.get("error") == "not found", str(j))

        st, j = call("/api/memory/status")
        check("/api/memory/status 含 config 字段", st == 200
              and isinstance(j.get("config"), dict)
              and all(k in j["config"] for k in ("mem_auto", "mem_threshold", "mem_min_release_mb")),
              str(j)[:200])
        st, j = call("/api/config", {"mem_auto": True, "mem_threshold": 35,
                                     "mem_min_release_mb": 200, "mem_cpu_idle": False,
                                     "mem_clear_clipboard": True})
        check("POST /api/config 内存自动设置往返落盘", st == 200 and j.get("ok") is True, str(j)[:200])
        st, j = call("/api/memory/status")
        c = j.get("config", {})
        check("回读 /api/memory/status config 一致", c.get("mem_auto") is True
              and c.get("mem_threshold") == 35 and c.get("mem_min_release_mb") == 200
              and c.get("mem_cpu_idle") is False and c.get("mem_clear_clipboard") is True, str(c))
        st, j = call("/api/wk/status")
        check("/api/wk/status 正常", st == 200 and isinstance(j.get("items"), list), str(j)[:120])
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close(); errf.close()
        shutil.rmtree(td, ignore_errors=True)


def zip_checks():
    if not os.path.isfile(ZIP):
        print("INFO r0.55 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.55/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.55", ver == "r0.55", ver)
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())
        zi = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 前端含小管家 / 连接页", 'id="wkDesk"' in zi and 'id="p-conn"' in zi)
    r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                        os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("隐私扫描零命中（r0.55 zip）", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def main():
    print("== r0.55 butler + connection page + slim settings + phone one-screen memory ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(RUST, "VERSION")).strip()
    check("VERSION=r0.55", ver == "r0.55", ver)
    check("rust/VERSION=r0.55 与根 VERSION 同步", rver == "r0.55", rver)
    man = text(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
    check("manifest versionCode=174 / versionName=r0.55",
          'android:versionCode="174"' in man and 'android:versionName="r0.55"' in man)
    check("CHANGELOG 已记 r0.55", "## r0.55" in text(os.path.join(ROOT, "CHANGELOG.md")))
    check("rust/CHANGELOG 已记 r0.55", "## r0.55" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("rust/SPEC 已记 r0.55", "### r0.55" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.55", "test_rust_v055.py" in text(os.path.join(ROOT, "RELEASE.md")))

    # 托盘右键菜单不改
    tr = text(os.path.join(RUST, "src", "tray.rs"))
    menu = tr[tr.find("fn show_menu"):tr.find("fn show_menu") + 6000]
    check("托盘 show_menu 关键菜单项保持不变",
          all(k in menu for k in ("ID_WK_LIST", "ID_MEM_FREE", "ID_MEM_DEEP", "ID_UPDATE", "ID_QUIT"))
          and "ID_CONN" not in menu, "menu len=%d" % len(menu))

    # 后端
    co = text(os.path.join(RUST, "src", "conn_ops.rs"))
    ap = text(os.path.join(RUST, "src", "api.rs"))
    check("conn_ops.rs 有 status_json 与 post 路由表",
          "pub fn status_json()" in co and "pub fn post(path: &str" in co
          and all(("/api/conn/" + x) in co for x in (
              "copy-url", "pair", "setup", "usb-tether", "restart", "retry-install",
              "open-logs", "audio-fix", "firewall-fix", "port-fix", "autostart")))
    check("api.rs /api/conn/* 全部 token 鉴权",
          'if p.starts_with("/api/conn/") {' in ap
          and 'if !authed(req) { return forbidden(); }' in ap
          and '"/api/conn/status" => if authed(req)' in ap)
    check("tray.rs 复用函数开放但未改行为",
          all(("pub(crate) fn " + fn) in tr for fn in (
              "autostart_read", "autostart_set", "phone_url", "copy_phone_url_quiet",
              "open_setup", "open_pair_window", "usb_tether", "restart_service",
              "retry_install_apk", "open_logs", "audio_fix", "firewall_fix", "port_fix")))

    # 前端
    html = text(os.path.join(DASH, "index.html"))
    check("桌面小管家容器与圆环/滑块/自动开关",
          all(k in html for k in ('id="wkDesk"', 'id="btMemArc"', 'id="btThreshold"',
                                  'id="btMinRel"', 'id="memAutoGrid"', 'id="memFreeBtn"',
                                  'id="memDeepBtn"', 'id="btAutoState"')))
    check("桌面连接页与 tab 仅 APP 显示",
          all(k in html for k in ('class="tab appOnly" data-p="conn"', 'id="p-conn"',
                                  'id="connCopy"', 'id="connPair"', 'id="connRestart"',
                                  'id="connAutostart"', 'html[data-app="1"] #p-conn{display:none}',
                                  'html[data-app="1"] #p-conn.on{display:flex}'))
          and "function renderConn()" in html and "function wireConn()" in html)
    check("小管家/连接 tab 仅 APP 显示（appOnly）",
          'class="appOnly" data-i18n="tab_butler"' in html
          and 'class="phoneOnly" data-i18n="tab_wk"' in html
          and 'data-i18n="tab_conn"' in html)
    check("设置页瘦身：隐藏手机端偏好组、内存自动清理块已移出",
          'id="prefSec"' in html and 'html[data-app="1"] #prefSec{display:none}' in html
          and 'data-i18n="mem_section_title"' not in html)
    check("手机内存页一屏重排：两栏 + 深度整理大按钮 + 隐藏桌面/列表",
          all(k in html for k in ('id="wkPhone"', 'id="wkMemDeep"', 'id="wkMemFree"',
                                  'html:not([data-app="1"]) #p-wk #wkPhone{display:grid',
                                  'html:not([data-app="1"]) #p-wk #wkDesk,',
                                  'html:not([data-app="1"]) #p-wk #btList{display:none}'))
          and 'data-i18n="wk_remember_s"' in html)
    check("前端 connect/i18n 走 data-i18n，无裸英文 tab 文案残留", 'data-i18n="tab_conn"' in html)
    # 兼容旧闸门字符串
    check("保留 v043/v046/v048/v050/v051 依赖字符串",
          html.count("tick();  // r0.46") == 2
          and 'class="setSec wkMemSec" id="wkMemSec"' in html
          and 'html[data-app="1"] .wkMemSec{display:none}' in html
          and "if (APP) {\n  wireWk();\n  renderWk();" in html
          and "if (!APP) {\n  wireWk();" in html
          and "renderMemory(); }, 15000)" in html
          and "renderWk();\n  }, 5000);" in html
          and "const wkFree = $('wkMemFree');" in html
          and "if (wkFree) wkFree.addEventListener('click', doFree);" in html
          and "saveCfg({mem_auto" in html
          and "total: b.total_gb" in html)

    # i18n
    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n check_parity 四项全空", not any(parity.values()), str(parity))
    check("新键中英双语齐全", all(k in i18n.UI_ZH and k in i18n.UI_EN for k in NEW_KEYS))
    check("wk_page_title/tab_wk 按 APP 分文案",
          i18n.UI_ZH["wk_page_title"] == "小管家" and i18n.UI_EN["wk_page_title"] == "Butler"
          and i18n.UI_ZH["tab_wk"] == "窗口管家" and i18n.UI_EN["tab_wk"] == "Window Keeper")
    zh = json.load(open(os.path.join(RUST, "assets", "ui_zh.json"), encoding="utf-8"))
    en = json.load(open(os.path.join(RUST, "assets", "ui_en.json"), encoding="utf-8"))
    check("rust/assets/ui_zh.json 与 i18n.py 全量一致", zh == i18n.UI_ZH)
    check("rust/assets/ui_en.json 与 i18n.py 全量一致", en == i18n.UI_EN)

    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
    else:
        run_isolated()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
