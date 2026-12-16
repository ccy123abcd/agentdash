# -*- coding: utf-8 -*-
"""Rust r0.14 闸门：WorkBuddy 语音提示钩子全链路（状态 / 接入 / 断开 / 通知子命令）。

事故来源：用户双击 r0.13 后「语音没了」。查证结果：
  · 手机 TTS 链路本身正常（直接 POST /api/events 能播报）；
  · 但 Rust 没有事件源：/api/workbuddy/hook 写死 {workbuddy_installed:false,ready:false}，
    没有 install/uninstall 接口，exe 也不能当通知脚本；WorkBuddy settings.json 里的钩子
    还指向已停掉的 Python（workbuddy_notify.py 读 .port / 回落 8865，Rust 在 18865）。
本版把 Python 的 workbuddy_hook.py + workbuddy_notify.py 平移到 Rust 同一个 exe：
  · `agentdash-rust.exe --hook-notify --port N` 从 stdin 读事件、POST 本机 /api/events；
  · GET /api/workbuddy/hook 真实状态；POST .../install|uninstall 读写 settings.json。

本闸门：
  · 静态锁住接线（模块、CLI 分支、API 路由、MARKER / 旧版认领 / 原子写 / 备份 / 只打 127.0.0.1）；
  · 隔离端口 + 隔离 WORKBUDDY_HOME + 隔离 apps.json/events 起 Rust；
  · 预置 SessionStart + 旧 Python 钩子，验 install 只替换自己的条目、保留别人的、备份、幂等；
  · 真跑 exe --hook-notify 喂 Stop/PermissionRequest/Notification/stop_hook_active/坏 JSON/静音开关，
    验事件流真的出现 WORKBUDDY done/approval 且 speak_text 正确；
  · 验 uninstall 清干净且保留 SessionStart；错误 token 403；Python 三端口不变；隐私零命中。
"""
import json
import os
import re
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
EXE = os.path.join(RUST, "target", "release", "agentdash-rust.exe")
PYTHON = os.path.join(ROOT, "runtime", "python", "python.exe")
HTTP_PORT = 20005
DISCOVER_PORT = 20006
FAKE_TOKEN = "gate-r014-token"
PY_PORTS = (8865, 8868, 8869)
passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def port_open(port):
    s = socket.socket()
    s.settimeout(0.3)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except Exception:
        return False
    finally:
        s.close()


