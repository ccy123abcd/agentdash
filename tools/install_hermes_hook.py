#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 HERMES 的事件接到 AgentDash（审批「待确认」+ 任务「已完成」）—— 安装 / 卸载器（v1.35）。

装了什么（全部可逆，卸载一条命令还原）：
  1. `%LOCALAPPDATA%\\hermes\\agent-hooks\\agentdash-notify.py`
     通知脚本本体（从 dashboard/hermes_notify.py 复制）。
  2. `%LOCALAPPDATA%\\hermes\\agent-hooks\\agentdash-notify.json`
     旁挂配置，只写看板目录，**不写 token**（脚本运行时自己读 apps.json）。
  3. `config.yaml` 末尾追加一个 `hooks:` 段（带 marker 注释，卸载按 marker 整段删），
     注册两个事件：`pre_approval_request`（审批）+ `post_llm_call`（每轮回答结束）。
  4. `%LOCALAPPDATA%\\hermes\\shell-hooks-allowlist.json` 里登记这两条
     `(event, <脚本路径>)`。

为什么还要接 post_llm_call（v1.35 补）：
  原来「任务完成」靠 `dashboard/hermes_l0.py` 读 `state.db` 的 `sessions.ended_at`，
  **只有会话结束才发**。实测本机 27 个会话 `ended_at` 全为空、最近一条结束记录停在
  11-20 —— Desktop 聊天会话一直挂着不结束，所以「做完任务」永远不会通知。
  `post_llm_call` 是「每轮回答结束触发一次」，才是对的。

为什么第 4 步不能省：
  shell hook 每个 (event, command) 首次要人工同意；**Desktop 是非 TTY**，
  拿不到提示就直接静默跳过（agent/shell_hooks.py:_prompt_and_record）。
  不写白名单 = 钩子装了等于没装，而且没有任何报错。

为什么用 shell hooks 而不是 gateway hooks：
  网关钩子（`hooks/` + HOOK.yaml）只给 Telegram/Discord 这类网关进程加载，
  **CLI / TUI / Desktop 一律不加载**（hooks.md:28）。Desktop 里要生效只能用
  config.yaml 的 `hooks:` 段（官方写明 CLI + Gateway + Desktop/TUI/dashboard chat）。

用法：
  python tools/install_hermes_hook.py            # 安装（幂等）
  python tools/install_hermes_hook.py --dry-run  # 只看要改什么
  python tools/install_hermes_hook.py --uninstall
  python tools/install_hermes_hook.py --status
