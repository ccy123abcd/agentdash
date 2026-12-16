# -*- coding: utf-8 -*-
"""Rust r0.15 闸门：HERMES 通知钩子全链路（状态 / 接入 / 断开 / 通知子命令）。

背景：Python 版有 dashboard/hermes_hook.py + hermes_notify.py（v1.36），Rust 版一直是占位
`/api/hermes/hook -> {"ready":false}`，没有 install/uninstall，exe 也不能当 HERMES 通知程序。
本版把这两块平移到 Rust 同一个 exe：
  · `agentdash-rust.exe --hermes-notify --port N`：HERMES 以子进程调用，stdin 读
    pre_approval_request / post_llm_call，脱敏后 POST 本机 /api/events；
  · GET /api/hermes/hook 真实状态；POST .../install|uninstall 读写
    <HERMES>/config.yaml（带 marker，先备份、自检失败回滚）、
    <HERMES>/shell-hooks-allowlist.json、<HERMES>/agent-hooks/agentdash-notify.json。

本闸门：
  · 静态锁住接线（模块、CLI 分支、API 路由、MARKER / 老 Python 认领 / 备份 / 只打 127.0.0.1）；
  · 隔离端口 + 隔离 HERMES_HOME + 隔离 apps.json/events 起 Rust；
  · 验 install 写 config.yaml / 旁挂 json / 白名单，保留原有配置，备份存在，重复 install 幂等；
  · 真跑 exe --hermes-notify 喂审批/完成/coalesced/tool_input/平台过滤/空产出/静音开关/
    脱敏/坏 JSON/--selftest/--print-config，验事件流出现 HERMES approval/done 且文案正确；
  · 验 uninstall 清干净；验 config.yaml 已有别人的 hooks: 时拒绝写入（code 3）；
  · Python 三端口不变；改动文件隐私零命中。
"""
import json
import os
import re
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
HTTP_PORT = 20015
DISCOVER_PORT = 20016
FAKE_TOKEN = "gate-r015-token"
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
    st, body = http("/api/events?recent=30")
    if st != 200:
        return []
    try:
        return json.loads(body).get("events", [])
    except Exception:
        return []


def hermes_events():
    return [e for e in events_list() if e.get("source") == "HERMES"]