def http(path, token=FAKE_TOKEN, method="GET", body=None):
    data = None
    headers = {"X-Token": token}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (HTTP_PORT, path),
        headers=headers, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def wait_until(fn, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def events_list():
    st, body = http("/api/events?recent=20")
    if st != 200:
        return []
    try:
        return json.loads(body).get("events", [])
    except Exception:
        return []


def run_hook(args, stdin_text, env):
    return subprocess.run(
        [EXE, "--hook-notify"] + args, input=stdin_text.encode("utf-8"),
        cwd=RUST, env=env, capture_output=True, timeout=15)


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.14 WorkBuddy 语音钩子闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.14", bool(m) and int(m.group(1)) >= 14, ver)

    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    main_rs = open(os.path.join(RUST, "src", "main.rs"), encoding="utf-8").read()
    wb_path = os.path.join(RUST, "src", "workbuddy_hook.rs")
    chk("workbuddy_hook.rs 存在", os.path.isfile(wb_path))
    wb = open(wb_path, encoding="utf-8").read()

    chk("main.rs 注册 workbuddy_hook 模块", "mod workbuddy_hook;" in main_rs)
    chk("main.rs 最前面处理 --hook-notify",
        "--hook-notify" in main_rs and main_rs.index("--hook-notify") < main_rs.index("--watchdog-loop"))
    chk("api.rs GET /api/workbuddy/hook 接真实 status",
        '"/api/workbuddy/hook" =>' in api and "workbuddy_hook::status_json()" in api)
    chk("api.rs 不再写死 workbuddy 占位",
        '\\"workbuddy_installed\\":false,\\"ready\\":false' not in api)
    chk("api.rs 接 install/uninstall",
        "/api/workbuddy/hook/install" in api and "/api/workbuddy/hook/uninstall" in api)
    chk("模块含 MARKER / 旧版认领 / 三事件",
        all(x in wb for x in ("AgentDash WorkBuddy voice hook (v1.65)",
                              "workbuddy_notify.py", "PermissionRequest",
                              "permission_prompt", "--hook-notify")))
    chk("模块原子写 + 备份 + 只连 127.0.0.1 + X-Token",
        all(x in wb for x in ("tmp-agentdash", "bak-agentdash-", "127.0.0.1", "X-Token", "/api/events")))

    py_before = {p: port_open(p) for p in PY_PORTS}

    with tempfile.TemporaryDirectory(prefix="agentdash-r014-gate-") as tmp:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
            "<!doctype html><body>r014 gate</body>")
        apps_path = os.path.join(dash, "apps.json")
        json.dump({"token": FAKE_TOKEN}, open(apps_path, "w", encoding="utf-8"))
        wb_home = os.path.join(tmp, "wbhome")
        os.makedirs(wb_home, exist_ok=True)
        settings_path = os.path.join(wb_home, "settings.json")
        original_settings = {
            "other": {"x": 1},
            "hooks": {
                "SessionStart": [{"hooks": [{
                    "type": "command", "command": "echo keep-me", "timeout": 10}]}],
                "Stop": [{"hooks": [{
                    "type": "command",
                    "command": "\"C:/old/pythonw.exe\" \"C:/old/workbuddy_notify.py\"",
                    "description": "old v1.64 entry", "timeout": 10}]}],
            },
        }
        json.dump(original_settings, open(settings_path, "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)

        env = dict(os.environ)
        env.update({
            "AGENTDASH_RUST_PORT": str(HTTP_PORT),
            "AGENTDASH_DASHBOARD_DIR": dash,
            "AGENTDASH_RUST_CONFIG_PATH": apps_path,
            "AGENTDASH_RUST_DISCOVER_PORT": str(DISCOVER_PORT),
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_NO_WATCHDOG": "1",
            "AGENTDASH_RUST_SINK": "off",
            "AGENTDASH_RUST_BRIDGE": "0",
            "WORKBUDDY_HOME": wb_home,
        })
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE], cwd=RUST, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200))

            st, body = http("/api/workbuddy/hook")
            chk("GET /api/workbuddy/hook 返回 200", st == 200, body[:120])
            s0 = json.loads(body) if st == 200 else {}
            chk("初始状态：workbuddy_installed=true 且 ready=false",
                s0.get("workbuddy_installed") is True and s0.get("ready") is False,
                repr({k: s0.get(k) for k in ("workbuddy_installed", "ready", "hook_written")}))
            cmd = s0.get("command") or ""
            chk("command 指向本 exe 的 --hook-notify 且端口跟随",
                "agentdash-rust.exe" in cmd and "--hook-notify" in cmd
                and ("--port %d" % HTTP_PORT) in cmd and "\\" not in cmd,
                cmd)
            st, _ = http("/api/workbuddy/hook", token="wrong-token")
            chk("错误 token 403", st == 403, str(st))

            st, body = http("/api/workbuddy/hook/install", method="POST", body={})
            chk("POST install 返回 200", st == 200, body[:200])
            r = json.loads(body) if st == 200 else {}
            chk("install ok=true 且带 status.ready=true",
                r.get("ok") is True and (r.get("status") or {}).get("ready") is True,
                repr(r.get("error")))
            chk("install 返回备份名", bool(r.get("backup")), repr(r.get("backup")))
            chk("hook_written 三个事件",
                sorted((r.get("status") or {}).get("hook_written") or []) ==
                ["Notification", "PermissionRequest", "Stop"])
            cfg = json.load(open(settings_path, encoding="utf-8"))
            hooks = cfg.get("hooks") or {}
            chk("SessionStart 别人的钩子原样保留",
                "echo keep-me" in json.dumps(hooks.get("SessionStart"), ensure_ascii=False))
            chk("其他顶层字段保留", (cfg.get("other") or {}).get("x") == 1)
            raw = open(settings_path, encoding="utf-8").read()
            chk("旧 Python 钩子已被认领替换", "workbuddy_notify.py" not in raw)
            chk("写入的是本 exe --hook-notify", raw.count("--hook-notify") == 3
                and "agentdash-rust.exe" in raw, "count=%d" % raw.count("--hook-notify"))
            chk("备份文件真的存在",
                any(n.startswith("settings.json.bak-agentdash-") for n in os.listdir(wb_home)),
                ",".join(sorted(os.listdir(wb_home))))

            st, body = http("/api/workbuddy/hook/install", method="POST", body={})
            cfg2 = json.load(open(settings_path, encoding="utf-8"))
            chk("重复 install 幂等（每事件仍 1 条）",
                st == 200 and len((cfg2.get("hooks") or {}).get("Stop") or []) == 1,
                "stop_groups=%d" % len((cfg2.get("hooks") or {}).get("Stop") or []))

            # ---- 真跑 exe --hook-notify：事件必须进 Rust 事件流 ----
            hook_env = dict(env)
            hook_env.pop("AGENTDASH_RUST_PORT", None)  # 只靠 --port 参数
            p = run_hook(["--port", str(HTTP_PORT)], '{"hook_event_name":"Stop"}', hook_env)
            chk("Stop 钩子 exit 0", p.returncode == 0, p.stderr.decode("utf-8", "replace")[:120])
            evs = events_list()
            done_evs = [e for e in evs if e.get("source") == "WORKBUDDY" and e.get("kind") == "done"]
            chk("Stop 产生 WORKBUDDY done 事件", len(done_evs) == 1, "n=%d" % len(done_evs))
            if done_evs:
                e = done_evs[-1]
                chk("done 事件 speak=true 且 speak_text=任务完成了",
                    e.get("speak") is True and e.get("speak_text") == "任务完成了", repr(e))

            p = run_hook(["--port", str(HTTP_PORT)],
                         '{"hook_event_name":"Stop","stop_hook_active":true}', hook_env)
            chk("stop_hook_active=true 不播报",
                p.returncode == 0 and len([x for x in events_list() if x.get("kind") == "done"]) == 1)

            p = run_hook(["--port", str(HTTP_PORT)],
                         '{"hook_event_name":"PermissionRequest"}', hook_env)
            appr = [x for x in events_list() if x.get("source") == "WORKBUDDY" and x.get("kind") == "approval"]
            chk("PermissionRequest 产生 approval 事件",
                p.returncode == 0 and len(appr) == 1, "n=%d" % len(appr))
            if appr:
                chk("approval speak_text=需要你确认", appr[-1].get("speak_text") == "需要你确认",
                    repr(appr[-1].get("speak_text")))

            p = run_hook(["--port", str(HTTP_PORT)],
                         '{"hook_event_name":"Notification","notification_type":"permission_prompt"}',
                         hook_env)
            appr2 = [x for x in events_list() if x.get("kind") == "approval"]
            chk("Notification permission_prompt 产生 approval",
                p.returncode == 0 and len(appr2) == 2, "n=%d" % len(appr2))

            p = run_hook(["--port", str(HTTP_PORT)],
                         '{"hook_event_name":"Notification","notification_type":"idle_prompt"}',
                         hook_env)
            chk("Notification idle_prompt 保持安静",
                p.returncode == 0 and len([x for x in events_list() if x.get("kind") == "approval"]) == 2)

            p = run_hook(["--port", str(HTTP_PORT)], 'not json at all', hook_env)
            chk("坏 JSON 钩子仍 exit 0 不崩溃", p.returncode == 0)

            p = run_hook(["--port", str(HTTP_PORT), "--selftest"], '', hook_env)
            chk("--selftest 输出 selftest ok",
                p.returncode == 0 and "selftest ok" in p.stdout.decode("utf-8", "replace"),
                p.stdout.decode("utf-8", "replace").strip())

            silent_env = dict(hook_env)
            silent_env["AGENTDASH_WB_NOTIFY"] = "0"
            before_n = len(events_list())
            p = run_hook(["--port", str(HTTP_PORT)], '{"hook_event_name":"Stop"}', silent_env)
            chk("AGENTDASH_WB_NOTIFY=0 静音且 exit 0",
                p.returncode == 0 and len(events_list()) == before_n)

            # ---- uninstall：只删自己的，保留 SessionStart ----
            st, body = http("/api/workbuddy/hook/uninstall", method="POST", body={})
            u = json.loads(body) if st == 200 else {}
            chk("POST uninstall 返回 200 ok=true",
                st == 200 and u.get("ok") is True, body[:160])
            cfg3 = json.load(open(settings_path, encoding="utf-8"))
            hooks3 = cfg3.get("hooks") or {}
            chk("uninstall 后自己的三个事件清干净",
                all(e not in hooks3 for e in ("Stop", "PermissionRequest", "Notification")))
            chk("uninstall 后 SessionStart 仍在",
                "echo keep-me" in json.dumps(hooks3.get("SessionStart"), ensure_ascii=False))
            st, body = http("/api/workbuddy/hook")
            s3 = json.loads(body) if st == 200 else {}
            chk("uninstall 后 status ready=false 且 hook_written=[]",
                s3.get("ready") is False and s3.get("hook_written") == [], repr(s3.get("hook_written")))

            p = subprocess.run([EXE, "--hook-status"], cwd=RUST, env=env,
                               capture_output=True, timeout=15)
            out = p.stdout.decode("utf-8", "replace")
            chk("--hook-status CLI 输出状态 JSON",
                p.returncode == 0 and '"workbuddy_installed":true' in out
                and '"ready":false' in out, out[:120])
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            log.close()
            time.sleep(0.2)

    py_after = {p: port_open(p) for p in PY_PORTS}
    chk("Python 三端口状态未被闸门改变", py_before == py_after,
        "before=%s after=%s" % (py_before, py_after))

    scan_files = [
        wb_path,
        os.path.join(RUST, "src", "api.rs"),
        os.path.join(RUST, "src", "main.rs"),
        os.path.join(RUST, "src", "json.rs"),
        os.path.join(RUST, "VERSION"),
        os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"),
        os.path.join(RUST, "BENCHMARK.md"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run(
        [PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-200:] + scan.stderr[-200:])
    summary()


if __name__ == "__main__":
    main()
