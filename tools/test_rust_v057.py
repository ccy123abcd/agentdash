#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.57 闸门：原生 Rust Dock 栏 + 桌面启动首帧优化（不重写 WebView 前端）。

验证：
  1) 版本 r0.57 / versionCode 176，文档已记 r0.57；
  2) 桌面首帧优化静态契约：with_visible(false)、首帧 IPC、兜底显示、关窗隐藏保温、
     --hidden 预热、focus_existing、desktop::terminate、子进程探活；
  3) 原生 Dock 静态契约：dock.rs 分层窗口自绘、无 wry/WebView 依赖、
     图标来自 apps.json、单击 launch_by_id、拖动 reorder_apps、悬停放大/自动隐藏；
  4) config_store 新字段默认值/范围/夹紧 + 写锁 + reorder_apps 只改顺序；
  5) 前端设置页「桌面体验」组（仅桌面 APP）、首帧脚本兼容手机/浏览器、i18n 双语 + 资产一致；
  6) 隔离实例 e2e（DOCK/PREWARM/TRAY 全关）：
     - GET /api/config 返回 dock 字段默认值；
     - POST 越界值被夹紧、字段落盘、apps 不被破坏；
     - 无 token 403；
  7) 若 r0.57 zip 已打，复核包内 VERSION / 前端 / 隐私扫描零命中。
