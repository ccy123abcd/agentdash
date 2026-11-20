# -*- coding: utf-8 -*-
"""AGENT 看板 APK 构建脚本（不用 Gradle，直接 aapt2 + javac + d8 + apksigner）

依赖：
  E:\\AndroidDev\\jdk   —— Temurin JDK 17
  E:\\AndroidDev\\sdk   —— Android SDK（build-tools;34.0.0 + platforms;android-34）
产物：
  E:\\Projects\\agentdash\\apk\\dist\\agent-dash.apk
"""
import glob
import os
import shutil
import subprocess
import sys
import zipfile

APK_DIR = os.path.dirname(os.path.abspath(__file__))
DEV = r"E:\AndroidDev"
# v0.48：允许用环境变量把中间产物/输出放到别处，避免每次编译都清空
# apk/build 与 apk/dist（在受限环境里 rmtree 会被安全策略拦下）。
BUILD = os.environ.get("AGENTDASH_BUILD_DIR") or os.path.join(APK_DIR, "build")
DIST = os.environ.get("AGENTDASH_DIST_DIR") or os.path.join(APK_DIR, "dist")
PKG = "com.zombieold.agentdash"
MIN_API = "24"


def find_jdk():
    for pat in (os.path.join(DEV, "jdk", "bin", "javac.exe"),
                os.path.join(DEV, "jdk", "jdk-*", "bin", "javac.exe")):
        hits = glob.glob(pat)
        if hits:
            return os.path.dirname(hits[0])
    sys.exit("[x] 找不到 JDK，先跑 setup.py")


def find_sdk():
    bt = sorted(glob.glob(os.path.join(DEV, "sdk", "build-tools", "*")))
    if not bt:
        sys.exit("[x] 找不到 build-tools，先跑 setup.py")
    plat = sorted(glob.glob(os.path.join(DEV, "sdk", "platforms", "android-*")))
    if not plat:
        sys.exit("[x] 找不到 platform，先跑 setup.py")
    return bt[-1], os.path.join(plat[-1], "android.jar")


JAVA_HOME = os.path.dirname(find_jdk())
BT, ANDROID_JAR = find_sdk()
JAVAC = os.path.join(JAVA_HOME, "bin", "javac.exe")
KEYTOOL = os.path.join(JAVA_HOME, "bin", "keytool.exe")
AAPT2 = os.path.join(BT, "aapt2.exe")
ZIPALIGN = os.path.join(BT, "zipalign.exe")
APKSIGNER = os.path.join(BT, "apksigner.bat")
D8 = os.path.join(BT, "d8.bat")

ENV = dict(os.environ, JAVA_HOME=JAVA_HOME, PATH=JAVA_HOME + "\\bin;" + os.environ["PATH"])


def run(args, what):
    print(f"\n>>> {what}", flush=True)
    print("    " + " ".join(args[:6]) + (" ..." if len(args) > 6 else ""), flush=True)
    p = subprocess.run(args, capture_output=True, text=True, env=ENV, errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        print(out[-3000:], flush=True)
        sys.exit(f"[x] {what} 失败，退出码 {p.returncode}")
    if out.strip():
        print("\n".join("    " + ln for ln in out.strip().splitlines()[-6:]), flush=True)


def main():
    for d in (BUILD, DIST):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)

    # 1. 资源编译
    res_zip = os.path.join(BUILD, "res.zip")
    run([AAPT2, "compile", "--dir", os.path.join(APK_DIR, "res"), "-o", res_zip],
        "aapt2 compile（资源）")

    # 2. 链接资源 + 清单 → base.apk（还没有 dex）
    base_apk = os.path.join(BUILD, "base.apk")
    run([AAPT2, "link", "-o", base_apk,
         "-I", ANDROID_JAR,
         "--manifest", os.path.join(APK_DIR, "AndroidManifest.xml"),
         "--min-sdk-version", MIN_API,
         "--target-sdk-version", "34",
         "--auto-add-overlay",
         res_zip],
        "aapt2 link（清单+资源打包）")

    # 3. javac
    classes = os.path.join(BUILD, "classes")
    os.makedirs(classes, exist_ok=True)
    srcs = glob.glob(os.path.join(APK_DIR, "src", "**", "*.java"), recursive=True)
    run([JAVAC, "-encoding", "UTF-8", "-source", "8", "-target", "8", "-nowarn",
         "-bootclasspath", ANDROID_JAR, "-d", classes] + srcs,
        f"javac（{len(srcs)} 个源文件）")

    # 4. d8 → classes.dex
    dex_dir = os.path.join(BUILD, "dex")
    os.makedirs(dex_dir, exist_ok=True)
    class_files = glob.glob(os.path.join(classes, "**", "*.class"), recursive=True)
    run([D8, "--lib", ANDROID_JAR, "--min-api", MIN_API, "--output", dex_dir] + class_files,
        "d8（转 dex）")
    dex = os.path.join(dex_dir, "classes.dex")
    if not os.path.exists(dex):
        sys.exit("[x] d8 没产出 classes.dex")

    # 5. 把 classes.dex 塞进 base.apk
    unsigned = os.path.join(BUILD, "unsigned.apk")
    with zipfile.ZipFile(base_apk) as zin, zipfile.ZipFile(unsigned, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.write(dex, "classes.dex")
    print(f"\n>>> 合并 dex  {os.path.getsize(unsigned) / 1024:.0f} KB", flush=True)

    # 6. zipalign
    aligned = os.path.join(BUILD, "aligned.apk")
    run([ZIPALIGN, "-f", "-p", "4", unsigned, aligned], "zipalign（4 字节对齐）")

    # 7. debug keystore（放在 build 外面，保证每次签名一致，能覆盖安装）
    ks_dir = os.path.join(APK_DIR, "keystore")
    os.makedirs(ks_dir, exist_ok=True)
    ks = os.path.join(ks_dir, "debug.keystore")
    if not os.path.exists(ks):
        run([KEYTOOL, "-genkeypair", "-keystore", ks, "-storepass", "android",
             "-keypass", "android", "-alias", "androiddebugkey",
             "-dname", "CN=Android Debug,O=Android,C=US",
             "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000"],
            "keytool（生成签名证书）")

    # 8. 签名
    out_apk = os.path.join(DIST, "agent-dash.apk")
    run([APKSIGNER, "sign", "--ks", ks, "--ks-pass", "pass:android",
         "--key-pass", "pass:android", "--out", out_apk, aligned],
        "apksigner（签名）")
    run([APKSIGNER, "verify", out_apk], "apksigner verify（校验）")

    print(f"\n[OK] {out_apk}  {os.path.getsize(out_apk) / 1024:.0f} KB", flush=True)


if __name__ == "__main__":
    main()
