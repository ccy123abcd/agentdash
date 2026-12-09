#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HERMES -> AgentDash 事件桥（v1.35）：审批「待确认」+ 任务「已完成」。

接两个事件（都是 HERMES 的 shell hook，config.yaml 的 `hooks:` 段）：

  pre_approval_request  审批提示 -> kind=approval -> TTS「需要你确认」
                        只读通知：该钩子返回值被忽略（hooks.md:1542），手机上点
                        任何按钮都不会放行 HERMES，所以文案写「请在电脑上确认」，
                        绝不提供决定按钮。
  post_llm_call         每轮回答结束 -> kind=done -> TTS「任务完成了」
                        为什么不用 L0 适配器（hermes_l0.py）：它读 state.db 的
                        sessions.ended_at，**只有会话结束才发**；Desktop 的会话
                        一直挂着不结束（实测 27 个 ended_at 为空，最近一条结束
                        记录停在 11-20），所以「任务做完」永远不会通知。

链路上的坑（都是实测出来的，别改回去）：
  1. 网关钩子（~/.hermes/hooks/ + HOOK.yaml）只给 Telegram/Discord 这类网关跑，
     **CLI / TUI / Desktop 一律不加载**（hooks.md:28）。Desktop 要生效只能用
     config.yaml 的 `hooks:` 段（shell hooks，官方写明 CLI + Gateway + Desktop/TUI）。
  2. shell hook 每个 (event, command) 首次要人工同意；Desktop 是非 TTY，
     拿不到提示就**静默跳过**。安装器必须同时写
     `~/.hermes/shell-hooks-allowlist.json`，否则钩子装了等于没装。
  3. `post_llm_call` 的载荷里带 `conversation_history`（整段对话），可能很大；
     这里只取 `user_message` 的前 28 字做摘要，其余一律不落盘。

安全边界：
  * 只 POST 到 127.0.0.1 的本机看板，不发外网；
  * token 运行时从 dashboard/apps.json 读，**不写死、不落本文件**；
  * 命令 / 消息先脱敏（`sk-*` / Bearer / `token=` / 32 位以上 hex / 长 base64）；
  * 全程 try/except，任何失败都 exit 0 —— 通知挂掉绝不能拖累 HERMES 本体。

开关：
  AGENTDASH_NOTIFY_DONE=0   只关「任务完成」通知，审批通知照发

用法：
  python agentdash-notify.py < payload.json      # HERMES 以子进程调用
  python agentdash-notify.py --selftest approval
  python agentdash-notify.py --selftest done
  python agentdash-notify.py --print-config