def run_notify(args, stdin_text, env):
    return subprocess.run(
        [EXE, "--hermes-notify"] + args, input=stdin_text.encode("utf-8"),
        cwd=RUST, env=env, capture_output=True, timeout=15)


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def main():
    print("=== Rust r0.15 HERMES 通知钩子闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.15", bool(m) and int(m.group(1)) >= 15, ver)

    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    main_rs = open(os.path.join(RUST, "src", "main.rs"), encoding="utf-8").read()
    hm_path = os.path.join(RUST, "src", "hermes_hook.rs")
    chk("hermes_hook.rs 存在", os.path.isfile(hm_path))
    hm = open(hm_path, encoding="utf-8").read()

    chk("main.rs 注册 hermes_hook 模块", "mod hermes_hook;" in main_rs)
    chk("main.rs 最前面处理 --hermes-notify",
        "--hermes-notify" in main_rs and main_rs.index("--hermes-notify") < main_rs.index("--watchdog-loop"))
    chk("api.rs GET /api/hermes/hook 接真实 status",
        '"/api/hermes/hook" =>' in api and "hermes_hook::status_json()" in api)
    chk("api.rs 不再写死 hermes 占位",
        '"/api/hermes/hook" => Response::json(200, "{\\"ready\\":false}")' not in api)
    chk("api.rs 接 hermes install/uninstall",
        "/api/hermes/hook/install" in api and "/api/hermes/hook/uninstall" in api)
    chk("模块含 MARKER / 两事件 / 白名单 / 通知子命令",
        all(x in hm for x in ("# --- AgentDash 通知钩子", "pre_approval_request", "post_llm_call",
                              "shell-hooks-allowlist.json", "config.yaml", "--hermes-notify",
                              "agentdash-notify.py")))
    wb = open(os.path.join(RUST, "src", "workbuddy_hook.rs"), encoding="utf-8").read()
    chk("模块备份 + 复用只连 127.0.0.1 的 POST 助手",
        all(x in hm for x in ("bak-agentdash-", "post_event_any"))
        and all(x in wb for x in ("127.0.0.1", "X-Token", "/api/events")))

    py_before = {p: port_open(p) for p in PY_PORTS}

    with tempfile.TemporaryDirectory(prefix="agentdash-r015-gate-") as tmp:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
            "<!doctype html><body>r015 gate</body>")
        apps_path = os.path.join(dash, "apps.json")
        json.dump({"token": FAKE_TOKEN, "lang": "zh"}, open(apps_path, "w", encoding="utf-8"))
        hermes_home = os.path.join(tmp, "hermes")
        os.makedirs(hermes_home, exist_ok=True)
        config_path = os.path.join(hermes_home, "config.yaml")
        original_cfg = "model: foo\nvoice:\n  mode: chained\n"
        open(config_path, "w", encoding="utf-8").write(original_cfg)
        allow_path = os.path.join(hermes_home, "shell-hooks-allowlist.json")
        hooks_dir = os.path.join(hermes_home, "agent-hooks")
        side_path = os.path.join(hooks_dir, "agentdash-notify.json")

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
            "HERMES_HOME": hermes_home,
        })
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE], cwd=RUST, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200))

            st, body = http("/api/hermes/hook")
            chk("GET /api/hermes/hook 返回 200", st == 200, body[:160])
            s0 = json.loads(body) if st == 200 else {}
            chk("初始状态：hermes_installed=true / ready=false / hook_written=false",
                s0.get("ok") is True and s0.get("hermes_installed") is True
                and s0.get("ready") is False and s0.get("hook_written") is False
                and s0.get("script_installed") is False,
                repr({k: s0.get(k) for k in ("hermes_installed", "ready", "hook_written", "script_installed")}))
            chk("events 为两个 HERMES 钩子事件",
                s0.get("events") == ["pre_approval_request", "post_llm_call"], repr(s0.get("events")))
            chk("初始 allowed 均为 false",
                (s0.get("allowed") or {}).get("pre_approval_request") is False
                and (s0.get("allowed") or {}).get("post_llm_call") is False)
            st, _ = http("/api/hermes/hook", token="wrong-token")
            chk("错误 token 403", st == 403, str(st))

            # ---- install ----
            st, body = http("/api/hermes/hook/install", method="POST", body={})
            chk("POST install 返回 200", st == 200, body[:200])
            r = json.loads(body) if st == 200 else {}
            chk("install ok=true 且 status.ready=true",
                r.get("ok") is True and (r.get("status") or {}).get("ready") is True,
                repr(r.get("error")))
            chk("install 返回备份名", bool(r.get("backup")), repr(r.get("backup")))
            chk("status: hook_written=true / allowed 均 true / script_installed=true",
                (r.get("status") or {}).get("hook_written") is True
                and all(((r.get("status") or {}).get("allowed") or {}).values())
                and (r.get("status") or {}).get("script_installed") is True)
            cfg = open(config_path, encoding="utf-8").read()
            chk("config.yaml 追加了 marker + hooks 段", "# --- AgentDash" in cfg and "\nhooks:\n" in cfg)
            chk("原有配置保留（model / voice）", "model: foo" in cfg and "voice:" in cfg)
            cmd_line = [ln.strip() for ln in cfg.splitlines() if "command:" in ln]
            chk("两条命令都指向本 exe --hermes-notify 且端口跟随",
                len(cmd_line) == 2
                and all("agentdash-rust.exe" in ln and "--hermes-notify" in ln
                        and ("--port %d" % HTTP_PORT) in ln and "\\" not in ln for ln in cmd_line),
                " | ".join(cmd_line)[:200])
            chk("备份文件真的存在",
                any(n.startswith("config.yaml.bak-agentdash-") for n in os.listdir(hermes_home)),
                ",".join(sorted(os.listdir(hermes_home)))[:200])
            chk("旁挂 json 写入 agent-hooks 且只含看板目录",
                os.path.isfile(side_path)
                and os.path.normcase(os.path.normpath(
                    json.load(open(side_path, encoding="utf-8")).get("dashboard_dir", "")))
                == os.path.normcase(os.path.normpath(dash))
                and FAKE_TOKEN not in open(side_path, encoding="utf-8").read())
            al = json.load(open(allow_path, encoding="utf-8"))
            appr = al.get("approvals") or []
            chk("白名单登记两条 (event, command)",
                len(appr) == 2
                and sorted(x.get("event") for x in appr) == ["post_llm_call", "pre_approval_request"]
                and all("--hermes-notify" in x.get("command", "") for x in appr))
            chk("白名单条目带 ISO 时间戳",
                all(ISO_RE.match(x.get("approved_at", "")) and
                    ISO_RE.match(x.get("script_mtime_at_approval", "")) for x in appr),
                repr([(x.get("approved_at"), x.get("script_mtime_at_approval")) for x in appr]))

            # 幂等
            st, body = http("/api/hermes/hook/install", method="POST", body={})
            cfg2 = open(config_path, encoding="utf-8").read()
            al2 = json.load(open(allow_path, encoding="utf-8"))
            chk("重复 install 幂等（marker 1 次 / 白名单仍 2 条）",
                st == 200 and cfg2.count("# --- AgentDash") == 1
                and len(al2.get("approvals") or []) == 2,
                "marker=%d appr=%d" % (cfg2.count("# --- AgentDash"), len(al2.get("approvals") or [])))

            # ---- 真跑 exe --hermes-notify ----
            hook_env = dict(env)
            hook_env.pop("AGENTDASH_RUST_PORT", None)  # 只靠 --port 参数

            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"pre_approval_request","extra":{"command":"rm -rf /tmp/x","description":"清理临时文件"}}',
                           hook_env)
            evs = hermes_events()
            chk("审批钩子 exit 0 且产生 HERMES approval 事件",
                p.returncode == 0 and len(evs) == 1 and evs[0].get("kind") == "approval",
                "n=%d" % len(evs))
            if evs:
                e = evs[-1]
                chk("approval 文案含待确认与说明、speak_text=需要你确认",
                    e.get("text") == "待确认：rm -rf /tmp/x（请在电脑上确认） 清理临时文件"
                    and e.get("speak") is True and e.get("speak_text") == "需要你确认",
                    repr(e))

            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"pre_approval_request","extra":{"coalesced":true,"command":"rm -rf /tmp/x"}}',
                           hook_env)
            chk("coalesced=true 不重复弹卡",
                p.returncode == 0 and len(hermes_events()) == 1)

            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"pre_approval_request","tool_input":{"command":"echo hi"}}',
                           hook_env)
            evs = hermes_events()
            chk("tool_input.command 兜底生效",
                p.returncode == 0 and len(evs) == 2 and "echo hi" in evs[-1].get("text", ""),
                evs[-1].get("text", "") if evs else "")

            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"post_llm_call","extra":{"assistant_response":"好了","user_message":"帮我检查磁盘空间"}}',
                           hook_env)
            evs = hermes_events()
            done_evs = [e for e in evs if e.get("kind") == "done"]
            chk("完成钩子产生 HERMES done 事件",
                p.returncode == 0 and len(done_evs) == 1, "n=%d" % len(done_evs))
            if done_evs:
                chk("done 文案=已完成：<user_message> 且 speak_text=任务完成了",
                    done_evs[-1].get("text") == "已完成：帮我检查磁盘空间"
                    and done_evs[-1].get("speak") is True
                    and done_evs[-1].get("speak_text") == "任务完成了", repr(done_evs[-1]))

            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"post_llm_call","extra":{"assistant_response":"好了","user_message":"内部轮次","platform":"cron"}}',
                           hook_env)
            chk("platform=cron 的内部轮次不报完成",
                p.returncode == 0 and len([e for e in hermes_events() if e.get("kind") == "done"]) == 1)

            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"post_llm_call","extra":{"assistant_response":"  ","user_message":"空产出"}}',
                           hook_env)
            chk("没有 assistant_response 的轮次不报完成",
                p.returncode == 0 and len([e for e in hermes_events() if e.get("kind") == "done"]) == 1)

            off_env = dict(hook_env)
            off_env["AGENTDASH_NOTIFY_DONE"] = "0"
            before_n = len(hermes_events())
            p = run_notify(["--port", str(HTTP_PORT)],
                           '{"hook_event_name":"post_llm_call","extra":{"assistant_response":"好了","user_message":"静音"}}',
                           off_env)
            chk("AGENTDASH_NOTIFY_DONE=0 只关完成通知",
                p.returncode == 0 and len(hermes_events()) == before_n)

            fake_tok = "abcdefgh" + "12345678"
            fake_sk = "sk-" + fake_tok
            payload = json.dumps({"hook_event_name": "pre_approval_request",
                                  "extra": {"command": "echo token=%s %s" % (fake_tok, fake_sk)}})
            p = run_notify(["--port", str(HTTP_PORT)], payload, hook_env)
            evs = hermes_events()
            txt = evs[-1].get("text", "") if evs else ""
            chk("命令先脱敏（token=/sk- 不落事件流）",
                p.returncode == 0 and "token=***" in txt and "sk-***" in txt
                and fake_tok not in txt, txt)

            before_n = len(hermes_events())
            p = run_notify(["--port", str(HTTP_PORT)], 'not json at all', hook_env)
            chk("坏 JSON 仍 exit 0 且不发事件",
                p.returncode == 0 and len(hermes_events()) == before_n)

            p = run_notify(["--port", str(HTTP_PORT), "--selftest", "approval"], '', hook_env)
            out = p.stdout.decode("utf-8", "replace")
            evs = hermes_events()
            chk("--selftest approval 输出 ok 且产生审批事件",
                p.returncode == 0 and "selftest approval: ok" in out
                and evs[-1].get("kind") == "approval"
                and evs[-1].get("text", "").startswith("待确认：rm -rf C:/Users/Public/hermes/cache/scratch"),
                out.strip() + " | " + evs[-1].get("text", "") if evs else out.strip())

            p = run_notify(["--port", str(HTTP_PORT), "--selftest", "done"], '', hook_env)
            out = p.stdout.decode("utf-8", "replace")
            evs = hermes_events()
            chk("--selftest done 输出 ok 且产生完成事件",
                p.returncode == 0 and "selftest done: ok" in out
                and evs[-1].get("kind") == "done"
                and evs[-1].get("text") == "已完成：磁盘空间检查（自检样例）",
                out.strip() + " | " + evs[-1].get("text", "") if evs else out.strip())

            p = run_notify(["--port", str(HTTP_PORT), "--print-config"], '', hook_env)
            out = p.stdout.decode("utf-8", "replace")
            chk("--print-config 输出看板目录/端口/token 状态/语言",
                p.returncode == 0 and ("dashboard_dir=" + dash) in out
                and ("port=%d" % HTTP_PORT) in out and "token=<set>" in out
                and "lang=zh" in out and "done_notify=" in out, out.replace("\n", " | ")[:240])

            # ---- uninstall ----
            st, body = http("/api/hermes/hook/uninstall", method="POST", body={})
            u = json.loads(body) if st == 200 else {}
            chk("POST uninstall 返回 200 ok=true",
                st == 200 and u.get("ok") is True, body[:160])
            cfg3 = open(config_path, encoding="utf-8").read()
            chk("uninstall 后 config.yaml 无 marker/hooks 段且原有配置保留",
                "# --- AgentDash" not in cfg3 and "hooks:" not in cfg3
                and "model: foo" in cfg3 and "voice:" in cfg3)
            al3 = json.load(open(allow_path, encoding="utf-8"))
            chk("uninstall 后白名单清空", al3.get("approvals") == [], repr(al3.get("approvals")))
            chk("uninstall 后旁挂 json 已删除", not os.path.exists(side_path))
            st, body = http("/api/hermes/hook")
            s3 = json.loads(body) if st == 200 else {}
            chk("uninstall 后 status ready=false / hook_written=false / script_installed=false",
                s3.get("ready") is False and s3.get("hook_written") is False
                and s3.get("script_installed") is False, repr(s3))

            # ---- 冲突：config.yaml 已有别人的顶层 hooks: ----
            conflict = "model: foo\nhooks:\n  foo:\n    - command: echo hi\n"
            open(config_path, "w", encoding="utf-8").write(conflict)
            st, body = http("/api/hermes/hook/install", method="POST", body={})
            rc = json.loads(body) if body.startswith("{") else {}
            chk("已有别人的 hooks: 时拒绝写入（400 / code 3）",
                st == 400 and rc.get("ok") is False and rc.get("code") == 3
                and "已经有别的顶层 hooks" in (rc.get("error") or ""),
                "%s %s" % (st, (rc.get("error") or "")[:80]))
            chk("冲突时 config.yaml 一字未改",
                open(config_path, encoding="utf-8").read() == conflict)
            chk("冲突时不写旁挂 json", not os.path.exists(side_path))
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
        hm_path,
        os.path.join(RUST, "src", "api.rs"),
        os.path.join(RUST, "src", "main.rs"),
        os.path.join(RUST, "src", "workbuddy_hook.rs"),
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