"""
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
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.57.zip")
OK = FAIL = 0

NEW_KEYS = (
    "set_desktop_title", "set_desktop_sub", "dock_title", "dock_enabled",
    "dock_enabled_hint", "dock_size", "dock_size_val", "dock_magnify",
    "dock_magnify_scale", "dock_magnify_val", "dock_autohide", "dock_hint",
    "dock_prewarm", "dock_prewarm_hint", "dock_reorder_fail",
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
    td = tempfile.mkdtemp(prefix="agentdash-v057-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    token = "v057" + "d" * 28
    apps_p = os.path.join(dash, "apps.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual",
                   "apps": [{"id": "a", "name": "A", "type": "url", "target": "https://a/"},
                            {"id": "b", "name": "B", "type": "url", "target": "https://b/"}]}, f)
    shutil.copyfile(os.path.join(DASH, "index.html"), os.path.join(dash, "index.html"))
    with open(os.path.join(td, "VERSION"), "w", encoding="utf-8") as f:
        f.write("r0.57")
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_WK": "off",
        "AGENTDASH_RUST_DOCK": "off",
        "AGENTDASH_RUST_PREWARM": "off",
        "AGENTDASH_RUST_LOGS_DIR": os.path.join(td, "logs"),
        "AGENTDASH_RUST_EVENTS_PATH": os.path.join(td, "logs", "events.jsonl"),
        "AGENTDASH_DASHBOARD_DIR": dash,
        "AGENTDASH_RUST_CONFIG_PATH": apps_p,
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "updater-state.json"),
    })
    proc = subprocess.Popen([EXE, "--server"], cwd=td, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return td, port, token, apps_p, env, proc


def http_req(port, path, token=None, body=None, method=None):
    url = "http://127.0.0.1:%d%s" % (port, path)
    headers = {}
    if token:
        headers["X-Token"] = token
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=6) as x:
            return x.status, json.loads(x.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}
    except Exception as e:
        return 0, {"error": str(e)}


def main():
    global OK, FAIL
    print("== r0.57 native Rust Dock + desktop first-frame ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(RUST, "VERSION")).strip()
    man = text(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
    check("VERSION=r0.57", ver == "r0.57", ver)
    check("rust/VERSION=r0.57", rver == "r0.57", rver)
    check("manifest versionCode=176 / versionName=r0.57",
          'android:versionCode="176"' in man and 'android:versionName="r0.57"' in man)
    check("CHANGELOG 已记 r0.57", "## r0.57" in text(os.path.join(ROOT, "CHANGELOG.md")))
    check("rust/CHANGELOG 已记 r0.57", "## r0.57" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("rust/SPEC 已记 r0.57", "r0.57" in text(os.path.join(RUST, "SPEC.md")))
    check("README 进度表已记 r0.57", "| r0.57 |" in text(os.path.join(ROOT, "README.md")))
    check("RELEASE 规范记录已记 r0.57", "r0.57" in text(os.path.join(ROOT, "RELEASE.md")))

    # 桌面首帧优化静态契约
    dsk = text(os.path.join(RUST, "src", "desktop.rs"))
    check("desktop 隐藏创建 with_visible(false)", ".with_visible(false)" in dsk)
    check("desktop 首帧 IPC 消息", "__agentdash_first_frame__" in dsk)
    check("desktop IPC handler", "with_ipc_handler" in dsk)
    check("desktop 页面加载兜底", "with_on_page_load_handler" in dsk and "PageLoadEvent::Finished" in dsk)
    check("desktop 总超时兜底", "desktop-fallback" in dsk and "2500" in dsk)
    check("desktop 关窗隐藏不退出（原生 ShowWindow SW_HIDE）",
          "CloseRequested" in dsk and "hide_desktop_window" in dsk and "SW_HIDE" in dsk)
    check("desktop --hidden 预热参数", '"--hidden"' in dsk)
    check("desktop focus_existing 唤醒已有实例", "pub fn focus_existing" in dsk)
    check("desktop terminate 退出事件", "pub fn terminate" in dsk and "AgentDashDesktopQuit" in dsk)
    check("desktop 子进程 ping 探活", "desktop-ping" in dsk and "/api/ping" not in dsk or "TcpStream::connect_timeout" in dsk)
    tr = text(os.path.join(RUST, "src", "tray.rs"))
    check("tray 预热 prewarm_desktop", "pub(crate) fn prewarm_desktop" in tr)
    check("tray 预热 --hidden", 'cmd.arg("--desktop-app").arg("--hidden")' in tr)
    check("tray 打开窗口优先 focus_existing", "focus_existing()" in tr)
    check("tray 重启/退出通知 desktop::terminate", tr.count("crate::desktop::terminate()") >= 2)

    # Dock 静态契约
    dock = text(os.path.join(RUST, "src", "dock.rs"))
    check("dock 模块存在且无 wry/WebView 依赖",
          "wry" not in dock and "WebView" not in dock and "tao::" not in dock)
    check("dock 分层窗口样式", "WS_EX_LAYERED" in dock and "WS_EX_TOPMOST" in dock
          and "WS_EX_TOOLWINDOW" in dock and "WS_EX_NOACTIVATE" in dock)
    check("dock UpdateLayeredWindow 自绘", "UpdateLayeredWindow" in dock)
    check("dock wndproc 重入安全（try_borrow_mut）",
          "try_borrow_mut" in dock and "fn with_dock" in dock)
    check("dock 读取 apps.json", "config::apps_path()" in dock)
    check("dock 单击启动 launch_by_id", "launcher::launch_by_id" in dock)
    check("dock 拖动排序 reorder_apps", "reorder_apps(&ids)" in dock)
    check("dock 悬停放大/自动隐藏", "hover_scales" in dock and "dock_autohide" in dock
          and "autohide" in dock and "hide_offset" in dock)
    check("dock 配置刷新 refresh()", "pub fn refresh" in dock and "REFRESH" in dock)
    check("dock AGENTDASH_RUST_DOCK 开关", "AGENTDASH_RUST_DOCK" in dock)
    check("dock 纯函数单测", "hover_scales_center_and_neighbors" in dock
          and "move_item_reorders_correctly" in dock and "dock_geometry_centers_at_bottom_of_workarea" in dock
          and "slot_at_maps_cursor_to_nearest_icon" in dock)
    mn = text(os.path.join(RUST, "src", "main.rs"))
    check("main 注册并启动 dock", "mod dock;" in mn and "dock::start()" in mn)
    check("main 启动预热", "tray::prewarm_desktop()" in mn)
    api = text(os.path.join(RUST, "src", "api.rs"))
    check("api 配置保存后刷新 dock", "crate::dock::refresh()" in api)
    cs = text(os.path.join(RUST, "src", "config_store.rs"))
    for key in ("dock_enabled", "dock_size", "dock_magnify", "dock_magnify_scale",
                "dock_autohide", "desktop_prewarm"):
        check("config_store 字段 " + key, ('"' + key + '"') in cs)
    check("config_store 写锁", "WRITE_LOCK" in cs and "pub fn reorder_apps" in cs)
    check("config_store DockSettings 默认值", "magnify_scale: 1.35" in cs and "size: 56" in cs
          and "prewarm: true" in cs and "enabled: false" in cs)
    check("config_store 单测", "dock_fields_defaults_and_clamp" in cs
          and "reorder_apps_keeps_other_fields_and_app_payload" in cs)
    ico = text(os.path.join(RUST, "src", "icon.rs"))
    check("icon 新增 app_icon_rgba", "pub fn app_icon_rgba" in ico)

    # i18n
    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n check_parity 四项空", not any(parity.values()), str(parity))
    for k in NEW_KEYS:
        check("i18n 双语键 " + k, k in i18n.UI_ZH and k in i18n.UI_EN)
    zh = json.load(open(os.path.join(RUST, "assets", "ui_zh.json"), encoding="utf-8"))
    en = json.load(open(os.path.join(RUST, "assets", "ui_en.json"), encoding="utf-8"))
    check("资产表与 i18n.py 全量一致", zh == i18n.UI_ZH and en == i18n.UI_EN)

    # 前端静态契约
    html = text(os.path.join(DASH, "index.html"))
    check("设置页桌面体验组仅桌面显示", 'class="setSec appOnly" id="desktopSec"' in html
          and "html[data-app=\"1\"] #desktopSec{display:flex}" in html
          and "html:not([data-app=\"1\"]) #desktopSec{display:none}" in html)
    for el in ("dockEnabledGrid", "dockSize", "dockSizeVal", "dockMagnifyGrid",
               "dockMagnifyScale", "dockMagnifyVal", "dockAutohideGrid", "dockPrewarmGrid"):
        check("前端控件 " + el, ('id="' + el + '"') in html)
    check("前端 Dock 保存走 saveCfg", "saveCfg({dock_size" in html and "saveCfg({dock_magnify_scale" in html)
    check("前端 Dock 配置回写", "CFG.dock_enabled = j.dock_enabled" in html)
    check("前端首帧通知脚本", "__agentdash_first_frame__" in html and "window.ipc.postMessage" in html)
    check("前端首帧脚本兼容无 ipc（手机/浏览器）",
          "if (window.ipc && window.ipc.postMessage)" in html)

    check("EXE 已编译", os.path.isfile(EXE))

    # 隔离实例 e2e
    td, port, token, apps_p, env, proc = run_isolated()
    try:
        for _ in range(40):
            s, _ = http_req(port, "/api/ping")
            if s == 200:
                break
            time.sleep(0.25)
        s, ping = http_req(port, "/api/ping")
        check("隔离服务启动", s == 200 and ping.get("version") == "r0.57", str(ping))

        # 无 token 403
        s, _ = http_req(port, "/api/config")
        check("无 token 读配置 403", s == 403)
        s, _ = http_req(port, "/api/config", None, {"dock_enabled": True}, "POST")
        check("无 token 写配置 403", s == 403)

        # 默认值
        s, cfg = http_req(port, "/api/config", token)
        check("默认 dock_enabled=false", s == 200 and cfg.get("dock_enabled") is False, str(cfg)[:200])
        check("默认 dock_size=56", cfg.get("dock_size") == 56, str(cfg.get("dock_size")))
        check("默认 dock_magnify=true", cfg.get("dock_magnify") is True)
        check("默认 dock_magnify_scale=1.35", abs((cfg.get("dock_magnify_scale") or 0) - 1.35) < 1e-6,
              str(cfg.get("dock_magnify_scale")))
        check("默认 dock_autohide=false", cfg.get("dock_autohide") is False)
        check("默认 desktop_prewarm=true", cfg.get("desktop_prewarm") is True)

        # 写入 + 越界夹紧 + 落盘
        s, saved = http_req(port, "/api/config", token,
                            {"dock_enabled": True, "dock_size": 999, "dock_magnify": False,
                             "dock_magnify_scale": 9.9, "dock_autohide": True,
                             "desktop_prewarm": False}, "POST")
        check("保存 dock 配置 200", s == 200 and saved.get("ok") is True, str(saved)[:200])
        check("dock_size 夹紧 96", saved.get("dock_size") == 96, str(saved.get("dock_size")))
        check("dock_magnify_scale 夹紧 1.6",
              abs((saved.get("dock_magnify_scale") or 0) - 1.6) < 1e-6, str(saved.get("dock_magnify_scale")))
        check("dock 布尔字段回读", saved.get("dock_enabled") is True and saved.get("dock_magnify") is False
              and saved.get("dock_autohide") is True and saved.get("desktop_prewarm") is False)
        on_disk = json.load(open(apps_p, encoding="utf-8"))
        check("dock 字段已落盘", on_disk.get("dock_enabled") is True and on_disk.get("dock_size") == 96
              and on_disk.get("dock_magnify") is False and on_disk.get("dock_autohide") is True
              and on_disk.get("desktop_prewarm") is False)
        check("apps 未被破坏（仍 2 个）", len(on_disk.get("apps", [])) == 2
              and on_disk["apps"][0].get("id") == "a")

        # 下界夹紧
        s, saved2 = http_req(port, "/api/config", token,
                             {"dock_size": 1, "dock_magnify_scale": 0.1}, "POST")
        check("dock_size 夹紧 36", saved2.get("dock_size") == 36, str(saved2.get("dock_size")))
        check("dock_magnify_scale 夹紧 1.2",
              abs((saved2.get("dock_magnify_scale") or 0) - 1.2) < 1e-6, str(saved2.get("dock_magnify_scale")))
        check("token 仍保留", json.load(open(apps_p, encoding="utf-8")).get("token") == token)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
        shutil.rmtree(td, ignore_errors=True)

    # 若已打包，复核 zip
    if os.path.isfile(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            prefix = "AgentDash-Rust-r0.57/"
            check("zip 内 VERSION=r0.57",
                  z.read(prefix + "VERSION").decode("utf-8").strip() == "r0.57")
            html_in_zip = z.read(prefix + "dashboard/index.html")
            check("zip 内含桌面体验组", b"desktopSec" in html_in_zip)
            check("zip 内含首帧通知", b"__agentdash_first_frame__" in html_in_zip)
        priv = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                              capture_output=True, text=True)
        check("zip 隐私扫描零命中", priv.returncode == 0, priv.stdout[-300:] + priv.stderr[-300:])
    else:
        print("INFO r0.57 zip 尚未打包（package_rust 后复核）")

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
