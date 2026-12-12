# -*- coding: utf-8 -*-
"""WorkBuddy -> AgentDash 语音提示桥（v1.64，开源落地版）。

和 Hermes 的通知桥同一套口径：只在本机 POST 到看板的 /api/events，
由服务端按 kind 决定播报固定短句（done=「任务完成了」/ approval=「需要你确认」），
绝把对话正文送出去，也不改 APK / 服务端一行代码（source 是任意字符串）。

WorkBuddy 钩子（本机 ~/.workbuddy-ai/settings.json）会把事件的 JSON 从 stdin 传来：
  Stop                 -> kind=done      （主 agent 回答结束 → 「任务完成了」）
  PermissionRequest    -> kind=approval  （需要权限 → 「需要你确认」）
  Notification         -> 仅 permission_prompt 类转 approval，其余忽略

安全与静默：
  * 只 POST 127.0.0.1，不发外网；
  * token 运行时从 dashboard/apps.json 读，不写死在本文件；
  * 端口优先读 dashboard/.port（8865 被系统保留时会换端口）；
  * 命令/消息先脱敏，只留很短摘要；
  * 任何异常都 exit 0 —— 钩子挂掉绝不能拖累 WorkBuddy 本体。

关闭：环境变量 AGENTDASH_WB_NOTIFY=0
自测：python dashboard/workbuddy_notify.py --selftest
"""
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DASH = os.path.join(ROOT, "dashboard")
FALLBACK_PORT = 8865
TIMEOUT = 3
SOURCE = "WORKBUDDY"
TEXT_MAX = 40

TEXT_ZH = {
    "done": "WorkBuddy 任务完成",
    "approval": "WorkBuddy 需要你确认",
}


def _port():
    """v1.52：端口以看板 .port 为准；读不到回落 8865。"""
    try:
        with open(os.path.join(DASH, ".port"), encoding="utf-8") as f:
            p = int((f.read() or "").strip())
        if 1 <= p <= 65535:
            return p
    except Exception:
        pass
    return FALLBACK_PORT


def _token():
    try:
        with open(os.path.join(DASH, "apps.json"), encoding="utf-8") as f:
            return (json.load(f).get("token") or "").strip()
    except Exception:
        return ""


def _clean(s):
    """脱敏：凭证/Bearer/hex/base64 一律不留在事件文本里。"""
    s = str(s or "")
    s = re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "[redacted]", s)
    s = re.sub(r"Bearer\s+[A-Za-z0-9._\-]{8,}", "Bearer [redacted]", s, flags=re.I)
    s = re.sub(r"token\s*=\s*[A-Za-z0-9._\-]{8,}", "token=[redacted]", s, flags=re.I)
    s = re.sub(r"\b[0-9a-fA-F]{32,}\b", "[redacted]", s)
    s = re.sub(r"\b[A-Za-z0-9+/]{40,}={0,2}\b", "[redacted]", s)
    return " ".join(s.split())[:TEXT_MAX]


def _kind(payload):
    """返回 (kind, 摘要)；空 kind 表示这条钩子不用播报。"""
    ev = str(payload.get("hook_event_name") or "")
    if ev == "Stop":
        # stop_hook_active=true 表示是 stop hook 让自己继续，不是真的干完了
        if payload.get("stop_hook_active"):
            return "", ""
        return "done", TEXT_ZH["done"]
    if ev in ("PermissionRequest", "PermissionDenied"):
        return "approval", TEXT_ZH["approval"]
    if ev == "Notification":
        ntype = str(payload.get("notification_type") or "").lower()
        msg = str(payload.get("message") or "")
        if "permission" in ntype or "permission" in msg.lower() or "权限" in msg:
            return "approval", TEXT_ZH["approval"]
        # idle_prompt / auth_success 等不是用户要的提示，保持安静
        return "", ""
    return "", ""


def _post(kind, text):
    tok = _token()
    if not tok:
        return False
    body = {"source": SOURCE, "kind": kind, "text": _clean(text)}
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/events" % _port(),
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "X-Token": tok})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


def main():
    if os.environ.get("AGENTDASH_WB_NOTIFY", "1") == "0":
        return 0
    if "--selftest" in sys.argv:
        ok = _post("done", "WorkBuddy 语音提示自测")
        print("selftest %s" % ("ok" if ok else "failed"))
        return 0 if ok else 1
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    kind, text = _kind(payload)
    if kind:
        _post(kind, text)
    # 钩子永远成功退出：通知失败不影响 WorkBuddy
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)