"""
import argparse
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "dashboard", "hermes_notify.py")
DASH_DIR = os.path.join(ROOT, "dashboard")
DST_NAME = "agentdash-notify.py"
SIDE_NAME = "agentdash-notify.json"
# v1.35：两个事件共用同一个脚本，按 hook_event_name 分支
EVENTS = ("pre_approval_request", "post_llm_call")
MARKER = "# --- AgentDash 通知钩子（由 tools/install_hermes_hook.py 写入/删除）---"
# v1.35：老安装写的是「只读审批通知（v1.34…）」，检测一律用前缀，别把已装的段漏掉
MARKER_PREFIX = "# --- AgentDash"


def hermes_home():
    env = (os.environ.get("HERMES_HOME") or "").strip()
    if env and os.path.isdir(env):
        return env
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "hermes")


def paths():
    home = hermes_home()
    hooks = os.path.join(home, "agent-hooks")
    return {
        "home": home,
        "config": os.path.join(home, "config.yaml"),
        "allowlist": os.path.join(home, "shell-hooks-allowlist.json"),
        "hooks_dir": hooks,
        "script": os.path.join(hooks, DST_NAME),
        "side": os.path.join(hooks, SIDE_NAME),
    }


def _cmd_string(script_path):
    """HERMES 的 command 字段：Windows 下用正斜杠，避免 YAML 转义与反斜杠吃字符。"""
    return script_path.replace("\\", "/")


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _backup(path):
    if not os.path.exists(path):
        return ""
    dst = "%s.bak-agentdash-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, dst)
    return dst


def _block(cmd):
    body = "".join('  %s:\n    - command: "%s"\n      timeout: 5\n' % (e, cmd)
                   for e in EVENTS)
    return "\n%s\nhooks:\n%s" % (MARKER, body)


def _has_top_level_hooks(text):
    for ln in text.splitlines():
        if ln.startswith("hooks:") or ln.rstrip() == "hooks:":
            return True
    return False


def _cut_block(text):
    """按 marker 把追加段整段切掉：marker -> 它的 `hooks:` -> 直到下一个顶层键/文件尾。

    只删自己写的那一段，别动用户其它配置。追加段永远在文件尾，所以正常情况
    切到 EOF 就结束；万一段后面还有内容，遇到「顶格且不是 hooks:」的行就停。
    """
    lines = text.splitlines(keepends=True)
    out, i, n = [], 0, len(lines)
    while i < n:
        if not lines[i].strip().startswith(MARKER_PREFIX):
            out.append(lines[i])
            i += 1
            continue
        i += 1                                   # 跳过 marker 行
        while i < n:
            ln = lines[i]
            if not ln.strip():                   # 段内空行
                i += 1
                continue
            if ln.startswith((" ", "\t")):       # 段内缩进内容
                i += 1
                continue
            if ln.startswith("hooks:"):          # 段自己的顶层键
                i += 1
                continue
            break                                # 遇到别的顶层键，停
    return "".join(out)


def _load_allowlist(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("approvals"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"approvals": []}


def _save_allowlist(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, path)


def _validate_block(cfg_text, cmd):
    """不依赖 YAML 库的结构自检。

    为什么不用 `import yaml` 校验：HERMES 的运行时 python 里**没有** PyYAML，
    它自带的 `hermes_yaml` 又依赖 ruamel（本机也没装）。往随包 runtime 里 pip
    装库会污染分发包（老坑），所以这里改成「按模板比对 + 顶层键唯一性」：
    追加段是机器生成的固定形状，真正会出事的只有两种情况——
    ① 已经有别人的顶层 `hooks:`（重复键会静默覆盖），② 缩进/制表符写歪。
    这两条都在这里卡死，比引一个库更可靠。
    """
    problems = []
    if cfg_text.count(MARKER_PREFIX) != 1:
        problems.append("marker 出现 %d 次" % cfg_text.count(MARKER_PREFIX))
    tops = [ln for ln in cfg_text.splitlines() if ln.startswith("hooks:")]
    if len(tops) != 1:
        problems.append("顶层 hooks: 出现 %d 次" % len(tops))
    if "\t" in cfg_text.split(MARKER_PREFIX)[-1]:
        problems.append("追加段里有制表符")
    want = []
    for e in EVENTS:
        want += ['  %s:' % e, '    - command: "%s"' % cmd, '      timeout: 5']
    tail = [ln.rstrip() for ln in cfg_text.split(MARKER_PREFIX)[-1].splitlines()]
    for w in want:
        if w not in tail:
            problems.append("缺少行：%s" % w.strip())
    return (not problems), "; ".join(problems)


def status():
    p = paths()
    cfg = _read(p["config"])
    al = _load_allowlist(p["allowlist"])
    pairs = [(e.get("event"), e.get("command")) for e in al.get("approvals", [])
             if isinstance(e, dict)]
    print("HERMES 目录     : %s" % p["home"])
    print("通知脚本        : %s" % ("已装" if os.path.exists(p["script"]) else "未装"))
    print("config.yaml 段  : %s" % ("已写" if MARKER_PREFIX in cfg else "未写"))
    for e in EVENTS:
        print("白名单 %-20s: %s" % (e, "已登记" if (e, _cmd_string(p["script"])) in pairs else "未登记"))
    return 0


def install(dry=False):
    p = paths()
    if not os.path.isdir(p["home"]):
        print("找不到 HERMES 目录：%s" % p["home"], file=sys.stderr)
        return 2
    if not os.path.exists(SRC):
        print("找不到通知脚本源文件：%s" % SRC, file=sys.stderr)
        return 2

    cfg = _read(p["config"])
    cmd = _cmd_string(p["script"])
    already = MARKER_PREFIX in cfg
    if not already and _has_top_level_hooks(cfg):
        print("config.yaml 里已经有别人写的顶层 `hooks:` 段。\n"
              "为避免覆盖你的配置，这里不自动追加——请手工把下面这段并进去：\n\n"
              + _block(cmd).lstrip("\n"),
              file=sys.stderr)
        return 3

    if dry:
        print("[dry-run] 会复制脚本 -> %s" % p["script"])
        print("[dry-run] 会写旁挂配置 -> %s" % p["side"])
        print("[dry-run] 会%s config.yaml 的 hooks 段（先备份）"
              % ("重写现有" if already else "追加"))
        for e in EVENTS:
            print("[dry-run] 会登记白名单 (%s, %s)" % (e, cmd))
        return 0

    os.makedirs(p["hooks_dir"], exist_ok=True)
    shutil.copy2(SRC, p["script"])
    with open(p["side"], "w", encoding="utf-8") as f:
        json.dump({"dashboard_dir": DASH_DIR,
                   "note": "只读通知；token 运行时从 dashboard/apps.json 读，不落这里"},
                  f, ensure_ascii=False, indent=2)

    bak = ""
    if not already:
        bak = _backup(p["config"])
        with open(p["config"], "a", encoding="utf-8") as f:
            if cfg and not cfg.endswith("\n"):
                f.write("\n")
            f.write(_block(cmd))
        print("config.yaml 已追加 hooks 段" + ("（备份 %s）" % os.path.basename(bak) if bak else ""))
    else:
        # v1.35：段已存在时不能只「保留」——旧版只注册了 pre_approval_request，
        # 补 post_llm_call 必须整段重写，否则新事件永远进不去。
        body = _cut_block(cfg).rstrip("\n")
        new_cfg = (body + "\n" if body else "") + _block(cmd).lstrip("\n")
        if new_cfg != cfg:
            bak = _backup(p["config"])
            with open(p["config"], "w", encoding="utf-8", newline="") as f:
                f.write(new_cfg)
            print("config.yaml hooks 段已重写（补 %s，备份 %s）"
                  % ("/".join(EVENTS), os.path.basename(bak)))
        else:
            print("config.yaml hooks 段已是最新")

    ok, info = _validate_block(_read(p["config"]), cmd)
    if not ok:
        print("结构自检失败：%s" % info, file=sys.stderr)
        if bak and os.path.exists(bak):
            shutil.copy2(bak, p["config"])
            print("已从 %s 回滚 config.yaml" % os.path.basename(bak), file=sys.stderr)
        return 4
    print("结构自检通过（顶层 hooks 唯一、缩进无制表符）")

    al = _load_allowlist(p["allowlist"])
    mtime = os.path.getmtime(p["script"])
    entries = [{"event": e, "command": cmd,
                "approved_at": _iso(time.time()),
                "script_mtime_at_approval": _iso(mtime)} for e in EVENTS]
    al["approvals"] = [x for x in al.get("approvals", [])
                       if not (isinstance(x, dict) and x.get("event") in EVENTS
                               and x.get("command") == cmd)] + entries
    _save_allowlist(p["allowlist"], al)
    print("白名单已登记：%s" % " / ".join(EVENTS))

    print("\n装好了。生效条件：")
    print("  * Desktop / TUI 需要**开新会话**（钩子在构建 agent 时注册）")
    print("  * 审批：事件日志出现「待确认：…」，手机 TTS 念「需要你确认」")
    print("  * 完成：每轮回答结束出现「已完成：…」，TTS 念「任务完成了」")
    print("  * 都只是通知——HERMES 那边的确认还得你在电脑上点")
    return 0


def uninstall():
    p = paths()
    cfg = _read(p["config"])
    if MARKER_PREFIX in cfg:
        _backup(p["config"])
        with open(p["config"], "w", encoding="utf-8") as f:
            f.write(_cut_block(cfg))
        print("config.yaml 已删除 hooks 段（已备份）")
    al = _load_allowlist(p["allowlist"])
    before = len(al.get("approvals", []))
    al["approvals"] = [e for e in al.get("approvals", [])
                       if not (isinstance(e, dict) and e.get("event") in EVENTS
                               and str(e.get("command", "")).endswith(DST_NAME))]
    if len(al["approvals"]) != before:
        _save_allowlist(p["allowlist"], al)
        print("白名单已撤销")
    for f in (p["script"], p["side"]):
        if os.path.exists(f):
            os.remove(f)
            print("已删除 %s" % os.path.basename(f))
    print("卸载完成（config.yaml 的备份保留着，需要可自行还原）")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="HERMES -> AgentDash 只读审批通知 安装器")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args(argv)
    if a.status:
        return status()
    if a.uninstall:
        return uninstall()
    return install(dry=a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
