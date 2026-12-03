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
    # v1.21/v1.22 验收截图（Morty 要的视觉证据）。小件优先，D1 满的时候也尽量先过。
    "shots": {
        "task": "t_c5cfb1f481be",
        "manifest": "tools/shots-upload-manifest.json",
        "files": [
            ("dist/screenshots-v1.22/00-INDEX.md", "AgentDash-shots-INDEX.md"),
            ("dist/screenshots-v1.22/06-pc-keys-en.png", "AgentDash-shot-06-pc-keys-en.png"),
            ("dist/screenshots-v1.22/05-pc-keys-zh.png", "AgentDash-shot-05-pc-keys-zh.png"),
            ("dist/screenshots-v1.22/04-pc-settings-en.png", "AgentDash-shot-04-pc-settings-en.png"),
            ("dist/screenshots-v1.22/03-pc-settings-zh.png", "AgentDash-shot-03-pc-settings-zh.png"),
            ("dist/screenshots-v1.22/01-phone-approval-popup.png", "AgentDash-shot-01-phone-approval-popup.png"),
            ("dist/screenshots-v1.22/02-phone-after-deny.png", "AgentDash-shot-02-phone-after-deny.png"),
        ],
    },
    # t_a5c9e9b71bf3：r/hermesagent 推广用手机端英文截图（图 1 摄像头缺，等用户摆机位）
    "promo": {
        "task": "t_a5c9e9b71bf3",
        "manifest": "tools/promo-upload-manifest.json",
        "files": [
            ("dist/shots-promo/00-INDEX.md", "AgentDash-promo-INDEX.md"),
            ("dist/shots-promo/03-phone-launch.png", "AgentDash-promo-3-launch.png"),
            ("dist/shots-promo/04-phone-media.png", "AgentDash-promo-4-media.png"),
            ("dist/shots-promo/05-phone-speak.png", "AgentDash-promo-5-speak.png"),
            ("dist/shots-promo/02-phone-dashboard.png", "AgentDash-promo-2-dashboard.png"),
            ("dist/shots-promo/06-demo.mp4", "AgentDash-promo-demo.mp4"),
        ],
    },
    "promo2": {
        "task": "t_a5c9e9b71bf3",
        "manifest": "tools/promo2-upload-manifest.json",
        "files": [
            ("dist/shots-promo-v2/00-INDEX.md", "AgentDash-promo-v2-INDEX.md"),
            ("dist/shots-promo-v2/02-phone-hardware.png", "AgentDash-promo-v2-2-hardware.png"),
            ("dist/shots-promo-v2/03-phone-launch.png", "AgentDash-promo-v2-3-launch.png"),
            ("dist/shots-promo-v2/04-phone-media.png", "AgentDash-promo-v2-4-media.png"),
            ("dist/shots-promo-v2/05-phone-log.png", "AgentDash-promo-v2-5-speak.png"),
            ("dist/shots-promo-v2/06-demo.mp4", "AgentDash-promo-v2-demo.mp4"),
            ("dist/shots-promo-v2/07-ai-permission.png", "AgentDash-promo-v2-7-ai-permission.png"),
            ("dist/shots-promo-v2/08-settings.png", "AgentDash-promo-v2-8-settings.png"),
        ],
    },
    "promo3": {
        "task": "t_a5c9e9b71bf3",
        "manifest": "tools/promo3-upload-manifest.json",
        "files": [
            ("dist/shots-promo-v2/07-ai-permission.png", "AgentDash-AI-Permission-Popup.png"),
            ("dist/shots-promo-v2/08-settings.png", "AgentDash-Settings.png"),
            ("dist/shots-promo-v2/02-phone-hardware.png", "AgentDash-PC-Specs.png"),
            ("dist/shots-promo-v2/03-phone-launch.png", "AgentDash-Launch-Buttons.png"),
            ("dist/shots-promo-v2/04-phone-media.png", "AgentDash-Media-Control.png"),
            ("dist/shots-promo-v2/05-phone-log.png", "AgentDash-Event-Log.png"),
            ("dist/shots-promo-v2/09-pro-license.png", "AgentDash-Pro-License.png"),
        ],
    },
    # v1.29：手机端 100dvh/九宫格两个 bug 的修复版。小件先探平台健康，
    # 再 APK（57 KB），最后 47MB zip 和 32MB exe（D1 满时会在这一步停）。
    "v129": {
        "task": "t_a5c9e9b71bf3",
        "manifest": "tools/v129-upload-manifest.json",
        "files": [
            ("dist/latest.json", "AgentDash-v1.29-latest.json"),
            ("installer/AgentDash-Setup-v1.29.iss", "AgentDash-Setup-v1.29.iss"),
            ("apk/dist/agent-dash.apk", "AgentDash-v1.29.apk"),
            ("dist/AgentDash-PC-v1.29.zip", "AgentDash-PC-v1.29.zip"),
            ("installer/output/AgentDash-Setup-v1.29.exe", "AgentDash-Setup-v1.29.exe"),
        ],
    },
    # v1.30：Play 版交付件（AAB + 改动说明 + 测试记录），都是小件，
    # D1 满时也基本能过；普通版 APK/zip/exe 不重传（已交付的那批没动）。
    "play": {
        "task": "t_4e9f85fccd38",
        "manifest": "tools/play-upload-manifest.json",
        "files": [
            ("dist/AgentDash-v1.29-play-changes.md", "AgentDash-v1.29-play-changes.md"),
            ("dist/AgentDash-v1.29-play-test-record.md", "AgentDash-v1.29-play-test-record.md"),
            ("dist/AgentDash-v1.29.aab", "AgentDash-v1.29.aab"),
        ],
    },
    # v1.31：红线清理版（手机端两件 + 补丁说明）。v1.29 那两个包带着开发机内网地址，已作废。
    "v131": {
        "task": "t_4e9f85fccd38",
        "manifest": "tools/v131-upload-manifest.json",
        "files": [
            ("dist/AgentDash-v1.31-patch-note.md", "AgentDash-v1.31-patch-note.md"),
            ("dist/AgentDash-v1.31.apk", "AgentDash-v1.31.apk"),
            ("dist/AgentDash-v1.31.aab", "AgentDash-v1.31.aab"),
        ],
    },
    # v1.32：修 WebView 系统焦点高亮绿边（只重出手机端两件，说明见 LABOR 留言）
    "v132": {
        "task": "t_4e9f85fccd38",
        "manifest": "tools/v132-upload-manifest.json",
        "files": [
            ("dist/AgentDash-v1.32.apk", "AgentDash-v1.32.apk"),
            ("dist/AgentDash-v1.32.aab", "AgentDash-v1.32.aab"),
        ],
    },
    "v133": {
        "task": "t_4e9f85fccd38",
        "manifest": "tools/v133-upload-manifest.json",
        "files": [
            ("dist/AgentDash-v1.33.apk", "AgentDash-v1.33.apk"),
            ("dist/AgentDash-v1.33.aab", "AgentDash-v1.33.aab"),
            ("dist/AgentDash-PC-v1.33.zip", "AgentDash-PC-v1.33.zip"),
            ("installer/output/AgentDash-Setup-v1.33.exe", "AgentDash-Setup-v1.33.exe"),
            ("installer/AgentDash-Setup-v1.33.iss", "AgentDash-Setup-v1.33.iss"),
            ("dist/latest.json", "AgentDash-v1.33-latest.json"),
        ],
    },
    # v1.33b：重打版。第一版 zip/exe 打出来之后又补了包内 CHANGELOG（少了「规范补全」
    # 和「第二轮去敏」两节，且里面写了敏感字面被闸门拦下），重打重传，以这一版为准。
    "v133b": {
        "task": "t_4e9f85fccd38",
        "manifest": "tools/v133b-upload-manifest.json",
        "files": [
            ("dist/AgentDash-PC-v1.33.zip", "AgentDash-PC-v1.33.zip"),
            ("installer/output/AgentDash-Setup-v1.33.exe", "AgentDash-Setup-v1.33.exe"),
            ("dist/latest.json", "AgentDash-v1.33-latest.json"),
        ],
    },
    # v1.33c：zip 的分卷被 Cloudflare 1102 卡住时，先把 exe 和 latest.json 送上去
    # （大件失败即停会把后面的小件一起卡住 —— v1.20 那套就是这么拆开的）。
    "v133c": {
        "task": "t_4e9f85fccd38",
        "manifest": "tools/v133c-upload-manifest.json",
        "files": [
            ("installer/output/AgentDash-Setup-v1.33.exe", "AgentDash-Setup-v1.33.exe"),
            ("dist/latest.json", "AgentDash-v1.33-latest.json"),
        ],
    },
    # v1.48 · 安装器单（t_e3004049f59c）：小件先探平台健康，zip 居中，226MB 的 exe 最后。
    "v148": {
        "task": "t_e3004049f59c",
        "manifest": "tools/v148-upload-manifest.json",
        "files": [
            ("tools/v148-test-record.json", "AgentDash-v1.48-test-record.json"),
            ("installer/AgentDash-Setup-v1.48.iss", "AgentDash-Setup-v1.48.iss"),
            ("dist/latest.json", "AgentDash-v1.48-latest.json"),
            ("dist/AgentDash-PC-v1.48.zip", "AgentDash-PC-v1.48.zip"),
            ("dist/AgentDash-Setup-v1.48.exe", "AgentDash-Setup-v1.48.exe"),
        ],
    },
    # v1.48 · Play 拆分单（t_cc77ae2801dc）：两版 APK + AAB + 测试记录。
    "play148": {
        "task": "t_cc77ae2801dc",
        "manifest": "tools/play148-upload-manifest.json",
        "files": [
            ("tools/v148-test-record.json", "AgentDash-v1.48-test-record.json"),
            ("apk/dist/agent-dash-play.apk", "AgentDash-v1.48-play.apk"),
            ("apk/dist/agent-dash.apk", "AgentDash-v1.48-site.apk"),
            ("apk/dist/agent-dash-play.aab", "AgentDash-v1.48-play.aab"),
        ],
    },
    "v123": {
        "task": "t_a5c9e9b71bf3",
        "manifest": "tools/v123-upload-manifest.json",
        "files": [
            ("dist/latest.json", "AgentDash-v1.23-latest.json"),
            ("installer/AgentDash-Setup-v1.23.iss", "AgentDash-Setup-v1.23.iss"),
            ("dist/AgentDash-PC-v1.23.zip", "AgentDash-PC-v1.23.zip"),
            ("installer/output/AgentDash-Setup-v1.23.exe", "AgentDash-Setup-v1.23.exe"),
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
        sys.exit("用法: python tools/upload_resume.py v109|v110|v113|v115|v120|v121|promo|promo2|promo3|v123|v129|play|v131|v132|v133|v133b|v133c|v148|play148")
    raise SystemExit(main(sys.argv[1]))
