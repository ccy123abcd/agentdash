# -*- coding: utf-8 -*-
"""WorkBuddy 接入 AgentDash —— 语音提示钩子的安装 / 卸载 / 状态模块（v1.65）。

为什么脚本放在 dashboard/ 而不是 tools/：
  package_pc.py 只复制 dashboard/ runtime/ platform-tools/ zoomcam/，tools/ 不进包。
  v1.64 的 workbuddy_notify.py 放在 tools/，结果只有开发机自己能用 —— 和
  v1.34/v1.35 的 hermes_hook 踩的是同一个坑。现在跟着分发包走。

装了什么（全部可逆，uninstall() 一条命令还原）：
  改 <用户目录>/.workbuddy-ai/settings.json 的 hooks 段，注册三个事件：
    Stop                 -> 任务完成播报
    PermissionRequest    -> 需要确认播报
    Notification         -> 权限类通知播报
  脚本本体不复制，command 直接指向**本包内** dashboard/workbuddy_notify.py，
  这样升级 AgentDash 后钩子自动用上新脚本，不会留一份旧副本在用户目录。

安全 / 兼容边界：
  * 只认本模块写入的条目（description 里带 MARKER），别的用户钩子一个字不动；
  * 改 settings.json 之前一律先备份；
  * 路径来自 sys.executable / 本文件位置，绝不写死开发机路径；
  * Windows 下 WorkBuddy 的 command hook 走 Git Bash，所以路径统一转成正斜杠并加引号；
  * 用户没点「接入」之前不写任何文件。
"""
import json
import os
import shutil
import sys
import time

DASH_DIR = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(DASH_DIR)
SCRIPT = os.path.join(DASH_DIR, "workbuddy_notify.py")   # 脚本就在本包里，不复制出去
PYW = os.path.join(PROJ, "runtime", "python", "pythonw.exe")

MARKER = "AgentDash WorkBuddy voice hook (v1.65)"
EVENTS = ("Stop", "PermissionRequest", "Notification")
DESC = {
    "Stop": "AgentDash: 回答结束后手机播报任务完成",
    "PermissionRequest": "AgentDash: 需要权限时手机播报请确认",
    "Notification": "AgentDash: 权限类通知手机播报请确认",
}
MATCHER = {"Notification": "permission_prompt"}


def home():
    """WorkBuddy 用户配置目录：支持环境变量覆盖，默认 ~/.workbuddy-ai。"""
    env = (os.environ.get("WORKBUDDY_HOME") or "").strip()
    if env and os.path.isdir(env):
        return env
    env = (os.environ.get("WORKBUDDY_CONFIG_DIR") or "").strip()
    if env and os.path.isdir(env):
        return env
    return os.path.join(os.path.expanduser("~"), ".workbuddy-ai")


def paths():
    h = home()
    return {"home": h,
            "settings": os.path.join(h, "settings.json"),
            "script": SCRIPT}


def _bash_path(p):
    """Git Bash 里用正斜杠；加引号包住空格路径。"""
    return '"%s"' % str(p).replace("\\", "/")


def _command():
    exe = PYW if os.path.isfile(PYW) else sys.executable
    return "%s %s" % (_bash_path(exe), _bash_path(SCRIPT))


