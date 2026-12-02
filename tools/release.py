# -*- coding: utf-8 -*-
"""v0.33：发版收尾一条命令（把 RELEASE.md 的五步变成可执行的检查）。

为什么要有这个脚本：版本号 / CHANGELOG / tag / push 这四件事全靠脑子记，
一忙就漏（漏了就等于这一版没发）。脚本只做「机械部分」，写什么内容仍由人决定。

用法：
  runtime/python/python.exe tools/release.py                  # 只看下一步该做什么（不改文件）
  runtime/python/python.exe tools/release.py --msg "fix(x): ..."   # 写 CHANGELOG 存根 + 提交 + 打 tag + push
  runtime/python/python.exe tools/release.py --msg "..." --no-push  # 不推裸仓库

约定（与 RELEASE.md 一致）：
  · 版本号只加不减，从 git tag 推下一个 vX.YZ（+0.01）
  · CHANGELOG 标题 `## v上一版 → v本版 · YYYY-MM-DD`（写明这一节的增量区间，
    例如 `## v0.35 → v0.36 · 2026-11-10`，一眼看出是哪两版之间的改动）
  · commit message 前缀 `[vX.YZ]`
  · 运行态文件永不入库
"""
import argparse
import datetime
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 运行态 / 产物，永远不该进提交。
# apps.json 即使在产品版也是"首启可写的运行态"：server.py 会生成随机 token
# 写回去，所以绝不能随版本提交（否则某个开发者本机跑过一次，真实 token 就入库了）。
# 干净的出厂模板只在 v0.46F 导入那次手工提交，之后靠 package_pc.py 的 CLEAN_CFG 生成。
RUNTIME = {
    "dashboard/apps.json",
    "dashboard/license_state.json",
    "dashboard/license_state.json.bak",
    "dashboard/device_id.json",
    "dashboard/device_id.json.bak",
    "zoomcam/zoomcam.pid",
}


