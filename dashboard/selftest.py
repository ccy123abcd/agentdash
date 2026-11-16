"""自检脚本：验证静态路由、token 鉴权与 /api/stats 返回结构"""
import json
import sys
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8865"
# v0.44：每台电脑的 token 可能不同（分发包首启随机生成），别写死
import os
TOKEN = json.load(open(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "apps.json"),
    encoding="utf-8")).get("token", "")


def req(path, headers=None, method="GET", body=None):
    h = headers or {}
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h = dict(h, **{"Content-Type": "application/json"})
    r = urllib.request.Request(BASE + path, headers=h, data=data, method=method)
    try:
        with urllib.request.urlopen(r, timeout=15) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


ok = True
for path, want in [("/", 200), ("/manifest.json", 200),
                   ("/icons/app-192.png", 200), ("/icons/hermes.png", 200),
                   ("/icons/../apps.json", 404), ("/apps.json", 404),
                   ("/api/stats", 403)]:
    code, _ = req(path)
    flag = "OK " if code == want else "BAD"
    if code != want:
        ok = False
    print(f"[{flag}] {path:26} -> {code} (want {want})")

code, raw = req("/api/stats", {"X-Token": TOKEN})
print(f"[{'OK ' if code == 200 else 'BAD'}] {'/api/stats + token':26} -> {code}")
if code != 200:
    sys.exit(1)

d = json.loads(raw)
print("\n--- payload keys ---")
print(", ".join(sorted(d.keys())))
print("\n--- live ---")
print("host     :", d["sys"]["host"], "| uptime", d["uptime"])
print("cpu      :", d["cpu"]["pct"], "% cores", d["cpu"]["cores"])
print("mem      :", d["mem"]["used"], "/", d["mem"]["total"], "GB", d["mem"]["pct"], "%")
g = d.get("gpu") or {}
print("gpu      :", g.get("util"), "%", g.get("temp"), "C", g.get("mem_used"), "/", g.get("mem_total"), "MB")
print("net      :", d["net"])
print("phone    :", d["phone"])
print("logs     :", len(d["logs"]), "条")
print("\n--- apps ---")
for a in d["apps"]:
    print(f"  {a['id']:9} {a['name']:12} type={a['type']:4} running={str(a['running']):5} host={a['host']!r}")
print("\n--- sys ---")
s = d["sys"]
for k in ("cpu", "cores", "threads", "freq_max", "model", "board", "bios", "bios_date",
          "mem_total", "os", "os_ver", "host"):
    print(f"  {k:10} {s.get(k)}")
print("  gpu       ", s.get("gpu"))
print("  disks     ", s.get("disks"))

print("\nSELF-CHECK:", "PASS" if ok else "FAIL")
