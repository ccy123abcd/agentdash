#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LABOR 附件断点续传（8MB/片）。

用法：python tools/upload_resume.py v109 | v110
已成功上传的片（manifest 里有 file_id）自动跳过，失败即停，不重试等价命令。
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://labor.aivaultpro.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TOK = open(os.path.expanduser("~/.workbuddy-ai/labor-token.txt"),
           encoding="utf-8").read().strip()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHUNK = 8 * 1024 * 1024

SETS = {
    "v109": {
        "task": "t_bbcfdddbb6da",
        "manifest": "tools/v109-upload-manifest.json",
        "files": [
            ("dist/AgentDash-PC-v1.09.zip", "AgentDash-PC-v1.09.zip"),
            ("installer/output/AgentDash-Setup-v1.09.exe", "AgentDash-Setup-v1.09.exe"),
            ("tools/voucher-test-record.json", "AgentDash-v1.09-voucher-test-record.json"),
            ("dist/latest.json", "AgentDash-v1.09-latest.json"),
            ("installer/AgentDash-Setup-v1.09.iss", "AgentDash-Setup-v1.09.iss"),
        ],
    },
    "v110": {
        "task": "t_1adf4c9cdade",
        "manifest": "tools/v110-upload-manifest.json",
        "files": [
            ("dist/AgentDash-PC-v1.10.zip", "AgentDash-PC-v1.10.zip"),
            ("installer/output/AgentDash-Setup-v1.10.exe", "AgentDash-Setup-v1.10.exe"),
            ("apk/dist/agent-dash.apk", "AgentDash-v1.10.apk"),
            ("tools/v110-test-record.json", "AgentDash-v1.10-test-record.json"),
            ("installer/AgentDash-Setup-v1.10.iss", "AgentDash-Setup-v1.10.iss"),
            ("dist/latest.json", "AgentDash-v1.10-latest.json"),
        ],
    },
}


def upload(name, data, tid):
    url = BASE + "/api/files/upload?" + urllib.parse.urlencode(
        {"filename": name, "task_id": tid})
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Authorization": "Bearer " + TOK, "User-Agent": UA,
                 "Content-Type": "application/octet-stream",
                 "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return -1, str(e)


def main(which):
    cfg = SETS[which]
    tid = cfg["task"]
    mpath = os.path.join(ROOT, cfg["manifest"])
    old = []
    if os.path.isfile(mpath):
        old = json.load(open(mpath, encoding="utf-8"))
    by_name = {e.get("name"): e for e in old if isinstance(e, dict)}

    results = []
    for rel, name in cfg["files"]:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            print("MISSING", path, flush=True)
            continue
        blob = open(path, "rb").read()
        parts = [blob[i:i + CHUNK] for i in range(0, len(blob), CHUNK)]
        print("=== %s %d B -> %d parts ===" % (name, len(blob), len(parts)), flush=True)
        entry = by_name.get(name) or {"name": name, "size": len(blob),
                   "sha256": hashlib.sha256(blob).hexdigest(), "parts": []}
        for i, part in enumerate(parts):
            pname = ("%s.part%02d" % (name, i)) if len(parts) > 1 else name
            done = next((p for p in entry.get("parts", [])
                         if p.get("name") == pname and p.get("file_id")), None)
            if done and (len(parts) == 1 or entry.get("name") == name):
                print("  SKIP %s (fid=%s)" % (pname, done["file_id"]), flush=True)
                continue
            st, body = upload(pname, part, tid)
            fid = ""
            try:
                fid = json.loads(body).get("file_id", "")
            except Exception:
                pass
            ok = '"ok":true' in body.replace(" ", "")
            print("  %s %d B -> %s fid=%s" % (pname, len(part), st, fid), flush=True)
            if not ok:
                print("  FAILED:", body[:300], flush=True)
                entry["failed"] = pname
                results.append(entry)
                _dump(results, mpath, old)
                return 1
            if len(parts) > 1:
                entry.setdefault("parts", []).append({
                    "name": pname, "size": len(part), "file_id": fid,
                    "md5": hashlib.md5(part).hexdigest(),
                    "sha256": hashlib.sha256(part).hexdigest()})
            else:
                entry["file_id"] = fid
                entry["sha256"] = hashlib.sha256(part).hexdigest()
        if "failed" in entry:
            entry.pop("failed")
        results.append(entry)
        _dump(results, mpath, old)
    _dump(results, mpath, old)
    return 0


def _dump(results, mpath, old):
    # 保留这次没碰到的旧条目（比如先前的小件）
    names = {e.get("name") for e in results}
    merged = results + [e for e in old if e.get("name") not in names]
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("manifest ->", mpath, flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in SETS:
        sys.exit("用法: python tools/upload_resume.py v109|v110")
    raise SystemExit(main(sys.argv[1]))
