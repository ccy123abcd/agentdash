# -*- coding: utf-8 -*-
"""AGENT 看板 APK 构建脚本（不用 Gradle，直接 aapt2 + javac + d8 + apksigner）

依赖：
  <工具链目录>\\jdk   —— Temurin JDK 17
  <工具链目录>\\sdk   —— Android SDK（build-tools;34.0.0 + platforms;android-34）
  <工具链目录>\\bundletool\\bundletool.jar —— 只有 --play 出 AAB 时才需要
用法：
  python apk/build.py           普通版 → dist/agent-dash.apk
  python apk/build.py --play    Play 版 → dist/agent-dash-play.apk + dist/agent-dash-play.aab
  python apk/build.py --play --no-aab   只出 Play 版 APK（装机自测，不拼 AAB）
产物：
  <项目根>\\apk\\dist\\
"""
import glob
import io
import os
import shutil
import subprocess
import sys
import zipfile

APK_DIR = os.path.dirname(os.path.abspath(__file__))
DEV = os.environ.get("AGENTDASH_TOOLCHAIN_DIR") or r"<工具链目录>"
# v0.48：允许用环境变量把中间产物/输出放到别处，避免每次编译都清空
# apk/build 与 apk/dist（在受限环境里 rmtree 会被安全策略拦下）。
BUILD = os.environ.get("AGENTDASH_BUILD_DIR") or os.path.join(APK_DIR, "build")
DIST = os.environ.get("AGENTDASH_DIST_DIR") or os.path.join(APK_DIR, "dist")
PKG = "com.agentdash.app"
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
JAVA = os.path.join(JAVA_HOME, "bin", "java.exe")
JARSIGNER = os.path.join(JAVA_HOME, "bin", "jarsigner.exe")
# v1.30：AAB 用 bundletool 组装/校验。本机没有 Gradle，只能手工拼 base 模块。
# 放在 <工具链目录> 下（和 jdk/sdk 同级，不进仓库、不随包分发）。
BUNDLETOOL = os.path.join(DEV, "bundletool", "bundletool.jar")

ENV = dict(os.environ, JAVA_HOME=JAVA_HOME, PATH=JAVA_HOME + "\\bin;" + os.environ["PATH"])


def run(args, what, cwd=None):
    print(f"\n>>> {what}", flush=True)
    print("    " + " ".join(args[:6]) + (" ..." if len(args) > 6 else ""), flush=True)
    p = subprocess.run(args, capture_output=True, text=True, env=ENV, errors="replace",
                       cwd=cwd)
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        print(out[-3000:], flush=True)
        sys.exit(f"[x] {what} 失败，退出码 {p.returncode}")
    if out.strip():
        print("\n".join("    " + ln for ln in out.strip().splitlines()[-6:]), flush=True)


def write_build_flags(play):
    """v1.30：生成 BuildFlags.java —— 普通版 / Play 版**唯一**的代码差异来源。

    用户要求「一处开关控制，禁止手动改两份代码」。所以 BuildFlags 不进仓库、
    每次编译由脚本按 --play 生成；源码里只出现 BuildFlags.PLAY 这一个引用。
    """
    gen = os.path.join(BUILD, "gen", *PKG.split("."))
    os.makedirs(gen, exist_ok=True)
    path = os.path.join(gen, "BuildFlags.java")
    with open(path, "w", encoding="utf-8") as f:
        f.write("package %s;\n\n"
                "public final class BuildFlags {\n"
                "    private BuildFlags() {}\n"
                "    /** true = Play 版（无站外付费入口）。由 apk/build.py 生成，勿手改。 */\n"
                "    public static final boolean PLAY = %s;\n}\n"
                % (PKG, "true" if play else "false"))
    return path


