#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.51 闸门：启动页可编辑（双端同步）、手机端窗口管家并入内存页、日志双端适配、
内存整理 Wise 风格动画弹窗。

验证：
  1) rust/VERSION >= r0.51 / CHANGELOG / SPEC / RELEASE 已记；
  2) index.html 启动页编辑：编辑按钮、管理弹层（改名/左右移/删除）、添加弹层
     （网址自动补 https、默认名取域名、从文件夹选择）、编辑态铅笔与添加卡、
     保存走 /api/config {apps} 并把回包归一化后的 apps 写回 CFG；
  3) 手机端内存合并页：标题/图标按 APP 切换、内存块 .wkMemSec 在 APP 隐藏、
     一键整理按钮 #wkMemFree、renderWk 不再 `if (!APP) return`、非 APP 也 wireWk + 5 秒刷新；
  4) 日志页双端适配：#logWrap 两栏（APP grid）/手机单列 flex、事件结构化行（kind/播报/来源/文本）、
     最多 30 条 + 计数、用量结构化行；
  5) 内存整理弹窗：#memModal 圆环 SVG + 进度推进、整理中→结果（释放量、前后已用/可用、
     明细、备注、完成关闭）、doFree/深度释放均走 memTidyModal 且仍立刻 renderMemory + tick()；
  6) i18n parity 四项空 + r0.51 新键双语齐全 + 资产表与 i18n.py 逐键一致；
  7) 隔离实例 e2e：/?app=1 注入 true、/ 注入 false；POST /api/config {apps} 归一化
     （名称截断 20 / 重名 id 加 -2 / 非法类型 400）并落盘、/api/stats apps 顺序一致；
     /api/wk/status 200；/api/memory/status|free 字段齐全；/api/events?recent=30 可读；
  8) 若 r0.51 zip 已打，复核包内 VERSION / 前端 / i18n / 资产表 / exe 一致 + 隐私扫描零命中。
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
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.51.zip")
INDEX = os.path.join(DASH, "index.html")
UI_ZH = os.path.join(RUST, "assets", "ui_zh.json")
UI_EN = os.path.join(RUST, "assets", "ui_en.json")
OK = FAIL = 0

