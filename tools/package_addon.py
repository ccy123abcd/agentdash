#!/usr/bin/env python3
"""Build the RustyFiles add-on package (free core only, Apache-2.0).

Output: <out-dir>/agentdash-<version>-x64.zip with `agentdash.exe` at the zip top
level and its runtime files beside it, plus a `.sha256` file and a summary JSON.

The file list is explicit (allow-list) so no Python files, Pro camera/microphone
code or resources, tokens, keys, logs or user data can ever leak into the zip.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (source path relative to repo root, archive name)
STATIC_FILES = [
    ("dashboard/index.html", "dashboard/index.html"),
    ("dashboard/onboarding.html", "dashboard/onboarding.html"),
    ("dashboard/addon.js", "dashboard/addon.js"),
    ("dashboard/manifest.json", "dashboard/manifest.json"),
    ("dashboard/keys.html", "dashboard/keys.html"),
    ("dashboard/icons/app-192.png", "dashboard/icons/app-192.png"),
    ("dashboard/icons/app-512.png", "dashboard/icons/app-512.png"),
    ("dashboard/icons/hermes.png", "dashboard/icons/hermes.png"),
    ("dashboard/icons/obs.png", "dashboard/icons/obs.png"),
    ("dashboard/icons/reddit.png", "dashboard/icons/reddit.png"),
    ("dashboard/icons/wechat.png", "dashboard/icons/wechat.png"),
    ("dashboard/icons/youtube.png", "dashboard/icons/youtube.png"),
    ("dashboard/icons/zoom.png", "dashboard/icons/zoom.png"),
    ("rust/assets/ui_en.json", "assets/ui_en.json"),
    ("rust/assets/ui_zh.json", "assets/ui_zh.json"),
    ("rust/assets/tts_en.json", "assets/tts_en.json"),
    ("rust/assets/tts_zh.json", "assets/tts_zh.json"),
    ("LICENSE", "LICENSE"),
    ("VERSION", "VERSION"),
    ("ADDON_VERSION", "ADDON_VERSION"),
    ("store/README-ADDON.txt", "README-ADDON.txt"),
]

FORBIDDEN_SUBSTRINGS = [
    ".py", ".pyc", ".apk", "platform-tools", "apps.json", "license_state",
    "voucher_manifest", "voucher_pubkey", "bridge", "zoomcam", "vbcable",
    "vb-cable", "obs-studio", "adb.exe", ".log", ".tmp", "token",
]

FORBIDDEN_EXT = (".py", ".pyc", ".apk", ".log", ".tmp", ".bak", ".jsonl")


def read_text(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip()


def cargo_version():
    txt = read_text(os.path.join(ROOT, "rust", "Cargo.toml"))
    m = re.search(r'(?m)^\s*version\s*=\s*"([^"]+)"', txt)
    if not m:
        raise SystemExit("cannot read version from rust/Cargo.toml")
    return m.group(1)


def check_versions():
    versions = {
        "ADDON_VERSION": read_text(os.path.join(ROOT, "ADDON_VERSION")),
        "VERSION": read_text(os.path.join(ROOT, "VERSION")),
        "rust/VERSION": read_text(os.path.join(ROOT, "rust", "VERSION")),
        "rust/Cargo.toml": cargo_version(),
    }
    uniq = set(versions.values())
    if len(uniq) != 1:
        raise SystemExit("version mismatch: %r" % versions)
    ver = uniq.pop()
    if not re.fullmatch(r"\d+(\.\d+){1,3}", ver):
        raise SystemExit("version must be digits and dots: %r" % ver)
    return ver


def audit_names(names):
    bad = []
    for n in names:
        low = n.lower()
        if low.endswith(FORBIDDEN_EXT):
            bad.append((n, "forbidden extension"))
            continue
        for sub in FORBIDDEN_SUBSTRINGS:
            if sub in low:
                bad.append((n, "contains %r" % sub))
                break
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=os.path.join(ROOT, "rust", "target", "release", "agentdash.exe"))
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "dist-addon"))
    ap.add_argument("--entry-url-base", default="",
                    help="release download URL base, e.g. https://github.com/<owner>/<repo>/releases/download/v0.1.0")
    ap.add_argument("--entry-out", default="",
                    help="optional path to write addons.json entry draft with real sha256/size")
    ap.add_argument("--author", default="")
    ap.add_argument("--source", default="https://github.com/OWNER/REPO/tree/addon/rustyfiles",
                    help="source URL written into the addons.json entry draft")
    args = ap.parse_args()

    ver = check_versions()
    if not os.path.isfile(args.exe):
        raise SystemExit("exe not found: %s (run cargo build --release --locked --features addon)" % args.exe)

    entries = []  # (archive name, source path or bytes, mode)
    entries.append(("agentdash.exe", args.exe, 0o755))
    for rel, arc in STATIC_FILES:
        src = os.path.join(ROOT, rel)
        if not os.path.isfile(src):
            raise SystemExit("missing required file: %s" % rel)
        entries.append((arc, src, 0o644))

    names = [e[0] for e in entries]
    bad = audit_names(names)
    if bad:
        raise SystemExit("package audit failed: %r" % bad)

    os.makedirs(args.out_dir, exist_ok=True)
    zip_name = "agentdash-%s-x64.zip" % ver
    zip_path = os.path.join(args.out_dir, zip_name)

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arc, src, mode in sorted(entries, key=lambda e: e[0]):
            zi = zipfile.ZipInfo(arc, date_time=(2020, 1, 1, 0, 0, 0))
            zi.external_attr = (mode & 0xFFFF) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            with open(src, "rb") as f:
                zf.writestr(zi, f.read())

    data = open(zip_path, "rb").read()
    sha = hashlib.sha256(data).hexdigest()
    size = len(data)
    with open(zip_path + ".sha256", "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  %s\n" % (sha, zip_name))

    summary = {
        "version": ver,
        "zip": zip_path,
        "zip_name": zip_name,
        "size": size,
        "sha256": sha,
        "files": sorted(names),
    }

    if args.entry_out:
        if not args.entry_url_base:
            raise SystemExit("--entry-out requires --entry-url-base")
        base = args.entry_url_base.rstrip("/")
        entry = {
            "id": "agentdash",
            "name": "AgentDash",
            "version": ver,
            "license": "Apache-2.0",
            "by": "community",
            "author": args.author,
            "experimental": True,
            "source": args.source,
            "files": {
                "x64": {
                    "url": "%s/%s" % (base, zip_name),
                    "sha256": sha,
                    "size": size,
                }
            },
            "uninstall": "--uninstall",
            "icon": "%s/agentdash-256.png" % base,
            "summary": "Windows PC dashboard + Android phone companion (free core).",
            "description": "AgentDash shows CPU, GPU, memory, disk, network, temperatures, processes and a quick app launcher on your Windows PC and mirrors the same dashboard on a paired Android phone. This add-on package contains the free core only; Pro camera and voice streaming are not included.",
            "usage": "1. Install the AgentDash Android phone app first: scan the QR code on the setup page (opens https://aivaultpro.com/agentdash-download) or connect the phone over USB and click Install via USB. The phone app is required before pairing. 2. Connect the phone and the PC on the same Wi-Fi network, or enable USB tethering on the phone. 3. Open the phone app, click Open pairing window on the PC setup page, then approve the pairing request on the PC. 4. Use the free dashboard on the PC and phone. 5. Optional Pro camera/voice features are not included in this add-on package; get them from the official site https://aivaultpro.com/agentdash-download",
            "screenshots": [
                "%s/screenshot-1.png" % base,
                "%s/screenshot-2.png" % base,
                "%s/screenshot-3.png" % base,
            ],
        }
        with open(args.entry_out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(entry, f, indent=2, ensure_ascii=False)
            f.write("\n")
        summary["entry_out"] = args.entry_out

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    sys.exit(main())
