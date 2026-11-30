# -*- coding: utf-8 -*-
"""v1.16 回归测试：①手机端 hosts 并发崩溃修复；②设置页分组卡片布局。

背景（2026-11-29 真机崩溃）：
    FATAL EXCEPTION: mic-send
    java.lang.ArrayIndexOutOfBoundsException: length=1; index=1
        at MicService.ensureSocket(MicService.java:876)

    hosts 是 volatile String[]，主线程 setHosts() 会整组替换；后台发送线程
    先读 hosts.length、再读 hosts[i]，两次读的是不同数组 → 越界崩溃整个进程。
    电脑唤醒时必推新地址，所以每次唤醒几乎必然撞上，表现成"重启后连不上"。

本测试用源码断言把修复钉住，避免以后又改回多次读字段。
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APK = os.path.join(ROOT, "apk", "src", "com", "zombieold", "agentdash")
WEB = os.path.join(ROOT, "dashboard", "index.html")

ROWS = []


def check(name, cond, detail=""):
    ROWS.append((name, bool(cond), detail))
    print(("  [OK] " if cond else "  [FAIL] ") + name + (("  -> " + detail) if detail and not cond else ""))


def read(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


def strip_comments(src):
    """剔掉整行注释（// 与 * 开头），只对真实代码做结构断言。
    注释里提到旧写法是正常的（解释为什么要改），不能算残留。"""
    out = []
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("//") or s.startswith("*") or s.startswith("/*"):
            continue
        out.append(line)
    return "\n".join(out)


def ensure_socket_body(src, cls):
    """截出 ensureSocket() 的函数体文本"""
    i = src.find("private boolean ensureSocket()")
    if i < 0:
        return ""
    j = src.find("\n    private ", i + 10)
    return src[i:j if j > 0 else len(src)]


print("=" * 60)
print("v1.16 回归：手机端并发崩溃 + 设置页布局")
print("=" * 60)

mic_raw = read(os.path.join(APK, "MicService.java"))
cam_raw = read(os.path.join(APK, "CamService.java"))
mic = strip_comments(mic_raw)
cam = strip_comments(cam_raw)

print("\n== 1. ensureSocket 必须先快照 hosts ==")
for src, cls in ((mic, "MicService"), (cam, "CamService")):
    body = ensure_socket_body(src, cls)
    check("%s.ensureSocket 存在" % cls, bool(body))
    check("%s 用局部快照 String[] hs = hosts" % cls, "String[] hs = hosts;" in body)
    check("%s 遍历只用快照 hs[i]" % cls, "String h = hs[i];" in body)
    check("%s 不再直接读 hosts[i]" % cls, not re.search(r"hosts\[\s*i\s*\]", body))
    check("%s 长度来自快照 hs.length" % cls, "int n = hs.length;" in body)
    check("%s 起始下标做了越界兜底" % cls,
          "int start = (hostIdx >= 0 && hostIdx < n) ? hostIdx : 0;" in body)
    check("%s 失败文案用快照 hs[start]" % cls, '"连不上电脑 " + hs[start]' in body)

print("\n== 2. 全文件不得再有裸 hosts[下标] / % hosts.length ==")
for src, cls in ((mic, "MicService"), (cam, "CamService")):
    bare = [m for m in re.findall(r"hosts\[[^\]]+\]", src) if "hs[" not in m]
    check("%s 无裸 hosts[下标]" % cls, not bare, str(bare[:3]))
    check("%s 无 %% hosts.length" % cls, "% hosts.length" not in src)

print("\n== 3. failover / retry 分支也要快照 ==")
check("MicService failover 先取 hs", "String[] hs = hosts;" in mic and "failover -> " in mic)
check("MicService failover 判空后再取模", "if (hs.length > 0) hostIdx = (hostIdx + 1) % hs.length;" in mic)
check("CamService failover 判空后再取模", "if (hs.length > 0) hostIdx = (hostIdx + 1) % hs.length;" in cam)
check("CamService retry preferred 判空", 'host = hsP.length > 0 ? hsP[0] : "";' in cam)
check("CamService setHosts 用局部数组", "String[] nh = list.toArray(new String[0]);" in cam)

print("\n== 4. addHost 不能多次读 volatile 字段 ==")
check("MicService.addHost 用局部 cur",
      "String[] cur = hosts;" in mic and "System.arraycopy(cur, 0, nh, 1, cur.length);" in mic)
check("MicService.addHost 已加 synchronized", "private synchronized void addHost" in mic)

print("\n== 5. APK 版本与设置页布局 ==")
mf = read(os.path.join(ROOT, "apk", "AndroidManifest.xml"))
check("APK versionCode = 116", 'android:versionCode="116"' in mf)
check("APK versionName = 1.16", 'android:versionName="1.16"' in mf)
check("targetSdk 仍为 34（别升）", 'android:targetSdkVersion="34"' in mf)
check("minSdk 仍为 24", 'android:minSdkVersion="24"' in mf)

web = read(WEB)
check("设置页有 7 张分组卡片", web.count('class="setSec"') == 7,
      "实际 %d" % web.count('class="setSec"'))
check("分组标题 7 个", web.count('class="setSecHd"') == 7)
check("窄屏单列媒体查询存在", "@media (max-width: 720px)" in web)
check("快捷方式行图标放大到 30px", ".arow .icoWrap{width:30px;height:30px" in web)
check("快捷方式名称 12px", ".arow .an{font-size:12px" in web)
check("删除按钮命中区 >= 22px", "min-width:22px" in web)
check("输入框字号 11.5px", "font-size:11.5px;padding:9px 11px" in web)
check("选择弹窗自适应列宽", "repeat(auto-fill,minmax(158px,1fr))" in web)
check("选择弹窗项图标 28px", ".pitem .icoWrap{width:28px;height:28px" in web)

print("\n== 6. 中英文案齐（check_parity） ==")
sys.path.insert(0, os.path.join(ROOT, "dashboard"))
try:
    import i18n
    p = i18n.check_parity()
    check("zh/en 键完全对齐", all(not v for v in p.values()), str(p))
    for k in ("set_sec_look", "set_sec_net", "set_sec_upd", "set_sec_misc"):
        check("新增键 %s 双语都在" % k, k in i18n.UI_ZH and k in i18n.UI_EN)
except Exception as e:  # noqa
    check("i18n 可导入", False, repr(e))

PASS = sum(1 for _, ok, _ in ROWS if ok)
FAIL = len(ROWS) - PASS
print("\n" + "=" * 60)
print("%d passed, %d failed" % (PASS, FAIL))
if FAIL:
    for n, ok, d in ROWS:
        if not ok:
            print("  FAIL:", n, d)
sys.exit(1 if FAIL else 0)
