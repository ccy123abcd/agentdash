# -*- coding: utf-8 -*-
"""Fetch the pinned third-party dependency used by the AgentDash Setup exe.

The OBS installer is downloaded at **build time**, not at install time:
end users get one exe and are never asked to download anything themselves.

Run from anywhere:
    runtime/python/python.exe installer/fetch_deps.py

The SHA-256 below comes from the official GitHub release asset metadata for
OBS Studio 33.0.3.  If a download does not match, it is deleted and the build
must stop -- never silently ship a different binary.
"""
import hashlib
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEPS = os.path.join(HERE, "deps")

DEPENDENCIES = [
    {
        "name": "OBS Studio Windows x64 installer",
        "file": "OBS-Studio-33.0.3-Windows-x64-Installer.exe",
        "url": "https://cdn-fastly.obsproject.com/downloads/OBS-Studio-33.0.3-Windows-x64-Installer.exe",
        "sha256": "700be33c01468c2a1e43820bbcc49ba914f570f0f82250022bb680fba43b2a67",
        "size": 193809816,
    },
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def valid(path, dep):
    return (os.path.isfile(path) and os.path.getsize(path) == dep["size"]
            and sha256(path) == dep["sha256"])


def fetch(dep):
    os.makedirs(DEPS, exist_ok=True)
    path = os.path.join(DEPS, dep["file"])
    if valid(path, dep):
        print("[OK] already present:", dep["file"])
        return path
    tmp = path + ".part"
    if os.path.exists(tmp):
        os.remove(tmp)
    print("downloading", dep["name"], "...", flush=True)
    req = urllib.request.Request(dep["url"], headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    })
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
    if not valid(tmp, dep):
        if os.path.exists(tmp):
            os.remove(tmp)
        sys.exit("[x] %s 下载校验失败（大小或 sha256 不符）" % dep["name"])
    os.replace(tmp, path)
    print("[OK] verified:", dep["file"], sha256(path))
    return path


def main():
    for dep in DEPENDENCIES:
        fetch(dep)


if __name__ == "__main__":
    main()