NEW_KEYS = (
    "launch_edit", "launch_done", "launch_add", "launch_add_hint", "launch_empty_hint",
    "app_sheet_title", "app_name", "launch_save", "launch_move_left", "launch_move_right",
    "launch_delete", "launch_cancel", "app_add_title", "app_add_url", "app_add_name",
    "app_add_url_ph", "app_add_url_btn", "app_add_from_folder", "app_add_bad_url",
    "app_saved", "app_removed",
    "mem_page_title", "mem_page_sub", "mem_page_hint", "ev_count",
    "mm_title", "mm_working", "mm_working_sub", "mm_freed", "mm_freed_mb",
    "mm_used", "mm_avail", "mm_total", "mm_detail", "mm_note", "mm_close",
    "mm_fail", "mm_deep_fail",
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
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def run_isolated():
    """隔离实例：只起 HTTP 服务，核对启动页配置落盘、内存/窗口管家接口与事件读取。"""
    td = tempfile.mkdtemp(prefix="agentdash-v051-")
    inst = os.path.join(td, "install")
    dash = os.path.join(inst, "dashboard")
    os.makedirs(dash)
    token = "v051" + "b" * 28
    apps_p = os.path.join(dash, "apps.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual"}, f)
    shutil.copyfile(INDEX, os.path.join(dash, "index.html"))
    wk_p = os.path.join(inst, "window-keeper.json")
    with open(wk_p, "w", encoding="utf-8") as f:
        json.dump({"apps": [
            {"process": "zzfakeapp1", "x": 10, "y": 20, "w": 300, "h": 200},
        ]}, f)
    logs = os.path.join(td, "logs")
    os.makedirs(logs)
    ev_p = os.path.join(logs, "events.jsonl")
    with open(ev_p, "w", encoding="utf-8") as f:
        for i in range(5):
            f.write(json.dumps({"id": "e%d" % i, "ts": 1760000000 + i, "kind": "done",
                                "source": "WorkBuddy", "text": "t%d" % i, "speak": False}) + "\n")
    port, dport = free_port(), free_port()
    env = dict(os.environ)
    env.update({
        "AGENTDASH_RUST_PORT": str(port),
        "AGENTDASH_RUST_DISCOVER_PORT": str(dport),
        "AGENTDASH_RUST_NO_WATCHDOG": "1",
        "AGENTDASH_RUST_TRAY": "off",
        "AGENTDASH_RUST_WK": "off",
        "AGENTDASH_RUST_WK_CONFIG": wk_p,
        "AGENTDASH_RUST_LOGS_DIR": logs,
        "AGENTDASH_RUST_EVENTS_PATH": ev_p,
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

    def call(path, method="GET", body=None, auth=True):
        data = None if body is None else json.dumps(body).encode()
        hdr = {"Content-Type": "application/json"}
        if auth:
            hdr["X-Token"] = token
        req = urllib.request.Request(base + path, method=method, data=data, headers=hdr)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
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

        st, html_app = call("/?app=1")
        check("?app=1 注入 APP = true 且含 r0.51 新 UI",
              st == 200 and "APP = true" in html_app and "__AGENT_APP__" not in html_app
              and all(k in html_app for k in ('id="launchEditBtn"', 'id="appSheet"',
                                              'id="appAdd"', 'id="memModal"', 'id="logWrap"',
                                              'id="wkMemSec"', 'id="wkMemFree"')),
              "st=%s" % st)
        st, html_plain = call("/")
        check("普通 / 注入 APP = false", st == 200 and "APP = false" in html_plain)

        # 启动页保存：归一化 + 落盘 + stats 顺序一致
        st, body = call("/api/config", "POST", {"apps": [
            {"name": "文档站", "type": "url", "target": "https://docs.example.com/a"},
            {"name": "", "type": "url", "target": "https://www.bing.com"},
            {"name": "名字超过二十个字应该被截断掉多余部分啊啊啊", "type": "url",
             "target": "https://x.example.com", "id": "dup"},
            {"name": "重复 id", "type": "url", "target": "https://y.example.com", "id": "dup"},
        ]})
        j = json.loads(body) if st == 200 else {}
        got = j.get("apps") or []
        check("POST /api/config {apps} 200 并返回归一化 apps",
              st == 200 and j.get("ok") is True and len(got) == 4,
              "st=%s body=%s" % (st, body[:200]))
        check("空名默认从网址推导非空名称",
              len(got) > 1 and "bing" in (got[1].get("name") or ""), str(got[1:2]))
        check("名称截断 20 字",
              len(got) > 2 and len(got[2].get("name", "")) == 20, str(got[2:3]))
        check("重复 id 自动加 -2",
              len(got) > 3 and got[2].get("id") == "dup" and got[3].get("id") == "dup-2",
              str([a.get("id") for a in got]))
        check("顺序保持（先添加在前）",
              [a.get("target") for a in got] == ["https://docs.example.com/a",
                                                 "https://www.bing.com",
                                                 "https://x.example.com",
                                                 "https://y.example.com"],
              str([a.get("target") for a in got]))
        disk = json.loads(text(apps_p))
        check("apps.json 已落盘 4 项且顺序一致",
              [a.get("target") for a in disk.get("apps", [])]
              == ["https://docs.example.com/a", "https://www.bing.com",
                  "https://x.example.com", "https://y.example.com"],
              str(disk.get("apps")))
        st, body = call("/api/config", "POST", {"apps": [{"name": "坏", "type": "bad",
                                                          "target": "x"}]})
        check("非法类型回 400 且不写盘", st == 400, "st=%s body=%s" % (st, body[:160]))
        disk2 = json.loads(text(apps_p))
        check("400 后 apps.json 未被破坏", len(disk2.get("apps", [])) == 4)

        st, body = call("/api/stats")
        stats = json.loads(body) if st == 200 else {}
        s_apps = stats.get("apps") or []
        check("/api/stats apps 与落盘顺序一致且带 host",
              st == 200 and [a.get("name") for a in s_apps][:4]
              == [a.get("name") for a in disk["apps"]]
              and s_apps[0].get("host") == "docs.example.com",
              "st=%s apps=%s" % (st, str(s_apps)[:240]))

        # 窗口管家：手机端也读同一接口
        st, body = call("/api/wk/status")
        d = json.loads(body) if st == 200 else {}
        check("GET /api/wk/status 200 且列出 1 项",
              st == 200 and isinstance(d.get("enabled"), bool)
              and len(d.get("items") or []) == 1, body[:200])

        # 内存接口字段（弹窗结果要用的字段）
        st, body = call("/api/memory/status")
        m = json.loads(body) if st == 200 else {}
        mem = m.get("memory") or {}
        check("GET /api/memory/status 含 total/avail/in_use",
              st == 200 and all(k in mem for k in ("total_gb", "avail_gb", "in_use_gb")),
              body[:200])
        st, body = call("/api/memory/free", "POST", {})
        fr = json.loads(body) if st == 200 else {}
        check("POST /api/memory/free 返回弹窗所需字段",
              st == 200 and fr.get("ok") is True
              and all(k in fr for k in ("before", "after", "released_mb", "delta_mb",
                                        "trimmed_mb", "skipped", "processed"))
              and all(k in (fr.get("before") or {}) for k in ("total_gb", "avail_gb", "in_use_gb"))
              and all(k in (fr.get("after") or {}) for k in ("total_gb", "avail_gb", "in_use_gb")),
              body[:260])

        # 日志：recent=30 读 5 条种子事件
        st, body = call("/api/events?recent=30")
        ev = json.loads(body) if st == 200 else {}
        evs = ev.get("events") if isinstance(ev, dict) else None
        if evs is None and isinstance(ev, list):
            evs = ev
        check("GET /api/events?recent=30 200 且读到 5 条",
              st == 200 and isinstance(evs, list) and len(evs) == 5, body[:200])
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
        print("INFO r0.51 zip 尚未打包（package_rust 后复核）")
        return
    with zipfile.ZipFile(ZIP) as z:
        prefix = "AgentDash-Rust-r0.51/"
        ver = z.read(prefix + "VERSION").decode().strip()
        check("zip 内 VERSION=r0.51", ver == "r0.51", ver)
        html = z.read(prefix + "dashboard/index.html").decode("utf-8", "replace")
        check("zip 内前端含 r0.51 四项改动",
              all(k in html for k in ('id="launchEditBtn"', 'id="appSheet"', 'id="appAdd"',
                                      'id="wkMemSec"', 'id="logWrap"', 'id="memModal"',
                                      "function memTidyModal", "function setLaunchEdit")))
        i18n_raw = z.read(prefix + "dashboard/i18n.py").decode("utf-8", "replace")
        check("zip 内 i18n 含 r0.51 新文案",
              "添加网址" in i18n_raw and "Add URL" in i18n_raw
              and "内存整理" in i18n_raw and "Memory tidy" in i18n_raw)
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
    check("隐私扫描零命中（r0.51 zip）", r.returncode == 0, (r.stdout + r.stderr)[-300:])


def main():
    print("== r0.51 launch edit / phone memory merge / log dual-end / memory modal ==")
    rv = text(os.path.join(RUST, "VERSION")).strip()
    digits = rv.replace("r", "").replace(".", "")
    check("rust/VERSION >= r0.51", digits.isdigit() and int(digits) >= 51, rv)
    check("CHANGELOG 已记 r0.51", "## r0.51" in text(os.path.join(RUST, "CHANGELOG.md")))
    check("SPEC 已记 r0.51", "### r0.51" in text(os.path.join(RUST, "SPEC.md")))
    check("RELEASE 已记 r0.51", "test_rust_v051.py" in text(os.path.join(ROOT, "RELEASE.md")))

    html = text(INDEX)

    # ---- A 启动页可编辑（双端共用同一套 apps.json） ----
    check("启动页编辑态：按钮/开关/铅笔/添加卡",
          all(k in html for k in ('id="launchEditBtn"', "let LAUNCH_EDIT = false",
                                  "function setLaunchEdit", "LAUNCH_EDIT ? '|edit' : ''",
                                  '<span class="appEdit">✎</span>',
                                  'class="app addTile" id="appAddTile"',
                                  "launch_empty_hint")))
    check("启动页编辑态点卡片进管理弹层（非编辑态才启动）",
          "if (LAUNCH_EDIT) { openAppSheet(el.dataset.id); return; }" in html
          and 'id="appSheet"' in html and 'id="appAdd"' in html
          and all(k in html for k in ("function openAppSheet", "function closeAppSheet",
                                      "function openAppAdd", "function closeAppAdd")))
    check("管理弹层：改名 / 左移 / 右移 / 删除 / 保存",
          all(k in html for k in ('id="appSheetSave"', 'id="appSheetLeft"', 'id="appSheetRight"',
                                  'id="appSheetDel"', 'id="appSheetName"')))
    check("添加弹层：网址自动补 https + URL 校验 + 默认名取域名",
          "if (!/^https?:\\/\\//i.test(url)) url = 'https://' + url;" in html
          and "new URL(" in html and "app_add_bad_url" in html
          and "app_add_from_folder" in html and "openPicker()" in html)
    check("保存走 /api/config {apps} 并用回包归一化结果写回 CFG",
          "async function saveApps()" in html
          and "saveCfg({apps: CFG.apps || []})" in html
          and "CFG.apps = j.apps || CFG.apps" in html
          and "await saveApps()" in html)
    check("启动网格 3 列（手机与桌面同布局）",
          ".apps{flex:1;display:grid;grid-template-columns:1fr 1fr 1fr" in html)
    check("桌面 APP 启动页限宽居中 + 卡片行高",
          'html[data-app="1"] #p-launch .apps{max-width:1040px;width:100%;margin:0 auto;' in html)

    # ---- B 手机端窗口管家并入内存页 ----
    check("手机端标题/图标按 APP 切换（窗口管家 ↔ 内存）",
          'html[data-app="1"] .phoneOnly{display:none}' in html
          and 'html:not([data-app="1"]) .appOnly{display:none}' in html
          and 'class="appOnly" data-i18n="wk_page_title"' in html
          and 'class="phoneOnly" data-i18n="mem_page_title"' in html
          and 'class="appOnly" viewBox="0 0 24 24"' in html
          and 'class="phoneOnly" viewBox="0 0 24 24"' in html)
    check("手机端内存块（APP 隐藏，桌面走顶部快捷条）",
          'html[data-app="1"] .wkMemSec{display:none}' in html
          and 'class="setSec wkMemSec" id="wkMemSec"' in html
          and all(k in html for k in ('id="wkMemUsed"', 'id="wkMemTotal"', 'id="wkMemPct"',
                                      'id="wkMemBarUsed"', 'id="wkMemBarFree"',
                                      'id="wkMemLegUsed"', 'id="wkMemLegFree"',
                                      'id="wkMemState"', 'id="wkMemFree"')))
    rwk = html[html.find("async function renderWk()"):html.find("async function renderWk()") + 300]
    check("renderWk 不再 if (!APP) return（手机端也能渲染列表）",
          "if (!APP) return;" not in rwk and "r0.51" in rwk)
    check("非 APP 也 wireWk + 页面可见 5 秒刷新",
          "if (!APP) {\n  wireWk();" in html
          and "if (p && p.classList.contains('on')) renderWk();" in html)
    check("一键整理按钮（#wkMemFree）绑定 doFree",
          "const wkFree = $('wkMemFree');" in html and "if (wkFree) wkFree.addEventListener('click', doFree);" in html)
    check("手机端内存块数值随 renderStatus 更新",
          all(k in html for k in ("$('wkMemUsed')", "$('wkMemPct')", "$('wkMemBarUsed')",
                                  "$('wkMemLegFree')")))
    # r0.50 约束保持
    check("r0.50 APP 外壳初始化保持不变",
          "if (APP) {\n  wireWk();\n  renderWk();" in html
          and "renderMemory(); }, 15000)" in html
          and "renderWk();\n  }, 5000);" in html)
    gs = html.find("async function goFullscreen")
    check("APP 仍不自动全屏", "if (APP) return;" in html[gs:gs + 400])

    # ---- C 日志页双端适配 ----
    check("日志页两栏容器（APP grid / 手机 flex 单列）",
          'id="logWrap"' in html and "function renderEvents(list)" in html
          and ".logCard{" in html and ".logHd{" in html and ".logScroll{" in html
          and 'html[data-app="1"] #logWrap{display:grid' in html)
    check("事件结构化行：时间 / 类型标签 / 来源 / 文本（长文本换行）",
          all(k in html for k in ('class="logline ev"', 'class="evk', 'class="evs"',
                                  'class="evt"', "white-space:normal;word-break:break-word")))
    check("日志页最多 30 条 + 条数计数 + recent=30",
          "EVENT_RAW = EVENT_RAW.slice(0, 30);" in html
          and "/api/events?recent=30" in html and "T('ev_count', {n: EVENT_RAW.length})" in html)
    check("用量结构化行（label / 金额 / 说明 / 未计价）",
          all(k in html for k in ('class="urow"', 'class="ul"', 'class="uc"',
                                  'class="ud"', 'class="uun"')))
    check("桌面 APP 日志页两栏占满 + 字号",
          'html[data-app="1"] #logWrap{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(0,1fr)' in html)

    # ---- D 内存整理 Wise 风格动画弹窗 ----
    check("内存整理弹窗 DOM：圆环 SVG / 百分比 / 结果区 / 关闭",
          all(k in html for k in ('id="memModal"', 'class="mmCard"', 'class="mmRing" id="mmRing"',
                                  'class="mmArc" id="mmArc"', 'stroke-dasharray:339.3',
                                  'id="mmPct"', 'id="mmRes"', 'id="mmBig"', 'id="mmBarUsed"',
                                  'id="mmBarAvail"', 'id="mmUsedTxt"', 'id="mmAvailTxt"',
                                  'id="mmDetail"', 'id="mmNote"', 'id="mmClose"')))
    check("弹窗动画：扫描态旋转 + 进度圆环推进 + 完成态",
          "@keyframes mmSpin" in html and "function mmSetProgress(pct)" in html
          and "339.3 * (1 - v / 100)" in html
          and "classList.add('scan')" in html and "classList.add('done')" in html)
    check("弹窗结果：已整理 MB / 前后已用可用 / 明细 / 备注 / 失败文案",
          all(k in html for k in ("function mmShowResult(j, deep)", "mm_freed_mb", "mm_used",
                                  "mm_avail", "mm_detail", "mm_note", "mm_fail", "mm_deep_fail")))
    check("memTidyModal 封装：请求与动画并行、最短 1400ms、忙碌防重入",
          "function memTidyModal(run, deep)" in html and "MEM_TIDY_BUSY" in html
          and "1400" in html and "setInterval" in html)
    check("一键整理/深度释放都走弹窗，且仍立即 renderMemory + tick()（r0.46 约束）",
          "const j = await memTidyModal(() => postMem('/api/memory/free', 15000), false);" in html
          and "const j = await memTidyModal(() => postMem('/api/memory/deep', 45000), true);" in html
          and html.count("tick();  // r0.46") == 2
          and "j.delta_mb" in html and "used: b.in_use_gb" in html)
    check("弹窗关闭：完成按钮/遮罩/Esc（仅结果态可关）",
          "if (!m.classList.contains('res')) return;" in html
          and "e.key === 'Escape'" in html)

    # ---- i18n ----
    sys.path.insert(0, DASH)
    import i18n
    parity = i18n.check_parity()
    check("i18n parity 四项空", not any(parity.values()), str(parity))
    zh_assets = json.loads(text(UI_ZH))
    en_assets = json.loads(text(UI_EN))
    check("资产表与 i18n.py 全量一致",
          zh_assets == i18n.UI_ZH and en_assets == i18n.UI_EN,
          "zh=%d/%d en=%d/%d" % (len(zh_assets), len(i18n.UI_ZH),
                                 len(en_assets), len(i18n.UI_EN)))
    missing = [k for k in NEW_KEYS if k not in i18n.UI_ZH or k not in i18n.UI_EN
               or k not in zh_assets or k not in en_assets]
    check("r0.51 新键 %d 个双语齐全" % len(NEW_KEYS), not missing, str(missing))
    check("中文键无英文占位混入（抽查 mm_title/mem_page_title/launch_edit）",
          i18n.UI_ZH["mm_title"] == "内存整理" and i18n.UI_ZH["mem_page_title"] == "内存"
          and i18n.UI_ZH["launch_edit"] == "编辑"
          and i18n.UI_EN["launch_edit"] == "Edit"
          and "Memory" in i18n.UI_EN["mem_page_title"])
    check("前端新文案走 data-i18n / T()（无硬编码中文按钮）",
          'data-i18n="launch_edit"' in html and "T('app_add_bad_url')" in html
          and "T('mm_working')" in html and "T('app_removed')" in html)

    if not os.path.isfile(EXE):
        check("release exe 存在（先 cargo build --release）", False, EXE)
    else:
        run_isolated()
    zip_checks()

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