def git(*args, check=True, strip=True):
    r = subprocess.run(("git",) + args, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        sys.exit("git %s 失败：%s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    out = r.stdout or ""
    return out.strip() if strip else out


def latest_tag():
    try:
        return git("describe", "--tags", "--abbrev=0")
    except SystemExit:
        return ""


def next_version(tag):
    # v0.46 起曾用 vX.YZF（FORMAL）后缀区分正式线；v0.52 起取消后缀 ——
    # 自用版已退役，全项目只剩这一条版本线，不再需要 F 标记。
    # 兼容旧 tag（带不带后缀都能推下一版）。
    m = re.match(r"v(\d+)\.(\d+)([A-Z]?)$", tag or "")
    if not m:
        sys.exit("最新 tag 不是 vX.YZ 或 vX.YZF 形式（当前 %r），先手工确认版本号" % tag)
    return "v%s.%02d" % (m.group(1), int(m.group(2)) + 1)


def dirty_files():
    # 不能先 strip 再切片：porcelain 的第一列是空格，strip 会把状态位吃掉。
    out = git("status", "--porcelain", strip=False)
    files = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        p = line[3:].strip().strip('"')
        # v1.39：git status --porcelain 把重命名显示成 `旧路径 -> 新路径`。
        # 直接把整串交给 `git add --` 会报 pathspec 不匹配（本版改名时踩到）。
        # 取箭头右侧的真实路径才是可以 stage 的文件。
        if " -> " in p:
            p = p.split(" -> ", 1)[1].strip().strip('"')
        files.append(p)
    return files


def sync_readme_version(ver, msg, real):
    """v1.27：README 进度表必须跟版本同步。

    人工维护漏了 v1.19~v1.25 六版（CHANGELOG/VERSION 一直在更，README 停在 v1.18）。
    这是用户明确要求的「版本都要同步更新，不能偷懒」——所以由发版脚本自动追加一行，
    不再依赖人记得。表头找不到/已存在同版本行都安全跳过，不重写既有内容。
    """
    p = os.path.join(ROOT, "README.md")
    if not os.path.isfile(p):
        return
    raw = open(p, "r", encoding="utf-8", newline="").read()
    nl = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    head = "| 版本 | 内容 | 状态 / 待办 |"
    try:
        h = next(i for i, l in enumerate(lines) if l.strip() == head)
    except StopIteration:
        print("README 版本表未找到，请人工检查（未自动同步）")
        return
    if any(l.startswith("| %s |" % ver) for l in lines):
        print("README 版本表已有", ver, "，跳过追加")
        return
    last = h
    k = h + 1
    while k < len(lines) and lines[k].lstrip().startswith("|"):
        if lines[k].startswith("| v"):
            last = k
        k += 1
    safe_msg = (msg or "").strip().replace("|", "\\|").replace("\r", " ").replace("\n", " ")
    lines.insert(last + 1, "| %s | %s | 已提交 + tag；详见 CHANGELOG |" % (ver, safe_msg))
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(nl.join(lines) + nl)
    print("README 版本表追加", ver)
    if "README.md" not in real:
        real.append("README.md")


def commit_docs(msg, no_push):
    """纯文档/工具改动：只提交 + 推送，不升版本、不打 tag。

    v1.33 用户拍板：「软件主体有小改动就 +0.01，其它文件打包发布时统一」。
    文档/工具的改动随下一个代码版本一起进包，避免出现「仓库 v1.32 / 对外包 v1.29」
    这种两个数字并存、用户不知道以哪个为准的情况。
    """
    if not msg:
        sys.exit("--docs 需要配合 --msg 说明改了什么")
    files = dirty_files()
    real = [f for f in files if f not in RUNTIME]
    if not real:
        sys.exit("没有可提交的改动，别造空提交")
    print("模式     : docs（不升版本、不打 tag）")
    print("待提交   :", len(real), "个文件")
    for f in real:
        print("   ·", f)
    git("add", "--", *real)
    git("commit", "-m", msg)
    print("已提交 :", git("log", "--oneline", "-1"))
    if not no_push:
        git("push", "backup", "main")
        print("已推裸仓库 backup（未打 tag）")
    # v1.33：docs 通道也要提醒 —— 纯文档改动往往就是「在改规范」，正是第 6 步本身。
    print("\n第 6 步 · 回写规范（改了规范就顺手在「规范变更记录」补一行）：")
    print("  RELEASE.md 〇章（红线）/ 〇·二章（行为）/ 记忆 MEMORY-details.md（实现细节）")
    left = [f for f in dirty_files() if f not in RUNTIME]
    print("未提交 :", left or "无（运行态文件不计）")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--msg", help="这次改动的描述（会拼成 [vX.YZ] <msg>）")
    ap.add_argument("--no-push", action="store_true", help="只提交打 tag，不推裸仓库")
    # v0.52：合并成单线时要从 v0.49F 直接跳到 v0.52（避开自用线已用过的 v0.50/v0.51），
    # 自动 +0.01 推不出来，所以给一个显式覆盖；平时不用传。
    ap.add_argument("--version", help="显式指定版本号（如 v0.52），不给则按上一 tag +0.01")
    # v1.33：用户拍板「软件主体有小改动就 +0.01，其它文件打包发布时统一」。
    # 纯文档/纯工具改动不该占版本号（否则仓库 v1.32 / 对外包 v1.29 会长期对不上），
    # 用 --docs 只提交、不升版本、不打 tag；这些改动随下一个代码版本一起进包。
    ap.add_argument("--docs", action="store_true",
                    help="纯文档/工具改动：只提交并推送，不 +0.01、不打 tag")
    a = ap.parse_args()

    if a.docs:
        return commit_docs(a.msg, a.no_push)

    tag = latest_tag()
    ver = a.version or next_version(tag)
    if a.version:
        if not re.match(r"^v\d+\.\d+$", ver):
            sys.exit("--version 要写成 vX.YZ（不带后缀），收到 %r" % ver)
        if tag and ver == tag:
            sys.exit("--version 与上一 tag 相同（%s），不能原地重发" % tag)
    files = dirty_files()
    real = [f for f in files if f not in RUNTIME]
    print("仓库     :", ROOT)
    print("上一版   :", tag or "(无)")
    print("这一版   :", ver)
    print("待提交   :", len(real), "个文件" + ("（另有 %d 个运行态文件会被跳过）" % (len(files) - len(real)) if len(files) != len(real) else ""))
    for f in real:
        print("   ·", f)

    if not a.msg:
        print("\n[只检查，未改动] 加 --msg \"fix(scope): 一句话\" 执行收尾六步。")
        print("别忘了：改了代码要重打分发包 → runtime/python/python.exe package_pc.py")
        return 0

    if not real:
        sys.exit("没有可提交的改动，别造空版本")

    # 1) CHANGELOG 存根（已存在同名小节就不重复加）
    cl = os.path.join(ROOT, "CHANGELOG.md")
    text = open(cl, encoding="utf-8").read()
    # v0.37：标题带「上一版 → 本版」区间，光写 v0.37 看不出这一节改自哪版。
    head = "## %s → %s · %s" % (tag or "v0.00", ver,
                                datetime.date.today().isoformat())
    if head in text:
        print("CHANGELOG 已有", head, "，跳过追加")
    else:
        with open(cl, "a", encoding="utf-8") as f:
            f.write("\n%s\n\n- %s\n" % (head, a.msg))
        print("CHANGELOG 追加", head)
        if "CHANGELOG.md" not in real:
            real.append("CHANGELOG.md")

    # 1.5) v1.22：写包根 VERSION —— 这里原来**漏了**，导致连发 v1.19/v1.20/v1.21 三版，
    # VERSION 还停在 1.18。`desktop_page.package_version()` 就是读这个文件，
    # 所以自用版跑仓库时设置页「版本」一直显示旧号（截图取证时当场撞见）。
    # 版本单一信源必须跟 tag 同步：包内 VERSION 由 package_pc.py 从 tag 写，
    # 仓库里的 VERSION 就由这里写，两边同一个来源。
    vp = os.path.join(ROOT, "VERSION")
    try:
        old_v = open(vp, encoding="utf-8").read().strip()
    except OSError:
        old_v = ""
    want = ver.lstrip("v")
    if old_v != want:
        with open(vp, "w", encoding="utf-8", newline="") as f:
            f.write(want)
        print("VERSION 写入:", (old_v or "(空)"), "->", want)
        if "VERSION" not in real:
            real.append("VERSION")

    # 1.6) v1.27：README 版本表与 tag 同步（用户硬性要求，不能靠人记）
    sync_readme_version(ver, a.msg, real)

    # 2) 只提交真实改动，运行态一律跳过
    git("add", "--", *real)
    git("commit", "-m", "[%s] %s" % (ver, a.msg))
    print("已提交 :", git("log", "--oneline", "-1"))

    # 3) tag 指向刚提交的 HEAD（顺序不能反，否则 tag 落在上一版）
    git("tag", "-a", ver, "-m", "%s %s" % (ver, a.msg))
    print("已打标签:", ver)

    # 4) 推裸仓库
    if not a.no_push:
        git("push", "backup", "main", "--tags")
        print("已推裸仓库 backup")

    print("\n收尾检查：")
    print("  当前描述 :", git("describe", "--tags"))
    left = [f for f in dirty_files() if f not in RUNTIME]
    print("  未提交   :", left or "无（运行态文件不计）")
    if left:
        print("  ⚠ 还有真实改动没进这一版，补一个版本或 --amend")

    # 5) v1.33：第 6 步「回写规范」——用户 2026-11-30 原话「规范和规矩也要慢慢更新」。
    # 规范不能靠记性维护：这一版踩的坑必须在同一个收尾里写进 RELEASE.md，
    # 否则下个会话的人（包括我自己）还会再踩一次。
    print("\n第 6 步 · 回写规范（有新坑就必须写，没新坑回一句「本版无新坑」）：")
    print("  会被发出去的（隐私/红线/包内容）→ RELEASE.md 〇章")
    print("  做事方式上的（恢复运行态/虚报/乱删）→ RELEASE.md 〇·二章")
    print("  具体实现细节（坐标/参数/兼容性）  → 记忆 MEMORY-details.md + README「续开发注意」")
    print("  写完在 RELEASE.md「规范变更记录」追加一行（日期/加了什么/起因）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
