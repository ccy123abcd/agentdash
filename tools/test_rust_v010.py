# -*- coding: utf-8 -*-
"""Rust r0.10 闸门：兑换码激活（只用临时假码/假清单，绝不碰真实激活码）。

  · 静态锁住 ed25519 验签、SHA-256 清单、激活接口、打包带清单/公钥；
  · 临时生成一把测试私钥签一个假码 hash 清单，让 Rust 在隔离目录里真激活一次；
  · 复验重复兑码被拒、假码格式被拒、状态文件里没有明文码；
  · 生产 voucher_manifest.json / dashboard/apps.json 一概不读写。
"""
import hashlib
import json
import os
import re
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
HTTP_PORT = 19995
FAKE_CODE = "AGENTDASH-2345-6789-ABCD"
FAKE_TOKEN = "gatefake token 123"
passed = [0]
failed = [0]


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("OK  " if ok else "FAIL", name, (" — " + detail) if detail else ""))
    (passed if ok else failed)[0] += 1


def http(path, token=FAKE_TOKEN, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"X-Token": token}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (HTTP_PORT, path), data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def wait_until(fn, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def summary():
    print("\nRESULT: %d PASS / %d FAIL" % (passed[0], failed[0]))
    sys.exit(1 if failed[0] else 0)


def main():
    print("=== Rust r0.10 兑换码激活闸门（假码/假清单） ===\n")
    chk("可执行文件存在", os.path.isfile(EXE))
    if not os.path.isfile(EXE):
        summary()
        return

    ver = open(os.path.join(RUST, "VERSION"), encoding="utf-8").read().strip()
    m = re.match(r"^r0\.(\d+)$", ver)
    chk("Rust 版本 >= r0.10", bool(m) and int(m.group(1)) >= 10, ver)

    cargo = open(os.path.join(RUST, "Cargo.toml"), encoding="utf-8").read()
    api = open(os.path.join(RUST, "src", "api.rs"), encoding="utf-8").read()
    lic = open(os.path.join(RUST, "src", "license.rs"), encoding="utf-8").read()
    pkg = open(os.path.join(RUST, "tools", "package_rust.py"), encoding="utf-8").read()
    chk("引入 ed25519-dalek + sha2", "ed25519-dalek" in cargo and "sha2" in cargo)
    chk("POST /api/license/activate 已接", '"/api/license/activate"' in api)
    chk("GET /api/license/status 不再写死 inactive", '"state":"inactive"' not in api)
    chk("只存 hash 不存明文码", 'VOUCHER-' in lic and 'code_hash' in lic)
    chk("打包带兑换清单与公钥", "voucher_manifest.json" in pkg and "voucher_pubkey.json" in pkg)

    # 确认假码不在生产已签清单里，避免误用真码
    sys.path.insert(0, os.path.join(ROOT, "dashboard"))
    import ed25519_pure
    real_manifest = json.load(open(os.path.join(ROOT, "dashboard", "voucher_manifest.json"), encoding="utf-8"))
    fake_hash = hashlib.sha256(FAKE_CODE.encode("utf-8")).hexdigest()
    chk("假码 hash 不在生产清单", fake_hash not in real_manifest["hashes"])

    seed = os.urandom(32)
    pub = ed25519_pure.public_key(seed)
    canonical = b"AgentDash-Voucher-v1\n" + json.dumps(
        {"v": 1, "hashes": [fake_hash]}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    sig = ed25519_pure.sign(canonical, seed)

    with tempfile.TemporaryDirectory(prefix="agentdash-r010-gate-") as tmp:
        dash = os.path.join(tmp, "dashboard")
        os.makedirs(dash, exist_ok=True)
        open(os.path.join(dash, "index.html"), "w", encoding="utf-8").write("<!doctype html><body>gate</body>")
        json.dump({"token": FAKE_TOKEN}, open(os.path.join(dash, "apps.json"), "w", encoding="utf-8"))
        json.dump({"v": 1, "alg": "Ed25519", "hashes": [fake_hash],
                   "sig": sig.hex()}, open(os.path.join(dash, "voucher_manifest.json"), "w", encoding="utf-8"))
        json.dump({"pub": pub.hex()}, open(os.path.join(dash, "voucher_pubkey.json"), "w", encoding="utf-8"))
        state_path = os.path.join(dash, "license_state.json")
        json.dump({"trial_start": int(time.time())}, open(state_path, "w", encoding="utf-8"))

        env = dict(os.environ)
        env.update({
            "AGENTDASH_RUST_PORT": str(HTTP_PORT),
            "AGENTDASH_DASHBOARD_DIR": dash,
            "AGENTDASH_RUST_LICENSE_STATE": state_path,
            "AGENTDASH_RUST_DISCOVER_PORT": "19996",
            "AGENTDASH_RUST_TRAY": "off",
            "AGENTDASH_RUST_NO_WATCHDOG": "1",
            "AGENTDASH_RUST_SINK": "off",
            "AGENTDASH_RUST_BRIDGE": "0",
        })
        log = open(os.path.join(tmp, "rust.log"), "wb")
        proc = subprocess.Popen([EXE], cwd=RUST, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            chk("测试服务就绪", wait_until(lambda: http("/api/ping")[0] == 200))
            st, body = http("/api/license/status")
            before = json.loads(body) if st == 200 else {}
            chk("激活前是试用态", st == 200 and before.get("state") == "trial", body[:160])
            chk("设备码 32 位", len(before.get("fp", "")) == 32, before.get("fp", ""))

            st, body = http("/api/license/activate", body={"code": FAKE_CODE})
            got = json.loads(body) if st == 200 else {}
            chk("假码激活成功", got.get("ok") is True, body[:240])
            chk("激活后状态为 activated", got.get("status", {}).get("state") == "activated")

            st, body = http("/api/license/activate", body={"code": FAKE_CODE})
            got2 = json.loads(body) if st == 200 else {}
            chk("同码二次兑换被拒", got2.get("code") == "already_used", body[:160])

            st, body = http("/api/license/activate", body={"code": "AGENTDASH-0000-0000-0000"})
            got3 = json.loads(body) if st == 200 else {}
            chk("格式/字符集错误被拒", got3.get("code") == "bad_code", body[:160])

            raw = open(state_path, encoding="utf-8").read()
            chk("状态文件无明文码", FAKE_CODE not in raw and "AGENTDASH-" not in raw)
            chk("状态文件只存 hash", fake_hash in raw)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
            log.close()
            time.sleep(0.2)

    after_manifest = json.load(open(os.path.join(ROOT, "dashboard", "voucher_manifest.json"), encoding="utf-8"))
    chk("生产清单未被改动", after_manifest["sig"] == real_manifest["sig"]
        and after_manifest["hashes"] == real_manifest["hashes"])

    prod_apps = open(os.path.join(ROOT, "dashboard", "apps.json"), encoding="utf-8").read()
    chk("生产 apps.json 未被写入假 token", FAKE_TOKEN not in prod_apps)

    scan_files = [
        os.path.join(RUST, "Cargo.toml"), os.path.join(RUST, "Cargo.lock"),
        os.path.join(RUST, "src", "license.rs"), os.path.join(RUST, "src", "api.rs"),
        os.path.join(RUST, "src", "main.rs"), os.path.join(RUST, "tools", "package_rust.py"),
        os.path.join(RUST, "VERSION"), os.path.join(RUST, "CHANGELOG.md"),
        os.path.join(RUST, "SPEC.md"), os.path.join(RUST, "BENCHMARK.md"),
        os.path.abspath(__file__),
    ]
    scan = subprocess.run([PYTHON, os.path.join(ROOT, "tools", "scan_private.py")] + scan_files,
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    chk("改动文件隐私扫描零命中", scan.returncode == 0 and "零命中" in scan.stdout,
        scan.stdout[-200:] + scan.stderr[-200:])

    summary()


if __name__ == "__main__":
    main()
