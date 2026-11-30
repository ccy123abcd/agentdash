#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LABOR 附件断点续传（8MB/片）。

 python tools/upload_resume.py v109 | v110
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
    "v113": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/v113-upload-manifest.json",
        "files": [
            ("dist/AgentDash-PC-v1.13.zip", "AgentDash-PC-v1.13.zip"),
            ("installer/AgentDash-Setup-v1.13.iss", "AgentDash-Setup-v1.13.iss"),
            ("dist/latest.json", "AgentDash-v1.13-latest.json"),
        ],
    },
    # v1.15 重打：v1.13 包里的 server.py 缺「改 key 立刻重查」的修复，已被本版取代。
    # 先传小件、再传 zip、最后传 exe（最大），中途 D1 满了就停下报 Morty。
    "v115": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/v115-upload-manifest.json",
        "files": [
            ("installer/AgentDash-Setup-v1.15.iss", "AgentDash-Setup-v1.15.iss"),
            ("dist/latest.json", "AgentDash-v1.15-latest.json"),
            ("dist/AgentDash-PC-v1.15.zip", "AgentDash-PC-v1.15.zip"),
            ("installer/output/AgentDash-Setup-v1.15.exe", "AgentDash-Setup-v1.15.exe"),
        ],
    },
    # v1.20：v1.15/v1.18 的 zip 混进了 apps.json.bak-*（真实 token + 私人目录），
    # 已作废重打。本套只传干净的三件 —— 安装器 exe 没有 v1.20 版本（output 里只到
    # v1.09），先不传，等确认要不要重编 Inno Setup。
    # 顺序：先小件探平台健康（上次 503 Error 1102 就是小件能过、8MB 分卷挂），
    # 再 APK，最后 47MB 的 zip。
    "v120": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/v120-upload-manifest.json",
        "files": [
            ("dist/latest.json", "AgentDash-v1.20-latest.json"),
            ("apk/dist/agent-dash.apk", "AgentDash-v1.16.apk"),
            ("installer/AgentDash-Setup-v1.20.iss", "AgentDash-Setup-v1.20.iss"),
            ("dist/AgentDash-PC-v1.20.zip", "AgentDash-PC-v1.20.zip"),
            ("installer/output/AgentDash-Setup-v1.20.exe", "AgentDash-Setup-v1.20.exe"),
        ],
    },
    # v1.20 文档类交付（Morty 2026-11-29 点名要的 4 件）。单独一套是因为上面那套
    # 末尾的 exe 会 503 中断，脚本「失败即停」会把后面的文件一起卡住。
    "v120b": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/v120b-upload-manifest.json",
        "files": [
            ("tools/v120-handoff.md", "AgentDash-v1.20-handoff.md"),
            ("tools/v120-test-record.json", "AgentDash-v1.20-test-record.json"),
            ("dist/AgentDash-v1.20-CHANGELOG.txt", "AgentDash-v1.20-CHANGELOG.txt"),
            ("tools/v120-approval-evidence.json", "AgentDash-v1.20-approval-evidence.json"),
        ],
    },
    # v1.21：审批弹窗去重/剪枝（真机取证时抓到）。包、安装器、文档全部按 1.21 重出。
    "v121": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/v121-upload-manifest.json",
        "files": [
            ("dist/latest.json", "AgentDash-v1.21-latest.json"),
            ("apk/dist/agent-dash.apk", "AgentDash-v1.16.apk"),
            ("installer/AgentDash-Setup-v1.21.iss", "AgentDash-Setup-v1.21.iss"),
            ("dist/AgentDash-PC-v1.21.zip", "AgentDash-PC-v1.21.zip"),
            ("installer/output/AgentDash-Setup-v1.21.exe", "AgentDash-Setup-v1.21.exe"),
        ],
    },
    "v121b": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/v121b-upload-manifest.json",
        "files": [
            ("tools/v121-handoff.md", "AgentDash-v1.21-handoff.md"),
            ("tools/v121-test-record.json", "AgentDash-v1.21-test-record.json"),
            ("dist/AgentDash-v1.21-CHANGELOG.txt", "AgentDash-v1.21-CHANGELOG.txt"),
            ("tools/v121-approval-evidence.json", "AgentDash-v1.21-approval-evidence.json"),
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
            # 断点续传：分卷看 parts[].file_id，单件看 entry["file_id"]。
            # ⚠️ 单件以前漏了这层判断（只查空的 parts 列表），导致每跑一次就把
            # .iss / latest.json 之类的小件重传一遍，在 LABOR 堆一堆孤儿附件，
            # 白白吃 D1 空间 —— 也是库反复满的推手之一。v1.15 修。
            # 比 sha256 而不是只比文件名：文件内容变了要允许重传。
            _cur = hashlib.sha256(part).hexdigest()
            if len(parts) == 1:
                if (entry.get("file_id") and not entry.get("failed")
                        and entry.get("sha256") == _cur):
                    print("  SKIP %s (fid=%s)" % (pname, entry["file_id"]), flush=True)
                    continue
            else:
                done = next((p for p in entry.get("parts", [])
                             if p.get("name") == pname and p.get("file_id")), None)
                if done and done.get("sha256") == _cur:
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
        sys.exit("用法: python tools/upload_resume.py v109|v110|v113|v115|v120")
    raise SystemExit(main(sys.argv[1]))