def write_manifest(play):
    """v1.48：按构建变体出清单 —— Play 版剔除应用内更新相关声明。

    源码只有一份 AndroidManifest.xml，用成对标记圈出"只有网站 APK 才要"的块：
        <!-- AGENTDASH:PLAY_STRIP_BEGIN --> ... <!-- AGENTDASH:PLAY_STRIP_END -->
    Play 版编译时把标记内（含标记）整段删掉，另存一份到 build/ 下再交给 aapt2。
    产物写在 build/ 里、按相对路径传给 aapt2，避免绝对路径被记进资源表
    （v1.31 那条红线：aapt2 会记录资源源路径）。
    """
    src = os.path.join(APK_DIR, "AndroidManifest.xml")
    with io.open(src, encoding="utf-8") as f:
        text = f.read()
    if not play:
        return "AndroidManifest.xml"
    begin, end = "<!-- AGENTDASH:PLAY_STRIP_BEGIN -->", "<!-- AGENTDASH:PLAY_STRIP_END -->"
    while begin in text:
        i = text.index(begin)
        j = text.index(end, i) + len(end)
        text = text[:i] + text[j:]
    # 注释里提到权限名没关系（注释不进二进制），要保证的是**声明元素**被删干净
    assert 'android:name="android.permission.REQUEST_INSTALL_PACKAGES"' not in text, \
        "Play 清单里还留着 REQUEST_INSTALL_PACKAGES 声明"
    out = os.path.join(BUILD, "manifest-play.xml")
    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    rel = os.path.relpath(out, APK_DIR)
    return rel if not rel.startswith("..") else out


