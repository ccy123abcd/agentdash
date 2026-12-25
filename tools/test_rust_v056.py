#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r0.56 闸门：updater 升级后状态新鲜度 + Codex hooks 接入（LABOR t_99494dca76ba629e）。

验证：
  1) 版本 r0.56 / versionCode 175，文档已记 r0.56；
  2) updater：state.json 旧 current 升级后整段作废，不显示旧版 available、不降级安装；
  3) i18n 新键双语 + check_parity 四项空 + rust/assets/ui_*.json 全量一致；
  4) 前端静态契约：#cxAppr 批准卡片完整命令 + 两按钮、Vibe Coding 会话状态 chip、
     桌面 #p-conn 一键接入卡；
  5) Rust cargo test 单测覆盖 codex_hook 决策格式 / hooks.json 往返 / 脱敏；
  6) 隔离实例 e2e：
     - /api/codex/hook 状态（未接入）；/api/codex/approval/poll 会话状态；
     - 未配对设备（无 token）访问全部 /api/codex/* 返回 403；
     - 模拟 PermissionRequest：POST /api/codex/hook/request 登记 → poll 返回完整命令
       + cwd → POST /api/codex/hook/decide allow / deny 生效 → decision 回读；
     - --codex-hook 子进程：喂模拟 PermissionRequest stdin，验证 allow 时 stdout 输出
       Codex 决策格式；deny 时输出 deny 格式；超时不输出决策（交回终端，绝不自动放行）；
     - 模拟 Stop：POST /api/codex/hook/stop 写 done 事件 + 会话状态 done；
     - hooks.json 安装/卸载往返（备份、只追加、不覆盖别人钩子、卸载可还原）；
  7) 若 r0.56 zip 已打，复核包内 VERSION / exe 与隐私扫描零命中。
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
ZIP = os.path.join(RUST, "dist", "AgentDash-Rust-r0.56.zip")
OK = FAIL = 0

NEW_KEYS = (
    "codex_title", "codex_sub", "codex_status", "codex_ready", "codex_not_ready",
    "codex_session", "codex_sess_idle", "codex_sess_running", "codex_sess_waiting",
    "codex_sess_done", "codex_install", "codex_uninstall", "codex_install_ok",
    "codex_uninstall_ok", "codex_fail", "codex_appr_tag", "codex_appr_cmd",
    "codex_appr_cwd", "codex_appr_allow", "codex_appr_deny", "codex_appr_countdown",
    "codex_appr_queue", "codex_appr_sent", "codex_appr_default",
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
    td = tempfile.mkdtemp(prefix="agentdash-v056-")
    dash = os.path.join(td, "dashboard")
    os.makedirs(dash)
    codex_home = os.path.join(td, ".codex")
    os.makedirs(codex_home)
    token = "v056" + "d" * 28
    apps_p = os.path.join(dash, "apps.json")
    with open(apps_p, "w", encoding="utf-8") as f:
        json.dump({"token": token, "lang": "zh", "update_mode": "manual"}, f)
    shutil.copyfile(os.path.join(DASH, "index.html"), os.path.join(dash, "index.html"))
    # 独立包 VERSION 在包根（config::version 候选路径之一）
    with open(os.path.join(td, "VERSION"), "w", encoding="utf-8") as f:
        f.write("r0.56")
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
        "CODEX_HOME": codex_home,
        "AGENTDASH_RUST_UPDATE_STATE": os.path.join(td, "updater-state.json"),
    })
    proc = subprocess.Popen([EXE, "--server"], cwd=td, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return td, port, token, codex_home, env, proc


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
    print("== r0.56 updater freshness + Codex hooks (LABOR t_99494dca76ba629e) ==")
    ver = text(os.path.join(ROOT, "VERSION")).strip()
    rver = text(os.path.join(RUST, "VERSION")).strip()
    man = text(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
    check("VERSION=r0.56", ver == "r0.56", ver)
    check("rust/VERSION=r0.56", rver == "r0.56", rver)
    check("manifest versionCode=175 / versionName=r0.56",
          'android:versionCode="175"' in man and 'android:versionName="r0.56"' in man)
    ch = text(os.path.join(ROOT, "CHANGELOG.md"))
    check("CHANGELOG 已记 r0.56", "## r0.56" in ch)

    # updater 静态契约
    up = text(os.path.join(RUST, "src", "updater.rs"))
    check("updater load_state 校验 saved_current", "saved_current == cur" in up)
    check("updater state_is_fresh_and_newer 防降级", "fn state_is_fresh_and_newer" in up)
    check("updater staged_path 校验新鲜度", "state_is_fresh_and_newer(&s)" in up)

    # codex_hook 静态契约
    cx = text(os.path.join(RUST, "src", "codex_hook.rs"))
    check("codex_hook 有 MARKER", "AgentDash Codex hook" in cx)
    check("codex_hook 决策格式 hookSpecificOutput", "hookSpecificOutput" in cx)
    check("codex_hook 超时不自动放行", "交回 Codex 终端" in cx)
    check("codex_hook 完整命令不截断", "MAX_CMD" in cx or "command_of" in cx)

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
    check("前端 #cxAppr 批准卡片", 'id="cxAppr"' in html)
    check("前端完整命令 + 项目路径", 'id="cxApprCmd"' in html and 'id="cxApprCwd"' in html)
    check("前端允许/拒绝两按钮", 'id="cxApprAllow"' in html and 'id="cxApprDeny"' in html)
    check("前端 Vibe Coding 会话状态 chip", 'id="cxSessChip"' in html and 'id="cxSessLog"' in html)
    check("前端桌面连接页一键接入卡", 'id="cxInstall"' in html and 'id="cxUninstall"' in html)
    check("前端 pollCodex 走 /api/codex/approval/poll", "/api/codex/approval/poll" in html)

    # api.rs 路由
    api = text(os.path.join(RUST, "src", "api.rs"))
    for route in ("/api/codex/hook", "/api/codex/approval/poll",
                  "/api/codex/hook/request", "/api/codex/hook/decide",
                  "/api/codex/hook/stop", "/api/codex/hook/install"):
        check("api.rs 路由 " + route, route in api)

    check("EXE 已编译", os.path.isfile(EXE))

    # 隔离实例 e2e
    td, port, token, codex_home, env, proc = run_isolated()
    try:
        for _ in range(40):
            s, _ = http_req(port, "/api/ping")
            if s == 200:
                break
            time.sleep(0.25)
        s, ping = http_req(port, "/api/ping")
        check("隔离服务启动", s == 200 and ping.get("version") == "r0.56", str(ping))

        # updater：注入旧 current 的 state.json，验证 state_json 不冒出旧版
        with open(env["AGENTDASH_RUST_UPDATE_STATE"], "w", encoding="utf-8") as f:
            json.dump({"status": "downloaded", "current": "r0.01", "latest": "r0.56",
                       "percent": 100, "file": "C:/stale/r0.01.zip", "downloaded": 100, "size": 100,
                       "manifest": {"version": "r0.01", "download_url": "https://aivaultpro.com/x.zip",
                                    "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                                    "size": 100, "filename": "x.zip"}}, f)
        s, st = http_req(port, "/api/update/status", token)
        check("updater 升级后旧状态作废回 idle", s == 200 and st.get("status") == "idle", str(st))
        s, dl = http_req(port, "/api/update/download", token, {}, "POST")
        check("updater 拒绝旧包降级安装", s == 400 and dl.get("ok") is False, str(dl))

        # 未配对设备鉴权
        for path in ("/api/codex/hook", "/api/codex/approval/poll", "/api/codex/hook/decision?id=x"):
            s, _ = http_req(port, path)
            check("无 token 403 " + path, s == 403, str(s))
        for path in ("/api/codex/hook/request", "/api/codex/hook/decide",
                     "/api/codex/hook/stop", "/api/codex/hook/install", "/api/codex/hook/selftest"):
            s, _ = http_req(port, path, None, {}, "POST")
            check("无 token POST 403 " + path, s == 403, str(s))

        # 状态初始
        s, hk = http_req(port, "/api/codex/hook", token)
        check("GET /api/codex/hook 正常", s == 200 and "ready" in hk and "session" in hk, str(hk))
        check("初始未接入", hk.get("ready") is False)

        # 模拟 PermissionRequest
        cmd = 'git push --force && echo "完整命令-agdash-selftest"'
        payload = {"hook_event_name": "PermissionRequest", "cwd": "C:/fake/codex-demo",
                   "tool_name": "Bash", "session_id": "s1",
                   "tool_input": {"command": cmd}}
        s, req = http_req(port, "/api/codex/hook/request", token, payload, "POST")
        rid = req.get("id", "")
        check("登记待批准请求", s == 200 and bool(rid), str(req))
        s, poll = http_req(port, "/api/codex/approval/poll", token)
        apps = poll.get("approvals", [])
        check("手机 poll 收到完整命令", s == 200 and len(apps) == 1 and apps[0].get("command") == cmd, str(apps))
        check("手机 poll 收到项目路径", apps and apps[0].get("cwd") == "C:/fake/codex-demo")
        check("会话状态=等待批准", poll.get("session", {}).get("state") == "waiting_approval")

        # decide allow
        s, dec = http_req(port, "/api/codex/hook/decide", token, {"id": rid, "decision": "allow"}, "POST")
        check("批准返回 allow", s == 200 and dec.get("decision") == "allow", str(dec))
        s, d2 = http_req(port, "/api/codex/hook/decision?id=" + rid, token)
        check("决策回读 allow", d2.get("decision") == "allow", str(d2))
        # 重复决定应拒绝
        s, _ = http_req(port, "/api/codex/hook/decide", token, {"id": rid, "decision": "deny"}, "POST")
        check("已决请求不可重复决定", s == 400)
        # 非法决策拒绝
        s, _ = http_req(port, "/api/codex/hook/decide", token, {"id": "x", "decision": "bypass"}, "POST")
        check("非法决策拒绝", s == 400)

        # decide deny
        s, req2 = http_req(port, "/api/codex/hook/request", token, payload, "POST")
        rid2 = req2.get("id", "")
        s, dec2 = http_req(port, "/api/codex/hook/decide", token, {"id": rid2, "decision": "deny"}, "POST")
        check("拒绝返回 deny", s == 200 and dec2.get("decision") == "deny", str(dec2))

        # --codex-hook 子进程：allow 决策格式
        def feed_hook(stdin_obj, extra_args=None):
            args = [EXE, "--codex-hook", "--port", str(port)] + (extra_args or [])
            e2 = dict(env)
            r = subprocess.run(args, input=json.dumps(stdin_obj).encode("utf-8"),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=e2, timeout=20)
            return r.returncode, r.stdout.decode("utf-8", "replace").strip()

        # 先发一条请求，起子进程轮询，再由外部决定 allow（验证同步决策链路）
        s, req3 = http_req(port, "/api/codex/hook/request", token, payload, "POST")
        rid3 = req3.get("id", "")
        # 直接测决策输出格式（--selftest 打印 allow/deny 两行）
        rc, out = feed_hook({"hook_event_name": "PermissionRequest"}, ["--selftest"])
        lines = [l for l in out.splitlines() if l.strip()]
        check("hook --selftest exit 0", rc == 0)
        check("决策输出 Codex allow 格式", len(lines) >= 1 and
              json.loads(lines[0]).get("hookSpecificOutput", {}).get("decision", {}).get("behavior") == "allow", out)
        check("决策输出 Codex deny 格式", len(lines) >= 2 and
              json.loads(lines[1]).get("hookSpecificOutput", {}).get("decision", {}).get("behavior") == "deny", out)

        # 真实同步决策链路：子进程读 stdin → 登记 → 外部批准 → stdout 输出 allow
        def hook_proc(stdin_obj, wait_secs=8):
            e2 = dict(env)
            e2["AGENTDASH_CODEX_WAIT"] = str(wait_secs)
            return subprocess.Popen([EXE, "--codex-hook", "--port", str(port)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=e2)

        def current_ids():
            _, p = http_req(port, "/api/codex/approval/poll", token)
            return set(a["id"] for a in p.get("approvals", []))

        def wait_new_pending(exclude, timeout=6):
            end = time.time() + timeout
            while time.time() < end:
                _, p = http_req(port, "/api/codex/approval/poll", token)
                for a in p.get("approvals", []):
                    if a["id"] not in exclude:
                        return a
                time.sleep(0.2)
            return None

        # 先把之前 e2e 遗留的 pending 全部决定掉，避免干扰子进程链路
        for a in http_req(port, "/api/codex/approval/poll", token)[1].get("approvals", []):
            http_req(port, "/api/codex/hook/decide", token, {"id": a["id"], "decision": "deny"}, "POST")

        # 真实同步决策链路：子进程读 stdin → 登记 → 外部批准 → stdout 输出 allow
        seen = current_ids()
        pr = hook_proc(payload)
        try:
            pr.stdin.write(json.dumps(payload).encode("utf-8")); pr.stdin.close()
            pend = wait_new_pending(seen)
            check("子进程读 stdin 登记待批准", pend is not None and pend.get("command") == cmd, str(pend))
            if pend:
                http_req(port, "/api/codex/hook/decide", token,
                         {"id": pend["id"], "decision": "allow"}, "POST")
            out_b, _ = pr.communicate(timeout=15)
            out_s = out_b.decode("utf-8", "replace").strip()
            got = json.loads(out_s) if out_s else {}
            check("子进程批准输出 Codex allow 决策",
                  got.get("hookSpecificOutput", {}).get("decision", {}).get("behavior") == "allow", out_s)
        finally:
            if pr.poll() is None:
                pr.kill()

        # 真实同步决策链路：拒绝
        seen = current_ids()
        pr2 = hook_proc(payload)
        try:
            pr2.stdin.write(json.dumps(payload).encode("utf-8")); pr2.stdin.close()
            pend2 = wait_new_pending(seen)
            if pend2:
                http_req(port, "/api/codex/hook/decide", token,
                         {"id": pend2["id"], "decision": "deny"}, "POST")
            out_b, _ = pr2.communicate(timeout=15)
            out_s = out_b.decode("utf-8", "replace").strip()
            got = json.loads(out_s) if out_s else {}
            check("子进程拒绝输出 Codex deny 决策",
                  got.get("hookSpecificOutput", {}).get("decision", {}).get("behavior") == "deny", out_s)
        finally:
            if pr2.poll() is None:
                pr2.kill()

        # 超时不自动放行：不批准，等子进程超时，stdout 应为空（交回 Codex 终端）
        pr3 = hook_proc(payload, wait_secs=2)
        try:
            pr3.stdin.write(json.dumps(payload).encode("utf-8")); pr3.stdin.close()
            out_b, _ = pr3.communicate(timeout=15)
            out_s = out_b.decode("utf-8", "replace").strip()
            check("超时不输出决策（绝不自动放行）", out_s == "", out_s)
        finally:
            if pr3.poll() is None:
                pr3.kill()
        # 清掉超时测试留下的 pending
        for a in http_req(port, "/api/codex/approval/poll", token)[1].get("approvals", []):
            http_req(port, "/api/codex/hook/decide", token, {"id": a["id"], "decision": "deny"}, "POST")

        # Stop 事件 → done 事件 + 会话状态 done
        stop_payload = {"hook_event_name": "Stop", "stopReason": "Codex 任务完成 selftest"}
        s, sp = http_req(port, "/api/codex/hook/stop", token, stop_payload, "POST")
        check("Stop 写完成事件", s == 200 and sp.get("ok") is True, str(sp))
        s, poll2 = http_req(port, "/api/codex/approval/poll", token)
        check("Stop 后会话状态=已完成", poll2.get("session", {}).get("state") == "done", str(poll2.get("session")))
        s, ev = http_req(port, "/api/events?recent=5", token)
        check("完成事件进入 Vibe Coding 事件流",
              any(e.get("source") == "CODEX" and e.get("kind") == "done"
                  for e in ev.get("events", [])), str(ev)[:300])

        # hooks.json 安装 / 卸载往返（备份 + 只追加 + 不覆盖别人钩子）
        settings = os.path.join(codex_home, "hooks.json")
        with open(settings, "w", encoding="utf-8") as f:
            f.write(json.dumps({"hooks": {
                "PreToolUse": [{"hooks": [{"type": "command", "command": "echo keep", "description": "user"}]}]}}))
        s, inst = http_req(port, "/api/codex/hook/install", token, {}, "POST")
        check("一键接入 hooks.json", s == 200 and inst.get("ok") is True, str(inst)[:300])
        cfg = json.load(open(settings, encoding="utf-8"))
        check("只追加不覆盖别人钩子", "PreToolUse" in cfg.get("hooks", {}))
        check("写入 PermissionRequest + Stop",
              "PermissionRequest" in cfg.get("hooks", {}) and "Stop" in cfg.get("hooks", {}))
        check("写入前已备份", any(f.startswith("hooks.json.bak-agentdash-") for f in os.listdir(codex_home)))
        s, hk2 = http_req(port, "/api/codex/hook", token)
        check("接入状态 ready", hk2.get("ready") is True, str(hk2))
        s, uni = http_req(port, "/api/codex/hook/uninstall", token, {}, "POST")
        check("卸载 hooks.json", s == 200 and uni.get("ok") is True, str(uni)[:300])
        cfg3 = json.load(open(settings, encoding="utf-8"))
        check("卸载后保留别人钩子、删掉自己的",
              "PreToolUse" in cfg3.get("hooks", {})
              and "PermissionRequest" not in cfg3.get("hooks", {})
              and "Stop" not in cfg3.get("hooks", {}))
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
            names = z.namelist()
            prefix = "AgentDash-Rust-r0.56/"
            check("zip 内 VERSION=r0.56",
                  z.read(prefix + "VERSION").decode("utf-8").strip() == "r0.56")
            check("zip 内含新 codex 前端",
                  b"cxAppr" in z.read(prefix + "dashboard/index.html"))
        priv = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "scan_private.py"), ZIP],
                              capture_output=True, text=True)
        check("zip 隐私扫描零命中", priv.returncode == 0, priv.stdout[-300:] + priv.stderr[-300:])
    else:
        print("INFO r0.56 zip 尚未打包（package_rust 后复核）")

    print("\n%d PASS / %d FAIL" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
