#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性：把 v1.09 分发物按 8MB 分片交 LABOR 附件。

分片名 <file>.partNN；每片 md5/sha256 写入 tools/v109-upload-manifest.json，
便于 Morty 拼回后逐片校验。失败即停，不重试等价命令。
"""
import hashlib
import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://labor.aivaultpro.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
TID = "t_bbcfdddbb6da"
TOK = open(os.path.expanduser("~/.workbuddy-ai/labor-token.txt"),
           encoding="utf-8").read().strip()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHUNK = 8 * 1024 * 1024

BIG = [
    ("dist/AgentDash-PC-v1.09.zip", "AgentDash-PC-v1.09.zip"),
    ("installer/output/AgentDash-Setup-v1.09.exe", "AgentDash-Setup-v1.09.exe"),
]
SMALL = [
    ("tools/voucher-test-record.json", "AgentDash-v1.09-voucher-test-record.json"),
    ("dist/latest.json", "AgentDash-v1.09-latest.json"),
    ("installer/AgentDash-Setup-v1.09.iss", "AgentDash-Setup-v1.09.iss"),
]


def upload(name, data):
    url = BASE + "/api/files/upload?" + urllib.parse.urlencode(
        {"filename": name, "task_id": TID})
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


def main():
    results = []
    for rel, base in BIG:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            print("MISSING", path)
            continue
        blob = open(path, "rb").read()
        parts = [blob[i:i + CHUNK] for i in range(0, len(blob), CHUNK)]
        print("=== %s %d bytes -> %d parts ===" % (base, len(blob), len(parts)), flush=True)
        entry = {"name": base, "size": len(blob),
                 "sha256": hashlib.sha256(blob).hexdigest(), "parts": []}
        for i, part in enumerate(parts):
            name = "%s.part%02d" % (base, i)
            st, body = upload(name, part)
            fid = ""
            try:
                fid = json.loads(body).get("file_id", "")
            except Exception:
                pass
            ok = '"ok":true' in body.replace(" ", "")
            print("  %s %d B md5=%s -> %s fid=%s" %
                  (name, len(part), hashlib.md5(part).hexdigest(), st, fid), flush=True)
            if not ok:
                print("  FAILED body=", body[:400], flush=True)
                entry["failed"] = name
                results.append(entry)
                _dump(results)
                return 1
            entry["parts"].append({
                "name": name, "size": len(part), "file_id": fid,
                "md5": hashlib.md5(part).hexdigest(),
                "sha256": hashlib.sha256(part).hexdigest()})
        results.append(entry)
    for rel, name in SMALL:
        path = os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            print("MISSING", path, flush=True)
            continue
        blob = open(path, "rb").read()
        st, body = upload(name, blob)
        fid = ""
        try:
            fid = json.loads(body).get("file_id", "")
        except Exception:
            pass
        print("  %s %d B -> %s fid=%s" % (name, len(blob), st, fid), flush=True)
        results.append({"name": name, "size": len(blob), "file_id": fid,
                        "sha256": hashlib.sha256(blob).hexdigest(),
                        "status": st})
    _dump(results)
    return 0


def _dump(results):
    p = os.path.join(ROOT, "tools", "v109-upload-manifest.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("manifest ->", p, flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