def build_aab(proto_apk, dex, out_aab):
    """v1.30：手工组装 AAB 的 base 模块（本机没有 Gradle）。

    AAB 里的 base 模块就是一个固定布局的 zip：
        manifest/AndroidManifest.xml   ← aapt2 --proto-format 产出的 **proto 二进制**清单
        resources.pb                   ← aapt2 --proto-format 产出的 **proto 二进制**资源表
        res/...                        ← 资源文件原样
        dex/classes.dex
    这里只拼模块 zip，再交给 `bundletool build-bundle` 补 BundleConfig.pb 并套上
    `base/` 前缀 —— 手写 BundleConfig.pb（protobuf 二进制）太容易错，不自己造。
    """
    if not os.path.exists(BUNDLETOOL):
        sys.exit("[x] 找不到 bundletool：%s（AAB 需要它组装/校验）" % BUNDLETOOL)
    module_zip = os.path.join(BUILD, "base-module.zip")
    with zipfile.ZipFile(proto_apk) as zin, \
            zipfile.ZipFile(module_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            n = item.filename
            if n == "AndroidManifest.xml":
                zout.writestr("manifest/AndroidManifest.xml", zin.read(n))
            elif n == "resources.pb":
                zout.writestr("resources.pb", zin.read(n))
            elif n.startswith("res/"):
                zout.writestr(n, zin.read(n))
        zout.write(dex, "dex/classes.dex")
    # v1.43：bundletool 1.18+ 默认拒绝覆盖已存在的 .aab。用户红线是「旧产物不删」，
    # 所以不能先删旧包再生成；这里显式 --overwrite，让新版本覆盖同名输出文件，
    # dist 里的其它历史版本仍原样保留。
    run([JAVA, "-jar", BUNDLETOOL, "build-bundle",
         "--modules", module_zip, "--output", out_aab, "--overwrite"],
        "bundletool build-bundle（拼 AAB）")
    # validate 会真解析一遍 proto 清单/资源表，比自己看文件大小靠谱
    run([JAVA, "-jar", BUNDLETOOL, "validate", "--bundle=" + out_aab],
        "bundletool validate（校验 AAB 结构）")
    return out_aab


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--play", action="store_true",
                    help="Play 版构建变体：UA 带 play/1，电脑端摘掉站外付费入口；同时产出 AAB")
    ap.add_argument("--no-aab", action="store_true",
                    help="Play 版只出 APK（装机自测用），不拼 AAB")
    a = ap.parse_args()
    # v1.33：**不再整个清空 dist**。原来每次编译都 `rmtree(apk/dist)`，把上一版产物一起删掉 ——
    # 今天 v1.29 的 APK 就是这样只剩 zip 里那一份，回滚差点没料（用户问「你怎么一直删东西」就是这来的）。
    # 现在只清中间目录，输出文件按名覆盖：旧产物原样留着，随时能回退。
    shutil.rmtree(BUILD, ignore_errors=True)
    os.makedirs(BUILD, exist_ok=True)
    os.makedirs(DIST, exist_ok=True)

    # 0. v1.30：按构建变体生成 BuildFlags.java —— 普通版/Play 版唯一的代码差异
    flags = write_build_flags(a.play)
    manifest = write_manifest(a.play)
    print(f"\n>>> 构建变体  {'Play 版（UA 带 play/1，无站外付费入口）' if a.play else '普通版'}",
          flush=True)

    # 1. 资源编译
    # v1.31：cwd 设成 apk 目录、路径全部写相对 —— aapt2 会把**资源源路径**记进
    # resources.pb / resources.arsc，用绝对路径就把 `<项目根>\...` 一起打进包了
    # （红线扫描抓到的第一处就是它）。相对路径记下来是 `res/...`，干净。
    res_zip = os.path.join(BUILD, "res.zip")
    run([AAPT2, "compile", "--dir", "res", "-o", res_zip],
        "aapt2 compile（资源）", cwd=APK_DIR)

    # 2. 链接资源 + 清单 → base.apk（还没有 dex）
    base_apk = os.path.join(BUILD, "base.apk")
    run([AAPT2, "link", "-o", base_apk,
         "-I", ANDROID_JAR,
         "--manifest", manifest,
         "--min-sdk-version", MIN_API,
         "--target-sdk-version", "36",
         "--auto-add-overlay",
         res_zip],
        "aapt2 link（清单+资源打包）", cwd=APK_DIR)

    # 2b. v1.30：AAB 需要 proto 格式的清单/资源表，单独再 link 一份（普通 APK 用不上）
    proto_apk = None
    if a.play and not a.no_aab:
        proto_apk = os.path.join(BUILD, "proto.apk")
        run([AAPT2, "link", "--proto-format", "-o", proto_apk,
             "-I", ANDROID_JAR,
             "--manifest", manifest,
             "--min-sdk-version", MIN_API,
             "--target-sdk-version", "36",
             "--auto-add-overlay",
             res_zip],
            "aapt2 link --proto-format（AAB 用的 proto 资源）", cwd=APK_DIR)

    # 3. javac
    classes = os.path.join(BUILD, "classes")
    os.makedirs(classes, exist_ok=True)
    srcs = glob.glob(os.path.join(APK_DIR, "src", "**", "*.java"), recursive=True)
    srcs.append(flags)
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
    out_apk = os.path.join(DIST, "agent-dash-play.apk" if a.play else "agent-dash.apk")
    run([APKSIGNER, "sign", "--ks", ks, "--ks-pass", "pass:android",
         "--key-pass", "pass:android", "--out", out_apk, aligned],
        "apksigner（签名）")
    run([APKSIGNER, "verify", out_apk], "apksigner verify（校验）")

    print(f"\n[OK] {out_apk}  {os.path.getsize(out_apk) / 1024:.0f} KB", flush=True)

    # 9. v1.30：Play 版额外产 AAB（上架 Google Play 用）
    out_aab = None
    if proto_apk:
        out_aab = os.path.join(DIST, "agent-dash-play.aab")
        build_aab(proto_apk, dex, out_aab)
        # AAB 必须用 jarsigner 做 JAR 签名才能传 Play；bundletool 只负责结构不负责签名。
        # 这里用和 APK 同一把 debug 证书 —— 上架后 Play App Signing 会用 Google 自己的钥匙
        # 重签，所以最终装机签名与网站 APK 必然不同（换版要重装一次，见交付说明）。
        run([JARSIGNER, "-keystore", ks, "-storepass", "android",
             "-keypass", "android", out_aab, "androiddebugkey"],
            "jarsigner（给 AAB 签名）")
        print(f"[OK] {out_aab}  {os.path.getsize(out_aab) / 1024:.0f} KB", flush=True)

    # 10. v1.31：隐私红线闸门 —— 交付件里不许有开发机的 IP / 路径 / token。
    # 用户 2026-11-30 定为红线：写死的 FALLBACK_IP 从 v0.06 一路发到 v1.29，
    # 每个 APK 都带着开发机的 WLAN 地址。常量是编译进 dex 的，发出去收不回来，
    # 所以只能在这里拦：命中就 sys.exit，不出包。
    scanner = os.path.join(os.path.dirname(APK_DIR), "tools", "scan_private.py")
    if os.path.isfile(scanner):
        run([sys.executable, scanner, out_apk] + ([out_aab] if out_aab else []),
            "隐私红线扫描（命中就不许发）")


if __name__ == "__main__":
    main()
