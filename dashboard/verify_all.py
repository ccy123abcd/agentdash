# -*- coding: utf-8 -*-
"""整体核验：接口 / 鉴权 / gzip / 音量 / 媒体键 / 进程卡 / 发现"""
import gzip
import json
import socket
import time
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8865"
TOKEN = json.load(open("apps.json", encoding="utf-8"))["token"]
OK = []


def req(path, headers=None, method="GET", body=None, auth=True):
    h = {}
    if auth:
        h["X-Token"] = TOKEN
    if headers:
        h.update(headers)
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=h, method=method)
    t0 = time.time()
    try:
        resp = urllib.request.urlopen(r, timeout=8)
        raw = resp.read()
        ms = (time.time() - t0) * 1000
        enc = resp.headers.get("Content-Encoding")
        if enc == "gzip":
            raw = gzip.decompress(raw)
        return resp.status, raw, ms, dict(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), (time.time() - t0) * 1000, dict(e.headers)


def check(name, cond, extra=""):
    OK.append((name, bool(cond), extra))
    print(("  OK   " if cond else "  FAIL ") + name + ("   " + extra if extra else ""))


print("== 1. 基础接口 ==")
st, raw, ms, hd = req("/api/stats")
j = json.loads(raw)
check("/api/stats 200", st == 200, f"{len(raw)}B / {ms:.0f}ms")
check("含 audio", "audio" in j, str(j.get("audio")))
check("含 proc_top5", len(j.get("proc_top5") or []) == 5,
      f"{len(j.get('proc_top5') or [])} 行")
check("含 procs/top/logs/uptime", all(k in j for k in
      ("procs", "top", "logs", "uptime", "ts")))
check("含 mem/net/cpu/gpu/disk/phone", all(k in j for k in
      ("mem", "net", "cpu", "gpu", "disk", "phone")))

print("== 2. gzip ==")
st, raw_gz, ms_gz, hd_gz = req("/api/stats", {"Accept-Encoding": "gzip"})
st2, raw_pl, ms_pl, _ = req("/api/stats", {"Accept-Encoding": "identity"})
wire_gz = int(hd_gz.get("Content-Length") or 0)
check("Content-Encoding: gzip", hd_gz.get("Content-Encoding") == "gzip")
check("Vary: Accept-Encoding", "Accept-Encoding" in (hd_gz.get("Vary") or ""))
check("线上字节更小", 0 < wire_gz < len(raw_pl) * 0.6,
      f"{wire_gz}B 线上 vs {len(raw_pl)}B 明文  (-{100-100*wire_gz/max(1,len(raw_pl)):.0f}%)")

print("== 3. 鉴权 ==")
check("无 token -> 403", req("/api/stats", auth=False)[0] == 403)
check("错 token -> 403", req("/api/stats", {"X-Token": "bad"})[0] == 403)
check("页面 ?k=对 -> 200", req("/?k=" + TOKEN, auth=False)[0] == 200)
check("页面不带 k 也能开（只是没数据）", req("/", auth=False)[0] == 200)

print("== 4. 音量往返 ==")
for v in (25, 65, 40):
    st, raw, _, _ = req("/api/media", method="POST", body={"action": "vol", "value": v})
    got = json.loads(raw)["audio"]["vol"]
    check(f"vol {v} -> {got}", got == v)
st, raw, _, _ = req("/api/media", method="POST", body={"action": "mute"})
m1 = json.loads(raw)["audio"]["mute"]
st, raw, _, _ = req("/api/media", method="POST", body={"action": "mute"})
m2 = json.loads(raw)["audio"]["mute"]
check(f"静音切换 {m1} -> {m2}", m1 != m2)
check("静音后音量没丢", json.loads(raw)["audio"]["vol"] == 40)

print("== 5. 媒体键 ==")
for a in ("play", "next", "prev"):
    st, raw, _, _ = req("/api/media", method="POST", body={"action": a})
    check(f"{a} 200", st == 200 and json.loads(raw)["ok"])

print("== 6. 其它接口 ==")
st, raw, _, _ = req("/api/config")
cfg = json.loads(raw)
check("/api/config 200", st == 200 and "apps" in cfg)
check("blocks 含 procs", "procs" in (cfg.get("blocks") or []), str(cfg.get("blocks")))
check("/api/folder 200", req("/api/folder")[0] == 200)
apps = cfg["apps"]
if apps:
    from urllib.parse import quote
    st, raw, _, _ = req("/api/icon?p=" + quote(apps[0]["target"]) + "&k=" + TOKEN, auth=False)
    check("/api/icon 200 + 是图片", st == 200 and len(raw) > 200, f"{len(raw)}B")

print("== 7. 摄像头 ==")
st, raw, _, _ = req("/api/cam/status")
cs = json.loads(raw) if st == 200 else {}
check("/api/cam/status 200", st == 200 and "fps" in cs, str(cs))
st, raw, _, _ = req("/api/cam/frame.jpg")
check("/api/cam/frame.jpg 200/204", st in (200, 204),
      f"{st} {len(raw)}B" + (" (没在推流)" if st == 204 else ""))
st, raw, _, _ = req("/cam.html?k=" + TOKEN, auth=False)
check("/cam.html 200（OBS 浏览器源）", st == 200 and b"cam.mjpg" in raw)

print("== 8. UDP 发现 ==")
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
s.settimeout(3)
s.sendto(b"AGENTDASH?", ("127.0.0.1", 8866))
try:
    data, addr = s.recvfrom(256)
    check("发现应答", data.startswith(b"AGENTDASH!"), data.decode("utf-8", "replace"))
except Exception as e:
    check("发现应答", False, str(e))
s.close()

print("== 9. 延迟 ==")
ts = []
for _ in range(6):
    ts.append(req("/api/stats")[2])
check("平均响应 < 120ms", sum(ts) / len(ts) < 120, f"avg {sum(ts)/len(ts):.0f}ms")

bad = [n for n, ok, _ in OK if not ok]
print("\n结果: %d/%d 通过" % (len(OK) - len(bad), len(OK)))
if bad:
    print("失败:", ", ".join(bad))
