#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.50 闸门：Rust 桌面 APP 窗口（看板 + 设置 + 窗口管家 + 一键整理内存 + 更新合进原生窗口）。

验证：
  1) rust/VERSION >= r0.50 / CHANGELOG / SPEC / RELEASE 已记；
  2) Cargo.toml 引入 tao / wry（WebView2，不捆绑内核）；main.rs 有 --desktop-app 入口；
  3) desktop.rs：单实例命名事件 + 提到前台、WebView2 数据目录、站外链接走系统浏览器、
     `/?app=1` 带缓存时间戳、最小尺寸、WebView2 失败退回浏览器、单测存在；
  4) tray.rs：open_desktop 以 --desktop-app 独立子进程拉起；左键双击 / 托盘「打开桌面窗口」
     走 open_desktop；右键「打开看板」仍走 open_dashboard；update_click 未改；
  5) api.rs：serve_index 注入 __AGENT_APP__（仅 ?app=1）；/api/wk/* 全部要 token；
     window_keeper::status_json 不回路径；icon::window_icon_rgba 存在；
  6) index.html：APP 外壳（宽侧栏 + 顶部快捷条 + 窗口管家页）、checkUpdateNow/doFree/wireWk；
  7) i18n parity 四项空 + 20 个新键双语 + 资产表一致 + tray_home 文案；
  8) 隔离实例 e2e：/?app=1 注入 true、/ 注入 false、手机 UA 仍 true；
     /api/wk/status 无 token 403、有 token 200 且不含路径；
     /api/wk/forget-one 删指定项并落盘、未知进程 ok=false；remember（无快照）no_target；
     restore 空表 count=0；
  9) 若 r0.50 zip 已打，复核包内 VERSION / 前端 / i18n / 资产表 / exe 一致 + 隐私扫描零命中。
说明：真实开窗（WebView2 渲染器）须在工具沙箱外验证，本闸门不启动窗口；cargo test 收尾单独串行跑。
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
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.50.zip")
MAIN = os.path.join(RUST, "src", "main.rs")
DESKTOP = os.path.join(RUST, "src", "desktop.rs")
TRAY = os.path.join(RUST, "src", "tray.rs")
API = os.path.join(RUST, "src", "api.rs")
WK = os.path.join(RUST, "src", "window_keeper.rs")
ICON = os.path.join(RUST, "src", "icon.rs")
CARGO = os.path.join(RUST, "Cargo.toml")
INDEX = os.path.join(DASH, "index.html")
I18N = os.path.join(DASH, "i18n.py")
UI_ZH = os.path.join(RUST, "assets", "ui_zh.json")
UI_EN = os.path.join(RUST, "assets", "ui_en.json")
OK = FAIL = 0

NEW_KEYS = ("app_brand", "tab_status", "tab_launch", "tab_system", "tab_log", "tab_media",
            "tab_wk", "tab_settings", "wk_page_title", "wk_page_sub", "wk_page_ops",
            "wk_page_hint", "wk_last_target", "wk_no_target", "wk_forget_one", "wk_count",
            "wk_none_restored")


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


def run_isolated():
    """隔离实例：只起 HTTP 服务（不起托盘/看门狗/窗口管家线程），核对注入与 /api/wk/*。"""
    td = tempfile.mkdtemp(prefix="agentdash-v050-")
    inst = os.path.join(td, "install")
    dash = os.path.join(inst, "dashboard")
    os.makedirs(dash)
    token = "v050" + "a" * 28
    apps_p = os.path.join(dash, "apps.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual"}, f)
    shutil.copyfile(INDEX, os.path.join(dash, "index.html"))
    wk_p = os.path.join(inst, "window-keeper.json")
    with open(wk_p, "w", encoding="utf-8") as f:
        json.dump({"apps": [
            {"process": "zzfakeapp1", "x": 10, "y": 20, "w": 300, "h": 200},
            {"process": "zzfakeapp2", "x": 30, "y": 40, "w": 640, "h": 480},
        ]}, f)
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_WK": "off",
        "AGENTDASH_RUST_WK_CONFIG": wk_p,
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

    def call(path, method="GET", body=None, auth=True, ua=None):
        data = None if body is None else json.dumps(body).encode()
        hdr = {"Content-Type": "application/json"}
        if auth:
            hdr["X-Token"] = token
        if ua:
            hdr["User-Agent"] = ua
        req = urllib.request.Request(base + path, method=method, data=data, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    try:
        up = False
        for _ in range(120):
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
        ua_pc = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36"

        st, html_app = call("/?app=1", ua=ua_pc)
        check("?app=1 页面 200 且注入 APP = true", st == 200 and "APP = true" in html_app, "st=%s" % st)
        check("?app=1 无残留占位符", "__AGENT_APP__" not in html_app)
        check("?app=1 页面含桌面外壳（appBar / wk 页 / 快捷条按钮）",
              all(k in html_app for k in ('id="appBar"', 'data-p="wk"', 'id="p-wk"',
                                          'id="abMemFree"', 'id="abUpdBtn"', "data-app")))

        st, html_plain = call("/", ua=ua_pc)
        check("普通 / 页面 200 且 APP = false", st == 200 and "APP = false" in html_plain, "st=%s" % st)
        check("普通 / 页面无残留占位符", "__AGENT_APP__" not in html_plain)

        ua_phone = ("Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36")
        st, html_phone_app = call("/?app=1", ua=ua_phone)
        check("手机 UA + ?app=1 仍强制 APP = true（桌面窗口不被 UA 影响）",
              st == 200 and "APP = true" in html_phone_app)
        st, html_phone = call("/", ua=ua_phone)
        check("手机 UA 普通访问 APP = false", st == 200 and "APP = false" in html_phone)

        # /api/wk/status：无 token 403；有 token 200；不回路径
        st, _ = call("/api/wk/status", auth=False)
        check("GET /api/wk/status 无 token 403", st == 403, "st=%s" % st)
        st, body = call("/api/wk/status")
        d = json.loads(body) if st == 200 else {}
        items = d.get("items") or []
        check("GET /api/wk/status 有 token 200 且列出 2 项",
              st == 200 and isinstance(d.get("enabled"), bool) and len(items) == 2,
              "st=%s body=%s" % (st, body[:200]))
        check("status 不含本机路径（无盘符/反斜杠/正斜杠路径）",
              "\\\\" not in body and "C:" not in body and "/" not in json.dumps(d.get("items", [])))
        check("status 空表 last=null 且项含 process/x/y/w/h",
              d.get("last") is None
              and all(all(k in it for k in ("process", "x", "y", "w", "h")) for it in items),
              body[:200])

        # POST /api/wk/* 无 token 一律 403
        for path, payload in (("/api/wk/remember", {}), ("/api/wk/forget", {}),
                              ("/api/wk/restore", {}), ("/api/wk/forget-one", {"process": "zzfakeapp1"})):
            st, _ = call(path, "POST", payload, auth=False)
            check("POST %s 无 token 403" % path, st == 403, "st=%s" % st)

        # remember：隔离实例没跑窗口管家线程 → 没有前台快照 → no_target
        st, body = call("/api/wk/remember", "POST", {})
        j = json.loads(body) if st == 200 else {}
        check("POST /api/wk/remember 无快照回 no_target",
              st == 200 and j.get("ok") is False and j.get("error") == "no_target",
              "st=%s body=%s" % (st, body[:160]))
        st, body = call("/api/wk/forget", "POST", {})
        j = json.loads(body) if st == 200 else {}
        check("POST /api/wk/forget 无快照回 no_target",
              st == 200 and j.get("ok") is False and j.get("error") == "no_target",
              "st=%s body=%s" % (st, body[:160]))

        # forget-one：删指定项并落盘；未知进程 ok=false
        st, body = call("/api/wk/forget-one", "POST", {"process": "zzfakeapp1"})
        j = json.loads(body) if st == 200 else {}
        check("POST /api/wk/forget-one 删除 zzfakeapp1",
              st == 200 and j.get("ok") is True and j.get("process") == "zzfakeapp1",
              "st=%s body=%s" % (st, body[:160]))
        on_disk = json.loads(text(wk_p))
        procs = [a.get("process") for a in on_disk.get("apps", [])]
        check("forget-one 已落盘（文件只剩 zzfakeapp2）", procs == ["zzfakeapp2"], str(procs))
        st, body = call("/api/wk/status")
        d = json.loads(body)
        check("forget-one 后 status 只剩 1 项", len(d.get("items") or []) == 1
              and (d.get("items") or [{}])[0].get("process") == "zzfakeapp2", body[:200])
        st, body = call("/api/wk/forget-one", "POST", {"process": "zzfakeapp2"})
        j = json.loads(body) if st == 200 else {}
        check("forget-one 删最后一项", st == 200 and j.get("ok") is True, body[:160])
        st, body = call("/api/wk/forget-one", "POST", {"process": "zzfakeapp2"})
        j = json.loads(body) if st == 200 else {}
        check("forget-one 未知/已删进程回 ok=false", st == 200 and j.get("ok") is False, body[:160])
        st, body = call("/api/wk/forget-one", "POST", {"process": ""})
        j = json.loads(body) if st == 200 else {}
        check("forget-one 空进程名回 ok=false no_target",
              st == 200 and j.get("ok") is False and j.get("error") == "no_target", body[:160])
        on_disk = json.loads(text(wk_p))
        check("全部忘记后文件 apps 为空", on_disk.get("apps") == [], text(wk_p)[:160])

        # restore：空表 count=0（只用假进程名，绝不碰真实窗口）
        st, body = call("/api/wk/restore", "POST", {})
        j = json.loads(body) if st == 200 else {}
        check("POST /api/wk/restore 空表回 count=0", st == 200 and j.get("ok") is True
              and j.get("count") == 0, body[:160])
    finally:
        p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
        outf.close()
        errf.close()
        shutil.rmtree(td, ignore_errors=True)


def zip_checks():
    if not os.path.isfile(ZIP):
        print("INFO r0.50 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.50/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.50", ver == "r0.50", ver)
        html = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 内前端含桌面外壳与窗口管家",
              all(k in html for k in ('__AGENT_APP__', 'id="appBar"', 'data-p="wk"',
                                      'id="p-wk"', 'id="abMemFree"', "function wireWk")))
        i18n_raw = z.read(prefix + "dashboard/i18n.py").decode("utf-8", "replace")
        check("zip 内 i18n 含桌面窗口文案",
              "打开桌面窗口" in i18n_raw and "Open desktop window" in i18n_raw
              and "窗口管家" in i18n_raw and "Window Keeper" in i18n_raw)
        zh = json.loads(z.read(prefix + "assets/ui_zh.json").decode("utf-8"))
        en = json.loads(z.read(prefix + "assets/ui_en.json").decode("utf-8"))
        check("zip 内 ui_zh/ui_en 含新键", all(k in zh and k in en for k in NEW_KEYS))
        zexe = z.read(prefix + "agentdash-rust.exe")
        with open(EXE, "rb") as f:
            live = f.read()
        check("zip exe 与 target/release 一致",
              hashlib.md5(zexe).hexdigest() == hashlib.md5(live).hexdigest())
    r = subprocess.run([os.path.join(ROOT, "runtime", "python", "python.exe"),
                        os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    check("隐私扫描零命中（r0.50 zip）", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def main():
    print("== r0.50 rust desktop app window (tao + wry/WebView2) ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.50", digits.isdigit() and int(digits) >= 50, rv)
    check("CHANGELOG 已记 r0.50", "## r0.50" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.50", "### r0.50" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.50", "test_rust_v050.py" in text(os.path.join(ROOT, "RELEASE.md")))

    cargo = text(CARGO)
    check("Cargo.toml 引入 tao 0.37 与 wry 0.57（default-features=false）",
          'tao = "0.37"' in cargo and 'wry = { version = "0.57", default-features = false }' in cargo)

    mn = text(MAIN)
    check("main.rs 注册 mod desktop 与 --desktop-app 早退分支",
          "mod desktop;" in mn and '"--desktop-app"' in mn and "desktop::run()" in mn)

    dk = text(DESKTOP)
    check("desktop.rs 单实例命名事件 + 再次启动只提到前台",
          'Local\\\\AgentDashDesktopFocus' in dk and "CreateEventW" in dk
          and "ERROR_ALREADY_EXISTS" in dk and "SetEvent(h)" in dk
          and "WaitForSingleObject" in dk and "SetForegroundWindow" in dk
          and "SW_RESTORE" in dk)
    check("desktop.rs 加载 /?app=1 且带缓存时间戳 + token 编码",
          'http://127.0.0.1:{}/?app=1&_={}' in dk and "fn url_encode" in dk)
    check("desktop.rs WebView2 数据目录放 LOCALAPPDATA 且可被闸门覆盖",
          'join("AgentDashRust").join("WebView2")' in dk and "AGENTDASH_RUST_WEBVIEW_DIR" in dk
          and "WebContext::new(Some(data_dir))" in dk)
    check("desktop.rs 窗口 1280x820 / 最小 980x640 / 关 devtools 与右键菜单",
          "LogicalSize::new(1280.0, 820.0)" in dk and "LogicalSize::new(980.0, 640.0)" in dk
          and "with_devtools(false)" in dk and "with_default_context_menus(false)" in dk)
    check("desktop.rs 站内导航放行、站外与新窗口交系统浏览器",
          "with_navigation_handler" in dk and "open_external(&u)" in dk
          and "NewWindowResponse::Deny" in dk and "ShellExecuteW" in dk)
    check("desktop.rs WebView2 失败退回默认浏览器",
          "WebView2 初始化失败" in dk and "open_external(&url)" in dk)
    check("desktop.rs 单测 url_encode / app_url 存在",
          "fn url_encode_keeps_hex_and_escapes_others()" in dk
          and "fn app_url_uses_app_flag_and_cache_buster()" in dk)

    tr = text(TRAY)
    od = tr[tr.find("fn open_desktop"):tr.find("fn open_dashboard")]
    check("tray open_desktop 以 --desktop-app 独立子进程拉起（不弹控制台）",
          'arg("--desktop-app")' in od and "0x0000_0008 | 0x0000_0200" in od
          and "Stdio::null()" in od)
    check("托盘左键双击走 open_desktop", "WM_LBUTTONDBLCLK => { open_desktop(); 0 }" in tr)
    check("托盘菜单「打开桌面窗口」走 open_desktop",
          "x if x == ID_OPEN_DESKTOP as i32 => open_desktop()" in tr and 't("tray_home")' in tr)
    check("托盘右键「打开看板」仍走 open_dashboard",
          "x if x == ID_OPEN_DASH as i32 => open_dashboard()" in tr and 't("desk_m1")' in tr)
    uc = tr[tr.find("fn update_click"):tr.find("fn wk_restore")]
    check("托盘 update_click 未改（只打开看板、不发气泡）",
          "open_dashboard()" in uc and "notify(" not in uc)

    ap = text(API)
    check("api serve_index 仅 ?app=1 注入 __AGENT_APP__=true 并强制 desktop",
          'query_param("app")' in ap and 'html.replace("__AGENT_APP__"' in ap
          and "if app_mode { desktop = true; }" in ap)
    check("api 新增 /api/wk/status 且 /api/wk/* POST 要 token",
          '"/api/wk/status" => Response::json(200, &crate::window_keeper::status_json())' in ap
          and 'p.starts_with("/api/wk/")' in ap and "fn wk_post(req: &Request)" in ap
          and "return forbidden();" in ap[ap.find('p.starts_with("/api/wk/")'):ap.find("fn wk_post")])
    for path in ('"/api/wk/remember"', '"/api/wk/forget"', '"/api/wk/restore"', '"/api/wk/forget-one"'):
        check("api wk_post 处理 " + path, path in ap[ap.find("fn wk_post"):ap.find("pub fn dispatch")])

    wk = text(WK)
    check("window_keeper 新增 enabled()/status_json() 且不回路径",
          "pub fn enabled() -> bool" in wk and "pub fn status_json() -> String" in wk
          and '\\"process\\":' in wk and "fn status_json_lists_items_and_hides_paths()" in wk)
    check("icon.rs 新增 window_icon_rgba()", "pub fn window_icon_rgba()" in text(ICON))

    html = text(INDEX)
    check("前端 APP 开关与 data-app 属性",
          "APP = __AGENT_APP__" in html and "setAttribute('data-app', '1')" in html)
    check("前端 APP 外壳：宽侧栏标签 + 顶部快捷条 + 窗口管家页",
          all(k in html for k in ('html[data-app="1"] #rail{width:178px',
                                  'id="appBar"', 'id="abTitle"', 'id="abMem"',
                                  'id="abMemFree"', 'id="abUpd"', 'id="abUpdBtn"',
                                  'data-p="wk"', 'id="p-wk"', 'class="tlab"')))
    check("前端 APP 不自动全屏", "if (APP) return;" in html[html.find("async function goFullscreen"):
                                                     html.find("async function goFullscreen") + 400])
    check("前端检查更新/整理内存/窗口管家函数齐全",
          all(k in html for k in ("function checkUpdateNow()", "async function renderWk()",
                                  "function wireWk()", "function wkErrText", "function wkMsg",
                                  "/api/wk/forget-one", "/api/wk/remember", "/api/wk/forget",
                                  "/api/wk/restore")))
    check("前端 APP 初始化挂载窗口管家与定时刷新",
          "if (APP) {\n  wireWk();\n  renderWk();" in html and "renderMemory(); }, 15000)" in html
          and "renderWk();\n  }, 5000);" in html)

    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))
    zh_assets = json.loads(text(UI_ZH))
    en_assets = json.loads(text(UI_EN))
    for k in NEW_KEYS:
        check("新键双语齐全: " + k,
              k in i18n.UI_ZH and k in i18n.UI_EN and k in zh_assets and k in en_assets)
        if k in zh_assets and k in i18n.UI_ZH:
            check("资产表与 i18n.py 一致: " + k,
                  zh_assets[k] == i18n.UI_ZH[k] and en_assets[k] == i18n.UI_EN[k])
    check("tray_home 改为「打开桌面窗口 / Open desktop window」",
          i18n.UI_ZH["tray_home"] == "打开桌面窗口"
          and i18n.UI_EN["tray_home"] == "Open desktop window"
          and zh_assets["tray_home"] == "打开桌面窗口"
          and en_assets["tray_home"] == "Open desktop window")

    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
    else:
        run_isolated()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
