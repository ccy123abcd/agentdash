#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HERMES -> AgentDash 审批「只读通知」桥（v1.34）。

为什么是「只读」：
  HERMES 的 `pre_approval_request` 是**观察钩子**，官方文档写明返回值被忽略、
  不能预先回答（website/docs/user-guide/features/hooks.md:1542）。所以这里只做一件事：
  把「HERMES 正在等你在电脑上确认某条命令」推给 DASH 的事件流（手机弹卡 + TTS 播报），
  **不给任何决定按钮**——手机上点了也不会真的放行 HERMES，给了就是骗人。

链路上的三个坑（都是实测出来的，别改回去）：
  1. 网关钩子（~/.hermes/hooks/ + HOOK.yaml）只给 Telegram/Discord 这类网关跑，
     **CLI / TUI / Desktop 一律不加载**。Desktop 里要生效只能用 config.yaml 的
     `hooks:` 段（shell hooks，官方写明 CLI + Gateway + Desktop/TUI/dashboard chat）。
  2. shell hook 每个 (event, command) 组合首次要人工同意；Desktop 是非 TTY，
     拿不到 TTY 提示就直接**静默跳过**。所以安装器必须同时写
     `~/.hermes/shell-hooks-allowlist.json`，否则钩子装了等于没装。
  3. 命令文本可能带 token/密钥（HERMES 文档也提醒 command 可能含 secrets），
     这里做一次脱敏再推送，且只进本地 events.jsonl（上限 500 行），不上传。

安全边界：
  * 只 POST 到 127.0.0.1 的本机看板，不发外网；
  * token 运行时从 dashboard/apps.json 读，**不写死、不落本文件**；
  * 全程 try/except，任何失败都 exit 0 —— 通知挂掉绝不能拖累 HERMES 本体。

用法：
  python agentdash-notify.py < payload.json      # 由 HERMES 以子进程调用
  python agentdash-notify.py --selftest          # 自检：造一条样例事件推过去
  python agentdash-notify.py --print-config      # 只打印解析到的看板目录/端口
"""
import json
import os
import re
import sys
import urllib.request

PORT = 8865
TIMEOUT = 3
CMD_MAX = 110
TEXT_MAX = 155
MARKER = "agentdash-notify"

TEXT_ZH = "待确认：{cmd}（请在电脑上确认）"
TEXT_EN = "Needs approval: {cmd} (confirm on PC)"

# 脱敏：只处理「明显是凭证」的形状，不动正常命令文本
_SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{8,}"), "sk-***"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{8,}"), r"\1 ***"),
    (re.compile(r"(?i)\b(token|secret|password|passwd|pwd|api[_-]?key)\b\s*[=:]\s*\S+"),
     r"\1=***"),
    (re.compile(r"\b[A-Fa-f0-9]{32,}\b"), "***"),
    (re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"), "***"),
)


def _log(msg):
    """只写 stderr，且绝不抛。HERMES 会收集子进程 stderr 做诊断。"""
    try:
        sys.stderr.write("[agentdash-notify] %s\n" % msg)
    except Exception:
        pass


def _script_dir():
    return os.path.dirname(os.path.abspath(__file__))


def dashboard_dir():
    """看板目录解析顺序：环境变量 -> 安装器写的旁挂 json -> 脚本自身所在目录。"""
    env = (os.environ.get("AGENTDASH_HOME") or "").strip()
    if env and os.path.isdir(env):
        return env
    side = os.path.join(_script_dir(), MARKER + ".json")
    try:
        with open(side, "r", encoding="utf-8") as f:
            d = json.load(f)
        p = str(d.get("dashboard_dir") or "").strip()
        if p and os.path.isdir(p):
            return p
    except (OSError, ValueError):
        pass
    here = _script_dir()
    if os.path.exists(os.path.join(here, "apps.json")) or \
            os.path.exists(os.path.join(here, "server.py")):
        return here
    return ""


def _settings():
    """返回 (token, lang)。读不到就返回空 token —— 调用方会安静退出。"""
    d = dashboard_dir()
    if not d:
        return "", "zh"
    try:
        with open(os.path.join(d, "apps.json"), "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return "", "zh"
    if not isinstance(cfg, dict):
        return "", "zh"
    return str(cfg.get("token") or ""), str(cfg.get("lang") or "zh")


def _clean(s, limit):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    for pat, rep in _SECRET_PATTERNS:
        s = pat.sub(rep, s)
    if len(s) > limit:
        s = s[:limit - 1] + "…"
    return s


def _payload_from_stdin():
    raw = sys.stdin.read()
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _extract(payload):
    """从 HERMES 的 shell-hook 载荷里取命令。

    顶层只有 tool_name/args/session_id/parent_session_id，审批字段全在 extra 里
    （见 agent/shell_hooks.py 的 _TOP_LEVEL_PAYLOAD_KEYS）。
    """
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    if extra.get("coalesced"):
        # 同一命令的跟随等待，不是新提示，重复推会让手机弹两张卡
        return None
    cmd = extra.get("command") or ""
    if not cmd:
        ti = payload.get("tool_input")
        if isinstance(ti, dict):
            cmd = ti.get("command") or ""
        elif isinstance(ti, str):
            cmd = ti
    desc = extra.get("description") or ""
    surface = extra.get("surface") or ""
    return {"command": _clean(cmd, CMD_MAX), "description": _clean(desc, 60),
            "surface": str(surface)[:20]}


def _post(body):
    token, _lang = _settings()
    if not token:
        _log("skip: 找不到看板目录或 token（HERMES 侧不影响）")
        return False
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/events" % PORT, data=data, method="POST",
        headers={"Content-Type": "application/json", "X-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            ok = 200 <= r.status < 300
            if not ok:
                _log("看板返回 %s" % r.status)
            return ok
    except Exception as e:
        # 看板没开 / 被防火墙拦：正常情况，不吵 HERMES
        _log("看板未响应（%s）" % type(e).__name__)
        return False


def notify(command, description="", lang=None):
    _token, cfg_lang = _settings()
    loc = (lang or cfg_lang or "zh").lower()
    tpl = TEXT_EN if loc.startswith("en") else TEXT_ZH
    text = tpl.format(cmd=command or "?")
    if description and description not in text:
        text = "%s %s" % (text, description)
    return _post({"source": "HERMES", "kind": "approval",
                  "text": text[:TEXT_MAX]})


def main(argv):
    if "--print-config" in argv:
        tok, lang = _settings()
        print("dashboard_dir=%s" % (dashboard_dir() or "<not found>"))
        print("port=%d" % PORT)
        print("token=%s" % ("<set>" if tok else "<missing>"))
        print("lang=%s" % lang)
        return 0
    if "--selftest" in argv:
        ok = notify("rm -rf C:/Users/Public/AppData/Local/hermes/cache/scratch",
                    "（自检，不会真的执行任何命令）")
        print("selftest:", "ok" if ok else "failed")
        return 0 if ok else 1
    try:
        payload = _payload_from_stdin()
        if not payload:
            return 0
        if payload.get("hook_event_name") and \
                payload.get("hook_event_name") != "pre_approval_request":
            return 0
        info = _extract(payload)
        if not info or not info["command"]:
            return 0
        notify(info["command"], info["description"])
    except Exception as e:                      # 绝不让 HERMES 因为通知失败而卡住
        _log("异常已吞：%s" % type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
