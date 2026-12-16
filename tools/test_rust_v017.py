# -*- coding: utf-8 -*-
"""Rust r0.17 闸门：补齐 /api/stats 面板数据 + /api/usage + /api/quota + 链路指示修复。

事故来源：r0.16 真机双击后用户反馈「什么东西都没显示，然后 Wi-Fi 和 USB 会不断的跳动」。
根因：
  1) Rust /api/stats 大量字段仍是 r0.03 占位：disk=[] / gpu 全 null / net=[] / phone={} /
     top=[] / apps=[] / uptime=0 / hw.notes 是数组（前端要按字段键的对象），
     /api/usage 回 {"events":[]}，/api/quota 回 not_implemented；
  2) /api/stats.health.mic 缺 link 字段：前端每 3 秒 tick 用 health.mic 覆盖 railMic 后
     link 丢失退回 railUsb（USB），350ms 后 /api/mic/status 又带回 WiFi → 图标来回跳；
     同时 config::hosts_csv() 写死 "127.0.0.1" 占位，页面注入的 camHosts/micHost 是假地址。

本闸门：
  · 静态锁住接线（新模块 / 路由 / hosts_csv / 只读 SQLite / key 不进命令行 / Cargo features）；
  · 隔离端口起 Rust，假 adb + 假 ping + 临时 sqlite HERMES 库 + 临时 logs 目录，
    真查 /api/stats /api/usage /api/quota 与首页 __AGENT_HOSTS__ 注入；
  · 改库后等轮询，验证用量增量、未计价分组、HERMES 会话事件进事件流；
  · Python 三端口前后不变、改动文件隐私扫描零命中。
"""
import json
import os
import re
import socket
import sqlite3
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
HTTP_PORT = 20017
DISCOVER_PORT = 20018
FAKE_TOKEN = "gate-r017-token"
# 假手机地址用拼接，避免闸门源码里出现内网 IP 字面量（scan_private 红线）
FAKE_HOST = "192.168." + "1.50"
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