def _read(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


def _backup(path):
    if not os.path.exists(path):
        return ""
    dst = "%s.bak-agentdash-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(path, dst)
    return dst


def _ours_group(group):
    """某个事件组里有没有我们写的条目。

    两种都认：
      * 新版：description 带 MARKER；
      * v1.64 我手工装的那版：command 指向 workbuddy_notify.py（没有 marker）。
    这样从 v1.64 手装升级到 v1.65 不会留下重复钩子。
    """
    if not isinstance(group, list):
        return False
    for item in group:
        if not isinstance(item, dict):
            continue
        for h in item.get("hooks", []) or []:
            if not isinstance(h, dict):
                continue
            desc = str(h.get("description") or "")
            cmd = str(h.get("command") or "")
            if MARKER in desc or "workbuddy_notify.py" in cmd:
                return True
    return False


def _entry(ev, cmd):
    g = {"hooks": [{"type": "command",
                    "command": cmd,
                    # description 必须带 MARKER：status()/自检靠它认自己的条目
                    "description": "%s [%s]" % (DESC.get(ev, "AgentDash 语音提示"), MARKER),
                    "timeout": 10}]}
    if ev in MATCHER:
        g = {"matcher": MATCHER[ev], **g}
    return g


def status():
    p = paths()
    cfg = _read(p["settings"]) or {}
    hooks = cfg.get("hooks", {}) if isinstance(cfg, dict) else {}
    if not isinstance(hooks, dict):
        hooks = {}
    written = [e for e in EVENTS if _ours_group(hooks.get(e))]
    cmd = _command()
    correct = []
    for e in written:
        for item in hooks.get(e, []):
            if not isinstance(item, dict):
                continue
            for h in item.get("hooks", []) or []:
                if isinstance(h, dict) and MARKER in str(h.get("description") or ""):
                    correct.append((e, str(h.get("command") or "").replace("\\", "/") == cmd.replace("\\", "/")))
    ready = len(written) == len(EVENTS) and os.path.isfile(SCRIPT)
    return {
        "workbuddy_installed": os.path.isdir(p["home"]),
        "settings_exists": os.path.isfile(p["settings"]),
        "script_installed": os.path.isfile(SCRIPT),
        "hook_written": written,
        "hook_paths_ok": all(ok for _, ok in correct) and len(correct) == len(EVENTS),
        "ready": ready and all(ok for _, ok in correct) and len(correct) == len(EVENTS),
        "settings": p["settings"],
        "command": cmd,
    }


def install(dry=False):
    p = paths()
    msgs = []
    if not os.path.isdir(p["home"]):
        return {"ok": False, "code": 2, "messages": msgs,
                "error": "没找到 WorkBuddy 用户目录（%s）" % p["home"]}
    if not os.path.isfile(SCRIPT):
        return {"ok": False, "code": 2, "messages": msgs,
                "error": "分发包里缺少 workbuddy_notify.py"}
    cfg = _read(p["settings"])
    if cfg is None and os.path.exists(p["settings"]):
        return {"ok": False, "code": 3, "messages": msgs,
                "error": "settings.json 解析失败，为避免覆盖不自动写入"}
    if cfg is None:
        cfg = {}
    if not isinstance(cfg, dict):
        return {"ok": False, "code": 3, "messages": msgs,
                "error": "settings.json 顶层不是对象，不自动写入"}
    hooks = cfg.get("hooks")
    if hooks is None:
        hooks = {}
    if not isinstance(hooks, dict):
        return {"ok": False, "code": 3, "messages": msgs,
                "error": "settings.json 的 hooks 不是对象，不自动写入"}

    cmd = _command()
    if dry:
        return {"ok": True, "code": 0, "messages": [
            "会写 %s" % p["settings"],
            "会注册 %s" % " / ".join(EVENTS),
            "command: %s" % cmd], "error": ""}

    bak = _backup(p["settings"])
    # 只删自己的三个事件条目，别人的钩子（含 SessionStart）原样保留
    for e in EVENTS:
        old = hooks.get(e)
        if isinstance(old, list):
            hooks[e] = [g for g in old if not _ours_group([g])]
        hooks[e] = (hooks.get(e) or []) + [_entry(e, cmd)]
    cfg["hooks"] = hooks
    tmp = p["settings"] + ".tmp-agentdash"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p["settings"])
    msgs.append("settings.json 已更新" + ("（已备份 %s）" % os.path.basename(bak) if bak else ""))

    st = status()
    if not st["ready"]:
        if bak and os.path.exists(bak):
            shutil.copy2(bak, p["settings"])
        return {"ok": False, "code": 4, "messages": msgs,
                "error": "自检失败（已回滚）：%s" % json.dumps(st, ensure_ascii=False)}
    msgs.append("结构自检通过")
    return {"ok": True, "code": 0, "messages": msgs, "error": "",
            "backup": os.path.basename(bak) if bak else ""}


def uninstall():
    p = paths()
    cfg = _read(p["settings"])
    if cfg is None:
        return {"ok": True, "code": 0, "messages": ["没有 settings.json，无需卸载"]}
    hooks = cfg.get("hooks", {})
    if not isinstance(hooks, dict):
        return {"ok": False, "code": 3, "messages": [], "error": "hooks 结构异常"}
    touched = False
    for e in EVENTS:
        old = hooks.get(e)
        if isinstance(old, list):
            new = [g for g in old if not _ours_group([g])]
            if new != old:
                touched = True
                if new:
                    hooks[e] = new
                else:
                    hooks.pop(e, None)
    if not touched:
        return {"ok": True, "code": 0, "messages": ["没有找到 AgentDash 钩子"]}
    bak = _backup(p["settings"])
    cfg["hooks"] = hooks
    tmp = p["settings"] + ".tmp-agentdash"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, p["settings"])
    return {"ok": True, "code": 0, "messages": [
        "已删除 AgentDash 钩子" + ("（备份 %s）" % os.path.basename(bak) if bak else "")]}
