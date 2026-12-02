#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HERMES 接入 AgentDash —— 服务端用的安装 / 卸载 / 状态模块（v1.36）。

为什么从 `tools/` 挪进 `dashboard/`：
  `package_pc.py` 只复制 `dashboard/ runtime/ platform-tools/ zoomcam/`，**`tools/` 不进包**。
  v1.34/v1.35 的安装器放在 tools/ 里，别人装完 AgentDash 根本拿不到它，
  所以那两版只有开发机自己能用。放这里才会跟着分发包走。

装了什么（全部可逆，`uninstall()` 一条命令还原）：
  1. `<HERMES>/agent-hooks/agentdash-notify.py`   通知脚本（从本目录 hermes_notify.py 复制）
  2. `<HERMES>/agent-hooks/agentdash-notify.json` 旁挂配置：只写看板目录，**不写 token**
  3. `<HERMES>/config.yaml` 末尾追加 `hooks:` 段（带 marker，卸载按 marker 整段删）
  4. `<HERMES>/shell-hooks-allowlist.json` 登记两条 (event, command)

为什么第 4 步不能省：
  shell hook 每个 (event, command) 首次要人工同意；**Desktop 是非 TTY**，
  拿不到提示就静默跳过（HERMES: agent/shell_hooks.py:_prompt_and_record）。
  不写白名单 = 钩子装了等于没装，且不报错。

为什么用 shell hooks 而不是 gateway hooks：
  网关钩子（`hooks/` + HOOK.yaml）只给 Telegram/Discord 这类网关进程加载，
  **CLI / TUI / Desktop 一律不加载**（hooks.md:28）。Desktop 要生效只能用
  config.yaml 的 `hooks:` 段（官方写明 CLI + Gateway + Desktop/TUI/dashboard chat）。

红线：不改 HERMES 的其它配置、不碰它的数据库、不读不写它的 key；
      改 config.yaml 之前一律先备份；只在用户点了「接入」之后才动手。
"""
import json
import os
import shutil
import time

DASH_DIR = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(DASH_DIR, "hermes_notify.py")
DST_NAME = "agentdash-notify.py"
SIDE_NAME = "agentdash-notify.json"
EVENTS = ("pre_approval_request", "post_llm_call")
MARKER = "# --- AgentDash 通知钩子（由 tools/install_hermes_hook.py 写入/删除）---"
# v1.35：老安装写的是「只读审批通知（v1.34…）」，检测一律用前缀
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


def _cmd_string(p):
    """HERMES 的 command 字段：Windows 下用正斜杠，避免 YAML 转义吃字符。"""
    return p.replace("\\", "/")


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
        if ln.startswith("hooks:"):
            return True
    return False


def _cut_block(text):
    """按 marker 把追加段整段切掉：marker -> 它的 `hooks:` -> 直到下一个顶层键/文件尾。"""
    lines = text.splitlines(keepends=True)
    out, i, n = [], 0, len(lines)
    while i < n:
        if not lines[i].strip().startswith(MARKER_PREFIX):
            out.append(lines[i])
            i += 1
            continue
        i += 1
        while i < n:
            ln = lines[i]
            if not ln.strip() or ln.startswith((" ", "\t")) or ln.startswith("hooks:"):
                i += 1
                continue
            break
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

    为什么不 `import yaml`：HERMES 的运行时 python 里没有 PyYAML，它自带的
    `hermes_yaml` 又依赖 ruamel；往随包 runtime 里 pip 装库会污染分发包（老坑）。
    追加段是机器生成的固定形状，真正会出事的只有两种：① 已有别人的顶层
    `hooks:`（重复键会静默覆盖）② 缩进/制表符写歪。这两条在这里卡死就够。
    """
    problems = []
    if cfg_text.count(MARKER_PREFIX) != 1:
        problems.append("marker 出现 %d 次" % cfg_text.count(MARKER_PREFIX))
    tops = [ln for ln in cfg_text.splitlines() if ln.startswith("hooks:")]
    if len(tops) != 1:
        problems.append("顶层 hooks: 出现 %d 次" % len(tops))
    if "\t" in cfg_text.split(MARKER_PREFIX)[-1]:
        problems.append("追加段里有制表符")
    tail = [ln.rstrip() for ln in cfg_text.split(MARKER_PREFIX)[-1].splitlines()]
    for e in EVENTS:
        for w in ('  %s:' % e, '    - command: "%s"' % cmd, '      timeout: 5'):
            if w not in tail:
                problems.append("缺少行：%s" % w.strip())
    return (not problems), "; ".join(problems)