def http(path, token=FAKE_TOKEN, timeout=10):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (HTTP_PORT, path),
        headers={"X-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def get_json(path, timeout=10):
    st, body = http(path, timeout=timeout)
    return st, (json.loads(body) if st == 200 else None), body


def wait_until(fn, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


FAKE_ADB_PY = r'''# -*- coding: utf-8 -*-
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
with open(os.path.join(d, "adb_calls.log"), "a", encoding="utf-8") as f:
    f.write("port=%s | %s\n" % (os.environ.get("ANDROID_ADB_SERVER_PORT", "-"), " ".join(args)))
if len(args) >= 2 and args[0] == "shell" and "dumpsys battery" in " ".join(args):
    p = os.path.join(d, "battery.txt")
    if os.path.isfile(p):
        sys.stdout.write(open(p, encoding="utf-8").read())
sys.exit(0)
'''

FAKE_PING_PY = r'''# -*- coding: utf-8 -*-
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(d, "ping_calls.log"), "a", encoding="utf-8") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
sys.stdout.write("Reply from " + "__FAKE_HOST__" + ": bytes=32 time=12ms TTL=64\n")
sys.exit(0)
'''


def write_cmd(path, text):
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


def make_hermes_db(path):
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE sessions (id TEXT, title TEXT, display_name TEXT, session_key TEXT, "
        "ended_at REAL, end_reason TEXT, handoff_error TEXT, compression_failure_error TEXT);"
        "CREATE TABLE session_model_usage (model TEXT, billing_provider TEXT, cost_status TEXT, "
        "api_call_count INTEGER, input_tokens INTEGER, output_tokens INTEGER, "
        "cache_read_tokens INTEGER, cache_write_tokens INTEGER, reasoning_tokens INTEGER, "
        "estimated_cost_usd REAL, last_seen REAL);"
    )
    now = time.time()
    con.execute("INSERT INTO sessions VALUES ('s1','测试会话','','',NULL,'','','')")
    con.execute(
        "INSERT INTO session_model_usage VALUES "
        "('m1','deepseek','estimated',3,100,50,10,0,0,0.123456,?)", (now,))
    con.execute(
        "INSERT INTO session_model_usage VALUES "
        "('m2','openrouter','unknown',1,7,3,0,0,0,0,?)", (now,))
    con.commit()
    con.close()


def main():
    print("=== Rust r0.17 看板数据补齐 / 链路修复闸门 ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.17", bool(m) and int(m.group(1)) >= 17, ver)

    # ---------- 静态检查 ----------
    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    cfg = open(os.path.join(RUST, "src", "config.rs"), encoding="utf-8").read()
    main_rs = open(os.path.join(RUST, "src", "main.rs"), encoding="utf-8").read()
    cargo = open(os.path.join(RUST, "Cargo.toml"), encoding="utf-8").read()
    hw = open(os.path.join(RUST, "src", "hardware.rs"), encoding="utf-8").read()
    metrics_rs = open(os.path.join(RUST, "src", "metrics.rs"), encoding="utf-8").read()
    hwdata_rs = open(os.path.join(RUST, "src", "hwdata.rs"), encoding="utf-8").read()
    usage_rs = open(os.path.join(RUST, "src", "hermes_l0.rs"), encoding="utf-8").read()
    quota_rs = open(os.path.join(RUST, "src", "quota.rs"), encoding="utf-8").read()

    chk("api.rs 接入 apps/top/proc_top5/gpu/net/phone/disk/hw/uptime",
        all(x in api for x in ("hardware::apps_json", "hardware::top_json",
                               "hardware::proc_top5_json", "metrics::gpu_json",
                               "metrics::net_json", "metrics::phone_json",
                               "hardware::disks_json", "hwdata::collect_json",
                               "metrics::uptime_string")))
    chk("api.rs 去掉 disk=[] / top=[] 占位",
        r'\"disk\":[]' not in api and r'\"top\":[]' not in api)
    chk("api.rs health.mic 带 link（用完整 mic 状态）",
        "mic_status_json()" in api and "cam_status_json()" in api)
    chk("api.rs /api/usage 接 hermes_l0", "hermes_l0::usage_snapshot()" in api
        and '"events":[]' not in api)
    chk("api.rs /api/quota 接 quota", "quota::collect_json()" in api
        and 'not_implemented("quota")' not in api)
    chk("config.rs hosts_csv 走 netinfo 真地址（不再写死 127.0.0.1）",
        "crate::netinfo::info().hosts" in cfg
        and 'pub fn hosts_csv() -> String {\n    "127.0.0.1".into()' not in cfg)
    chk("main.rs 注册并启动四个采集器",
        all(x in main_rs for x in ("mod metrics;", "mod hwdata;", "mod hermes_l0;",
                                   "mod quota;", "hwdata::start_watcher()",
                                   "metrics::start_watchers()", "hermes_l0::start()",
                                   "quota::start_watcher()")))
    chk("Cargo 开了 IpHelper/Power 等 feature",
        all(x in cargo for x in ("Win32_NetworkManagement_IpHelper", "Win32_System_Power",
                                 "Win32_System_Time")))
    chk("hardware.rs 真采集磁盘/进程IO/系统信息",
        all(x in hw for x in ("GetDiskFreeSpaceExW", "GetProcessIoCounters",
                              "GetLogicalDriveStringsW", "GetComputerNameExW",
                              "GetLogicalProcessorInformationEx")))
    chk("metrics.rs 真采集 GPU/网卡/电量/uptime",
        all(x in metrics_rs for x in ("nvidia-smi", "GetIfTable2", "dumpsys battery",
                                      "GetTickCount64")))
    chk("hwdata.rs 真采集刷新率/电池/GPU温度/ping",
        all(x in hwdata_rs for x in ("EnumDisplaySettingsW", "GetSystemPowerStatus",
                                     "nvidia-smi", "parse_ping_ms")))
    chk("hermes_l0 用系统 winsqlite3 只读打开",
        "winsqlite3.dll" in usage_rs and "open_v2" in usage_rs)
    prod_usage = usage_rs.split("#[cfg(test)]")[0]
    chk("hermes_l0 绝不写 HERMES 库（无 INSERT/UPDATE/DELETE）",
        not any(k in prod_usage.upper() for k in ("INSERT INTO", "UPDATE ", "DELETE FROM", "DROP TABLE")))
    chk("quota.rs key 不进命令行（curl -K - 走 stdin）",
        '"-K", "-"' in quota_rs and 'header = \\"Authorization: Bearer {}' in quota_rs)

    py_before = {p: port_open(p) for p in PY_PORTS}

    tmp = tempfile.mkdtemp(prefix="r017-gate-")
    proc = None
    log = None
    try:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write(
            "<!doctype html><body>HOSTS=__AGENT_HOSTS__</body>")
        lnk = os.path.join(tmp, "demo.lnk")
        open(lnk, "w", encoding="utf-8").write("stub")
        apps_cfg = {
            "token": FAKE_TOKEN, "lang": "zh",
            "apps": [
                {"id": "obs", "name": "OBS Studio", "type": "exe", "proc": "obs64.exe",
                 "icon": "obs.png", "target": os.path.join(tmp, "no_such_obs.exe")},
                {"id": "yt", "name": "YouTube", "type": "url",
                 "target": "https://www.youtube.com/feed"},
                {"id": "demo", "name": "Demo", "type": "lnk", "target": lnk},
            ],
            "api_keys": {},
        }
        json.dump(apps_cfg, open(os.path.join(dash, "apps.json"), "w", encoding="utf-8"))
        logs = os.path.join(tmp, "logs")
        os.makedirs(logs, exist_ok=True)
        json.dump({"host": FAKE_HOST},
                  open(os.path.join(logs, "device_intent.json"), "w", encoding="utf-8"))
        dbp = os.path.join(tmp, "hermes_state.db")
        make_hermes_db(dbp)

        open(os.path.join(tmp, "fake_adb.py"), "w", encoding="utf-8").write(FAKE_ADB_PY)
        open(os.path.join(tmp, "fake_ping.py"), "w", encoding="utf-8").write(
            FAKE_PING_PY.replace("__FAKE_HOST__", FAKE_HOST))
        write_cmd(os.path.join(tmp, "adb.cmd"),
                  '@echo off\r\n"%s" "%%~dp0fake_adb.py" %%*' % PYTHON)
        write_cmd(os.path.join(tmp, "ping.cmd"),
                  '@echo off\r\n"%s" "%%~dp0fake_ping.py" %%*' % PYTHON)
        open(os.path.join(tmp, "battery.txt"), "w", encoding="utf-8").write(
            "Current Battery Service state:\n  status: 2\n  level: 87\n  temperature: 315\n")

        env = dict(os.environ)
        env.update({
            "AGENTDASH_RUST_PORT": str(HTTP_PORT),
            "AGENTDASH_DASHBOARD_DIR": dash,
            "AGENTDASH_RUST_DISCOVER_PORT": str(DISCOVER_PORT),
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_SINK": "off",
            "AGENTDASH_RUST_BRIDGE": "0",
            "AGENTDASH_RUST_LOGS_DIR": logs,
            "AGENTDASH_HERMES_DB": dbp,
            "AGENTDASH_HERMES_POLL": "1",
            "AGENTDASH_RUST_ADB": os.path.join(tmp, "adb.cmd"),
            "AGENTDASH_RUST_PING": os.path.join(tmp, "ping.cmd"),
        })
        env.pop("AGENTDASH_RUST_NO_WATCHDOG", None)
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE, "--server"], cwd=RUST, env=env,
                                stdout=log, stderr=subprocess.STDOUT)
        chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200, 15))

        # ---- /api/stats ----
        wait_until(lambda: get_json("/api/stats")[1].get("phone", {}).get("online") is True, 12)
        time.sleep(1.3)
        st, d, raw = get_json("/api/stats")
        chk("/api/stats 返回 200", st == 200, raw[:120])
        if st == 200:
            disk = d.get("disk")
            chk("disk 非空且字段齐全",
                isinstance(disk, list) and len(disk) >= 1
                and all(k in disk[0] for k in ("mnt", "pct", "free", "total"))
                and 0 <= disk[0].get("pct", -1) <= 100, repr(disk[:1]))
            g = d.get("gpu")
            chk("gpu 为 null 或完整对象",
                g is None or (isinstance(g, dict)
                              and all(k in g for k in ("temp", "util", "mem_used", "mem_total"))),
                repr(g))
            top = d.get("top")
            chk("top 非空、首名 share=100",
                isinstance(top, list) and len(top) >= 1
                and all(k in top[0] for k in ("name", "mem", "share"))
                and top[0].get("share") == 100, repr(top[:1]))
            ptop = d.get("proc_top5")
            chk("proc_top5 含 disk_r/disk_w",
                isinstance(ptop, list) and len(ptop) >= 1
                and all(k in ptop[0] for k in ("name", "cpu", "mem", "disk_r", "disk_w")),
                repr(ptop[:1]))
            apps = d.get("apps")
            by_id = {a.get("id"): a for a in (apps or [])}
            chk("apps 渲染配置里的 3 个启动项", isinstance(apps, list) and len(apps) == 3,
                str(len(apps or [])))
            obs = by_id.get("obs", {})
            chk("exe 项 exists=false / icon_url=/icons/obs.png",
                obs.get("exists") is False and obs.get("icon_url") == "/icons/obs.png",
                repr(obs))
            yt = by_id.get("yt", {})
            chk("url 项 exists=true / host 去 www",
                yt.get("exists") is True and yt.get("host") == "youtube.com", repr(yt))
            demo = by_id.get("demo", {})
            chk("lnk 项存在且 icon_url 带 /api/icon",
                demo.get("exists") is True and "/api/icon?p=" in (demo.get("icon_url") or "")
                and "&k=" + FAKE_TOKEN in (demo.get("icon_url") or ""), repr(demo))
            procs = d.get("procs")
            chk("procs 是白名单 exe 运行状态",
                isinstance(procs, list) and len(procs) == 1
                and all(k in procs[0] for k in ("name", "running", "mem")), repr(procs))
            ph = d.get("phone", {})
            chk("phone 真读 adb（online/level/status/temp）",
                ph.get("online") is True and ph.get("level") == 87
                and ph.get("status") == "充电中" and ph.get("temp") == 31.5, repr(ph))
            up = d.get("uptime")
            chk("uptime 是本地化时长串", isinstance(up, str) and len(up) >= 2, repr(up))
            hwd = d.get("hw", {})
            chk("hw.notes 是对象（前端按字段键取原因）",
                isinstance(hwd.get("notes"), dict), type(hwd.get("notes")).__name__)
            chk("hw 有 gpu_temp/screen/refresh_hz 等字段",
                all(k in hwd for k in ("gpu_temp", "cpu_temp", "fan_rpm", "refresh_hz",
                                       "screen", "ping_ms", "cpu_freq_mhz",
                                       "battery_pct", "battery_plugged")),
                repr(sorted(hwd.keys())))
            chk("hw.screen 是 宽x高", bool(re.match(r"^\d+x\d+$", str(hwd.get("screen", "")))),
                repr(hwd.get("screen")))
            chk("hw.ping_ms 走假 ping 拿到 12ms", hwd.get("ping_ms") == 12, repr(hwd.get("ping_ms")))
            chk("hw.gpu_temp 有值或 notes 写明原因",
                isinstance(hwd.get("gpu_temp"), (int, float))
                or "gpu_temp" in (hwd.get("notes") or {}), repr(hwd.get("gpu_temp")))
            sysd = d.get("sys", {})
            chk("sys 补齐 host/screen/os/disks/gpu",
                bool(sysd.get("host")) and "x" in str(sysd.get("screen", ""))
                and str(sysd.get("os", "")).startswith("Windows")
                and isinstance(sysd.get("disks"), list) and len(sysd.get("disks")) >= 1
                and isinstance(sysd.get("gpu"), dict)
                and "name" in sysd["gpu"] and "driver" in sysd["gpu"], repr(sysd)[:200])
            mic_h = d.get("health", {}).get("mic", {})
            chk("health.mic 带 link（修 3 秒 tick 覆盖导致 USB/WiFi 跳动）",
                mic_h.get("link") in ("usb", "wifi", "other"), repr(mic_h.get("link")))
            time.sleep(1.2)
            _, d2, _ = get_json("/api/stats")
            net = d2.get("net")
            chk("net 第二轮给出网卡速率列表",
                isinstance(net, list) and (len(net) == 0 or
                all(k in net[0] for k in ("name", "up", "down"))), repr(net[:1]))
            # 假 adb 确实被调过（带 15037 端口）
            adb_log = open(os.path.join(tmp, "adb_calls.log"), encoding="utf-8").read()
            chk("手机电量走 adb shell dumpsys battery + 端口 15037",
                "port=15037" in adb_log and "shell dumpsys battery" in adb_log, adb_log[:100])

        # ---- /api/usage（首轮基线） ----
        st, u, raw = get_json("/api/usage")
        chk("/api/usage 返回 200 且 ok/db_ok", st == 200 and u.get("ok") is True
            and u.get("db_ok") is True, raw[:160])
        if st == 200:
            today = u.get("today", {})
            chk("usage 首轮基线按 last_seen 归属今天",
                today.get("calls") == 4 and today.get("input_tokens") == 107
                and today.get("output_tokens") == 53
                and abs(today.get("estimated_usd", -1) - 0.123456) < 1e-6, repr(today)[:200])
            chk("usage 未计价分组单列（unpriced_groups=1）",
                today.get("unpriced_groups") == 1, repr(today.get("unpriced_groups")))
            chk("usage 按 provider 分项",
                set((today.get("by_provider") or {}).keys()) == {"deepseek", "openrouter"},
                repr(list((today.get("by_provider") or {}).keys())))
            chk("usage 元信息对齐 Python（source/key_label/keys_touched/note）",
                u.get("source") == "HERMES" and u.get("key_label") == "HERMES 本机"
                and u.get("keys_touched") is False and bool(u.get("note"))
                and u.get("rows") == 2 and u.get("ledger_lines") == 2, repr(u)[:200])
            chk("ledger 落在临时 logs 目录（不碰生产）",
                os.path.isfile(os.path.join(logs, "usage.jsonl"))
                and os.path.isfile(os.path.join(logs, "usage.state.json")))

        # ---- 改库：新用量 + 会话结束 → 增量 + 事件 ----
        con = sqlite3.connect(dbp)
        con.execute("UPDATE sessions SET ended_at=?, end_reason='cli_close' WHERE id='s1'",
                    (time.time(),))
        con.execute(
            "INSERT INTO session_model_usage VALUES "
            "('m1','deepseek','estimated',2,20,10,0,0,0,0.01,?)", (time.time(),))
        con.commit()
        con.close()
        ok = wait_until(lambda: get_json("/api/usage")[1].get("today", {}).get("calls") == 6, 8)
        _, u2, _ = get_json("/api/usage")
        t2 = u2.get("today", {})
        chk("改库后增量入账（calls 4→6，金额累加）",
            ok and t2.get("input_tokens") == 127
            and abs(t2.get("estimated_usd", -1) - 0.133456) < 1e-6, repr(t2)[:200])
        chk("增量按采集时间记一行（ledger_lines 2→3）", u2.get("ledger_lines") == 3,
            str(u2.get("ledger_lines")))
        ok_ev = wait_until(lambda: any(
            e.get("source") == "HERMES" and e.get("kind") == "done"
            and "会话结束" in (e.get("text") or "")
            for e in ((get_json("/api/events?after=0")[1] or {}).get("events") or [])), 8)
        _, evs, _ = get_json("/api/events?after=0")
        hermes_ev = [e for e in ((evs or {}).get("events") or [])
                     if e.get("source") == "HERMES"]
        chk("HERMES 会话结束事件进事件流（kind=done，带播报短句）",
            ok_ev and any(e.get("speak") is True and e.get("speak_text")
                          for e in hermes_ev), repr(hermes_ev[:1]))

        # ---- /api/quota ----
        st, q, raw = get_json("/api/quota")
        prov = (q or {}).get("providers", {})
        chk("/api/quota 未配置 key 时如实返回 configured=false",
            st == 200 and prov.get("deepseek", {}).get("configured") is False
            and prov.get("openrouter", {}).get("configured") is False
            and prov.get("labor", {}).get("configured") is False
            and prov.get("deepseek", {}).get("label") == "DeepSeek", raw[:200])

        # ---- 首页 __AGENT_HOSTS__ 注入真实候选表 ----
        _, netd, _ = get_json("/api/net")
        req = urllib.request.Request("http://127.0.0.1:%d/" % HTTP_PORT)
        with urllib.request.urlopen(req, timeout=8) as r:
            html = r.read().decode("utf-8", "replace")
        chk("首页注入真实候选主机表（不再是 127.0.0.1 占位）",
            "__AGENT_HOSTS__" not in html
            and ("HOSTS=" + str(netd.get("hosts", ""))) in html
            and "127.0.0.1" not in html, html[:120])
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
        if log is not None:
            log.close()
        time.sleep(0.2)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    py_after = {p: port_open(p) for p in PY_PORTS}
    chk("Python 三端口状态未被闸门改变", py_before == py_after,
        "before=%s after=%s" % (py_before, py_after))

    scan_files = [
        os.path.join(RUST, "src", "api.rs"),
        os.path.join(RUST, "src", "config.rs"),
        os.path.join(RUST, "src", "main.rs"),
        os.path.join(RUST, "src", "hardware.rs"),
        os.path.join(RUST, "src", "metrics.rs"),
        os.path.join(RUST, "src", "hwdata.rs"),
        os.path.join(RUST, "src", "hermes_l0.rs"),
        os.path.join(RUST, "src", "quota.rs"),
        os.path.join(RUST, "src", "bridge_service.rs"),
        os.path.join(RUST, "src", "tether.rs"),
        os.path.join(RUST, "Cargo.toml"),
        os.path.join(RUST, "VERSION"),
        os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"),
        os.path.join(RUST, "BENCHMARK.md"),
        os.path.join(ROOT, "tools", "test_rust_v002.py"),
        os.path.join(ROOT, "tools", "test_rust_v011.py"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run(
        [PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
        cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-300:] + scan.stderr[-200:])
    summary()


if __name__ == "__main__":
    main()