"""
import json
import os
import re
import sys
import urllib.request

PORT = 8865
TIMEOUT = 3
CMD_MAX = 110
TASK_MAX = 28
TEXT_MAX = 155
MARKER = "agentdash-notify"

TEXT_ZH = {"approval": "待确认：{cmd}（请在电脑上确认）",
           "done": "已完成：{cmd}"}
TEXT_EN = {"approval": "Needs approval: {cmd} (confirm on PC)",
           "done": "Done: {cmd}"}
FALLBACK = {"approval": "有命令等待确认（请在电脑上确认）",
            "done": "任务完成了"}

# 脱敏：只处理「明显是凭证」的形状，不动正常命令/正文
_SECRET_PATTERNS = (
    (re.compile(r"sk-[A-Za-z0-9_\-]{8,}"), "sk-***"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{8,}"), r"\1 ***"),
    (re.compile(r"(?i)\b(token|secret|password|passwd|pwd|api[_-]?key)\b\s*[=:]\s*\S+"),
     r"\1=***"),
    (re.compile(r"\b[A-Fa-f0-9]{32,}\b"), "***"),
    (re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}\b"), "***"),
)


def _log(msg):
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


def _extra(payload):
    e = payload.get("extra")
    return e if isinstance(e, dict) else {}


def _extract_approval(payload):
    """审批字段全在 extra 里（agent/shell_hooks.py 的 _TOP_LEVEL_PAYLOAD_KEYS 只提 4 个键）。"""
    extra = _extra(payload)
    if extra.get("coalesced"):
        return None                       # 同一命令的跟随等待，别重复弹卡
    cmd = extra.get("command") or ""
    if not cmd:
        ti = payload.get("tool_input")
        if isinstance(ti, dict):
            cmd = ti.get("command") or ""
        elif isinstance(ti, str):
            cmd = ti
    if not cmd:
        return None
    desc = _clean(extra.get("description"), 50)
    return {"kind": "approval", "cmd": _clean(cmd, CMD_MAX), "desc": desc}


def _extract_done(payload):
    if str(os.environ.get("AGENTDASH_NOTIFY_DONE", "1")).strip().lower() in ("0", "false", "no"):
        return None
    extra = _extra(payload)
    if not (extra.get("assistant_response") or "").strip():
        return None                       # 没产出的轮次不报「完成」
    if str(extra.get("platform") or "").lower() in ("cron", "subagent", "batch"):
        return None                       # 内部轮次不算「任务」
    task = _clean(extra.get("user_message"), TASK_MAX)
    if not task:
        return None
    return {"kind": "done", "cmd": task, "desc": ""}


def _port():
    """v1.52：实际监听端口从看板目录的 .port 读。

    8865 被 Windows 保留段独占时 server 会自动换端口并写 .port，这里不跟着
    读的话，通知会全部发到空端口上，静默丢失。读不到就回落 8865（旧行为）。
    """
    d = dashboard_dir()
    if d:
        try:
            with open(os.path.join(d, ".port"), "r", encoding="utf-8") as f:
                p = int((f.read() or "").strip())
            if 1 <= p <= 65535:
                return p
        except (OSError, ValueError):
            pass
    return PORT


def _post(body):
    token, _lang = _settings()
    if not token:
        _log("skip: 找不到看板目录或 token（HERMES 侧不影响）")
        return False
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/events" % _port(), data=data, method="POST",
        headers={"Content-Type": "application/json", "X-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            ok = 200 <= r.status < 300
            if not ok:
                _log("看板返回 %s" % r.status)
            return ok
    except Exception as e:
        _log("看板未响应（%s）" % type(e).__name__)
        return False


def notify(kind, cmd, desc="", lang=None):
    _token, cfg_lang = _settings()
    loc = (lang or cfg_lang or "zh").lower()
    tpl = (TEXT_EN if loc.startswith("en") else TEXT_ZH).get(kind)
    text = tpl.format(cmd=cmd) if (tpl and cmd) else FALLBACK.get(kind, "任务完成了")
    if desc and desc not in text:
        text = "%s %s" % (text, desc)
    return _post({"source": "HERMES", "kind": kind, "text": text[:TEXT_MAX]})


def main(argv):
    if "--print-config" in argv:
        tok, lang = _settings()
        print("dashboard_dir=%s" % (dashboard_dir() or "<not found>"))
        print("port=%d" % _port())
        print("token=%s" % ("<set>" if tok else "<missing>"))
        print("lang=%s" % lang)
        print("done_notify=%s" % os.environ.get("AGENTDASH_NOTIFY_DONE", "1"))
        return 0
    if "--selftest" in argv:
        kind = "done" if "done" in argv else "approval"
        if kind == "done":
            ok = notify("done", "磁盘空间检查（自检样例）")
        else:
            ok = notify("approval",
                        'rm -rf C:/Users/Public/hermes/cache/scratch',
                        "（自检，不会真的执行任何命令）")
        print("selftest %s:" % kind, "ok" if ok else "failed")
        return 0 if ok else 1
    try:
        payload = _payload_from_stdin()
        if not payload:
            return 0
        ev = str(payload.get("hook_event_name") or "")
        if ev == "pre_approval_request":
            info = _extract_approval(payload)
        elif ev == "post_llm_call":
            info = _extract_done(payload)
        else:
            return 0
        if not info:
            return 0
        notify(info["kind"], info["cmd"], info["desc"])
    except Exception as e:                # 绝不让 HERMES 因为通知失败而卡住
        _log("异常已吞：%s" % type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