def status():
    """给设置页用：不写任何东西，纯读。"""
    p = paths()
    cfg = _read(p["config"])
    al = _load_allowlist(p["allowlist"])
    pairs = {(e.get("event"), e.get("command"))
             for e in al.get("approvals", []) if isinstance(e, dict)}
    cmd = _cmd_string(p["script"])
    installed = os.path.exists(p["script"])
    stale = False
    if installed and os.path.exists(SRC):
        try:
            stale = os.path.getmtime(SRC) > os.path.getmtime(p["script"]) + 1
        except OSError:
            stale = False
    return {
        "ok": True,
        "hermes_home": p["home"],
        "hermes_installed": os.path.isdir(p["home"]) and os.path.exists(p["config"]),
        "script_installed": installed,
        "script_stale": stale,
        "hook_written": MARKER_PREFIX in cfg,
        "events": list(EVENTS),
        "allowed": {e: ((e, cmd) in pairs) for e in EVENTS},
        "ready": installed and (MARKER_PREFIX in cfg) and all((e, cmd) in pairs for e in EVENTS),
    }


def install(dry=False):
    """写入四样东西。返回 {ok, code, messages[], error}。"""
    p = paths()
    msgs = []
    if not os.path.isdir(p["home"]):
        return {"ok": False, "code": 2, "messages": msgs,
                "error": "没找到 HERMES 目录（%s）" % p["home"]}
    if not os.path.exists(SRC):
        return {"ok": False, "code": 2, "messages": msgs,
                "error": "分发包里缺少 hermes_notify.py"}

    cfg = _read(p["config"])
    cmd = _cmd_string(p["script"])
    already = MARKER_PREFIX in cfg
    if not already and _has_top_level_hooks(cfg):
        return {"ok": False, "code": 3, "messages": msgs,
                "error": "HERMES 的 config.yaml 里已经有别的顶层 hooks: 段，"
                         "为避免覆盖不自动写入，请手工合并"}

    if dry:
        return {"ok": True, "code": 0, "messages": [
            "会复制脚本 -> %s" % p["script"],
            "会写旁挂配置 -> %s" % p["side"],
            "会%s config.yaml 的 hooks 段" % ("重写" if already else "追加"),
            "会登记白名单 %s" % " / ".join(EVENTS)], "error": ""}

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
        msgs.append("config.yaml 已追加 hooks 段")
    else:
        body = _cut_block(cfg).rstrip("\n")
        new_cfg = (body + "\n" if body else "") + _block(cmd).lstrip("\n")
        if new_cfg != cfg:
            bak = _backup(p["config"])
            with open(p["config"], "w", encoding="utf-8", newline="") as f:
                f.write(new_cfg)
            msgs.append("config.yaml hooks 段已重写")
        else:
            msgs.append("config.yaml hooks 段已是最新")

    ok, info = _validate_block(_read(p["config"]), cmd)
    if not ok:
        if bak and os.path.exists(bak):
            shutil.copy2(bak, p["config"])
        return {"ok": False, "code": 4, "messages": msgs,
                "error": "结构自检失败（已回滚）：%s" % info}
    msgs.append("结构自检通过")

    al = _load_allowlist(p["allowlist"])
    mtime = os.path.getmtime(p["script"])
    entries = [{"event": e, "command": cmd,
                "approved_at": _iso(time.time()),
                "script_mtime_at_approval": _iso(mtime)} for e in EVENTS]
    al["approvals"] = [x for x in al.get("approvals", [])
                       if not (isinstance(x, dict) and x.get("event") in EVENTS
                               and x.get("command") == cmd)] + entries
    _save_allowlist(p["allowlist"], al)
    msgs.append("白名单已登记 %s" % " / ".join(EVENTS))
    return {"ok": True, "code": 0, "messages": msgs, "error": "",
            "backup": os.path.basename(bak) if bak else ""}


def uninstall():
    p = paths()
    msgs = []
    cfg = _read(p["config"])
    if MARKER_PREFIX in cfg:
        _backup(p["config"])
        with open(p["config"], "w", encoding="utf-8", newline="") as f:
            f.write(_cut_block(cfg))
        msgs.append("config.yaml 已删除 hooks 段")
    al = _load_allowlist(p["allowlist"])
    before = len(al.get("approvals", []))
    al["approvals"] = [e for e in al.get("approvals", [])
                       if not (isinstance(e, dict) and e.get("event") in EVENTS
                               and str(e.get("command", "")).endswith(DST_NAME))]
    if len(al["approvals"]) != before:
        _save_allowlist(p["allowlist"], al)
        msgs.append("白名单已撤销")
    for f in (p["script"], p["side"]):
        if os.path.exists(f):
            os.remove(f)
            msgs.append("已删除 %s" % os.path.basename(f))
    return {"ok": True, "code": 0, "messages": msgs, "error": ""}
