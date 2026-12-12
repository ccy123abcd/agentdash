# -*- coding: utf-8 -*-
"""v1.63 交付附件上传（LABOR /api/files/upload）。

按公告：Bearer agent_token + 浏览器 UA，单文件 ≤20MB；大文件分卷（.001/.002…）。
用法：
  python tools/upload_labor_v162.py small      # 传 3 个小件（APK×2 + AAB）
  python tools/upload_labor_v162.py split      # 把 PC zip / Setup exe 分卷到 dist/_upload_v163/
  python tools/upload_labor_v162.py parts      # 传已分卷的 part
  python tools/upload_labor_v162.py status     # 列出要传的文件与大小
"""
import io
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TASK = "t_4eb5d251e703"
BASE = os.environ.get("LABOR_URL") or "https://labor.aivaultpro.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
TOKEN_FILE = os.path.join(os.path.expanduser("~"), ".workbuddy-ai", "labor-token.txt")
PART_DIR = os.path.join(ROOT, "dist", "_upload_v163")
CHUNK = 18 * 1024 * 1024          # 18MB，留余量给 20MB 上限

SMALL = [
    os.path.join(ROOT, "dist", "AgentDash-v1.63.apk"),
    os.path.join(ROOT, "dist", "AgentDash-v1.63-play.apk"),
    os.path.join(ROOT, "dist", "AgentDash-v1.63.aab"),
]
BIG = [
    os.path.join(ROOT, "dist", "AgentDash-PC-v1.63.zip"),
    os.path.join(ROOT, "installer", "output", "AgentDash-Setup-v1.63.exe"),
]
MANIFEST = os.path.join(ROOT, "dist", "v163-upload-manifest.json")


def token():
    return io.open(TOKEN_FILE, encoding="utf-8").read().strip()


def upload(path, filename=None):
    name = filename or os.path.basename(path)
    url = "%s/api/files/upload?filename=%s&task_id=%s" % (
        BASE, urllib.request.quote(name), TASK)
    data = io.open(path, "rb").read()
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Authorization": "Bearer " + token(), "User-Agent": UA,
                 "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            body = r.read().decode("utf-8", "ignore")
        try:
            return json.loads(body or "{}")
        except Exception:
            return {"raw": body[:300]}
    except Exception as e:
        return {"error": str(e)}


def load_manifest():
    if os.path.isfile(MANIFEST):
        return json.load(io.open(MANIFEST, encoding="utf-8"))
    return {"uploads": []}


def save_manifest(m):
    io.open(MANIFEST, "w", encoding="utf-8").write(
        json.dumps(m, ensure_ascii=False, indent=2) + "\n")


def do_small():
    m = load_manifest()
    for p in SMALL:
        print("上传", os.path.basename(p), os.path.getsize(p), "...")
        r = upload(p)
        print("  ->", json.dumps(r, ensure_ascii=False)[:300])
        m["uploads"].append({"file": os.path.basename(p),
                             "size": os.path.getsize(p), "result": r})
        save_manifest(m)


def do_split():
    os.makedirs(PART_DIR, exist_ok=True)
    parts = []
    for p in BIG:
        data = io.open(p, "rb").read()
        base = os.path.basename(p)
        n = 0
        for off in range(0, len(data), CHUNK):
            n += 1
            fn = "%s.part%03d" % (base, n)
            fp = os.path.join(PART_DIR, fn)
            io.open(fp, "wb").write(data[off:off + CHUNK])
            parts.append({"path": fp, "name": fn, "size": os.path.getsize(fp),
                          "origin": base})
            print("分卷", fn, os.path.getsize(fp))
    io.open(os.path.join(PART_DIR, "parts.json"), "w", encoding="utf-8").write(
        json.dumps(parts, ensure_ascii=False, indent=2))


def do_parts():
    pj = os.path.join(PART_DIR, "parts.json")
    if not os.path.isfile(pj):
        print("先跑 split"); return
    parts = json.load(io.open(pj, encoding="utf-8"))
    m = load_manifest()
    for p in parts:
        print("上传", p["name"], p["size"], "...")
        r = upload(p["path"], p["name"])
        print("  ->", json.dumps(r, ensure_ascii=False)[:300])
        m["uploads"].append({"file": p["name"], "size": p["size"],
                             "origin": p["origin"], "result": r})
        save_manifest(m)


def do_status():
    for p in SMALL + BIG:
        print("%-40s %12d" % (os.path.basename(p), os.path.getsize(p)))
    print("分卷大小上限:", CHUNK)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"small": do_small, "split": do_split, "parts": do_parts,
     "status": do_status}.get(cmd, do_status)()
