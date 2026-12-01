"""把仓库源码打成 zip（交给外部接手方/另一个 agent），**不含任何编译产物**。

和 `package_pc.py` 的区别：
  · `package_pc.py` 出的是「能直接跑的 Windows 分发包」（带 runtime、exe、APK）
  · 本脚本出的是「源码包」——只含 git 跟踪的文件，别人拿自己的 Python/工具链构建

用法：
    runtime/python/python.exe tools/package_src.py
    runtime/python/python.exe tools/package_src.py --out "D:/Desktop"
    runtime/python/python.exe tools/package_src.py --no-scan     # 调试用，正式交付不许加

产出：
    <out>/AgentDash-src-v<版本>.zip          # 默认 <out> = dist/
    若超过 20MB 自动分卷成 .zip.part01/.part02…（拼回：cat part* > 包.zip）

为什么用 `git ls-files` 而不是遍历目录：
    仓库里混着运行态（apps.json / license_state.json / logs / mic 录音）、
    构建产物（dist / apk/build / installer/staged）、以及随包 runtime（137MB）。
    只有 git 跟踪的才是「源码」，用清单最省事也最不容易漏。
"""
import argparse
import datetime
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCANNER = os.path.join(ROOT, "tools", "scan_private.py")
SPLIT = 20 * 1024 * 1024          # 每卷上限 20MB（对方要求的）

# 即使在 git 里，也绝不进源码包的东西。
# 加这里 = 改红线的一部分，必须有明确理由（密钥、运行态、私人数据）。
DENY = {
    "apk/keystore/debug.keystore",      # 签名私钥材料；接收方自己 keytool 生成
    "dashboard/apps.json",              # 运行态：本机 token + 私人桌面路径 + 启动器清单
    "dashboard/license_state.json",
    "dashboard/device_id.json",
    "tools/voucher_codes.txt",          # 兑换码明文
    # 本机专用的自启安装脚本：里面是本机的绝对路径（注册表 Run 项指向本机解释器），
    # 对接收方没有意义，删掉路径它又不工作了 —— 整个不发给外部。
    "install-watchdog-task.ps1",
}
DENY_SUFFIX = (".key", ".pem", ".pyc", ".pyo", ".log", ".pid")


def sh(args, cwd=ROOT):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True)


def tracked():
    out = sh(["git", "ls-files"]).stdout
    return [l for l in out.splitlines() if l.strip()]


def version():
    v = sh(["git", "describe", "--tags", "--abbrev=0"]).stdout.strip()
    if v.startswith("v"):
        return v[1:]
    try:
        return open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    except Exception:
        return "0.00"


def commit():
    return sh(["git", "rev-parse", "--short", "HEAD"]).stdout.strip()


def build(outdir):
    ver = version()
    top = "AgentDash-src-v%s" % ver
    os.makedirs(outdir, exist_ok=True)
    zpath = os.path.join(outdir, top + ".zip")

    files, skipped = [], []
    for rel in tracked():
        base = os.path.basename(rel)
        if rel in DENY or base in DENY or rel.lower().endswith(DENY_SUFFIX):
            skipped.append(rel)
            continue
        if not os.path.isfile(os.path.join(ROOT, rel)):
            skipped.append(rel + "（本地已不存在）")
            continue
        files.append(rel)

    manifest = [
        "AgentDash 源码包 · v%s" % ver,
        "生成时间 : %s" % datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "git 提交 : %s（tag v%s）" % (commit(), ver),
        "文件数   : %d" % len(files),
        "",
        "本包只含 git 跟踪的源码，不含编译产物（dist / apk/build / installer/staged / runtime）。",
        "构建步骤见包内 BUILD-LINUX.md（Linux）与 README.md（Windows 现状）。",
        "",
        "被有意排除：",
    ]
    manifest += ["  - " + s for s in sorted(skipped)] or ["  （无）"]
    manifest += ["", "文件清单（相对路径 / 字节数）："]
    total = 0
    for rel in files:
        n = os.path.getsize(os.path.join(ROOT, rel))
        total += n
        manifest.append("  %8d  %s" % (n, rel))

    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            z.write(os.path.join(ROOT, rel), top + "/" + rel)
        z.writestr(top + "/SOURCE-MANIFEST.txt", "\n".join(manifest) + "\n")

    print("- 源码文件: %d 个，原始 %s" % (len(files), human(total)))
    print("- 排除    : %d 项%s" % (len(skipped), ("（" + ", ".join(sorted(skipped)[:3]) + "…）") if skipped else ""))
    print("- 产出    : %s（%s）" % (zpath, human(os.path.getsize(zpath))))
    return zpath, ver, len(files), total


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0


def split_if_needed(zpath):
    size = os.path.getsize(zpath)
    if size <= SPLIT:
        return [zpath]
    parts, i, buf = [], 1, b""
    with open(zpath, "rb") as f:
        while True:
            chunk = f.read(SPLIT)
            if not chunk:
                break
            p = "%s.part%02d" % (zpath, i)
            with open(p, "wb") as g:
                g.write(chunk)
            parts.append(p)
            i += 1
    os.remove(zpath)
    print("- 分卷    : %d 卷（每卷 ≤ 20MB），拼回：cat %s.part* > %s"
          % (len(parts), os.path.basename(zpath), os.path.basename(zpath)))
    return parts


def scan(paths):
    if not os.path.isfile(SCANNER):
        print("! 找不到 tools/scan_private.py，拒绝出包")
        return False
    r = sh([sys.executable, SCANNER] + paths)
    tail = "\n".join((r.stdout or "").strip().splitlines()[-6:])
    print(tail)
    return r.returncode == 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--no-scan", action="store_true")
    a = ap.parse_args()

    zpath, ver, n, total = build(a.out)
    parts = split_if_needed(zpath)

    if not a.no_scan:
        print("- 红线扫描:")
        if not scan(parts):
            print("! 扫描未通过 —— 包已生成但**不许发**，先清干净再打。")
            return 2
    print("\n[OK] v%s 源码包就绪：%s" % (ver, ", ".join(os.path.basename(p) for p in parts)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
