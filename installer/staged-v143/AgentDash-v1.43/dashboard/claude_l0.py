"""Claude Code L0 只读适配器（自用版 v0.15）

只读 ~/.claude/projects/<项目>/<会话>.jsonl，绝不写、绝不存对话正文。
每轮「助手回答结束」派生一条 done 事件；API 错误派生 error 事件。
事件里只有：来源 CLAUDE + 项目名 + 类型，没有 prompt、没有回复内容。

和 HERMES 适配器同一套口径：
  * 只读：open(..., "rb") 顺序读，不写库、不改文件。
  * 零 KEY：不读任何凭证文件。
  * 不补播：首次见到一个会话文件时从文件末尾开始，历史不重放；
    只有「新写进来的行」才会变成事件（和手机端「回前台不补播」一致）。

路径可用环境变量覆盖：AGENTDASH_CLAUDE_DIR 或 CLAUDE_CONFIG_DIR。
轮询间隔：AGENTDASH_CLAUDE_POLL（默认 3 秒）。
"""
import json
import os
import threading
import time

POLL_SEC = max(1.0, float(os.environ.get("AGENTDASH_CLAUDE_POLL", "3") or 3))
MAX_LINE = 512 * 1024          # 单行超 512KB 直接跳过（带图片的行会很大）
KEEP_STATE = 400               # 记住多少个文件的读取位置

_LOCK = threading.Lock()
_started = False
_emit = None
_log_dir = None
_state_path = None

_state = {}                    # 文件绝对路径 -> 已读到的字节位置
_seen = {}                     # 事件去重：sessionId|timestamp|kind
_last_poll = ""
_last_event = ""
_files = 0
_events = 0
_error = ""


def _root():
    env = os.environ.get("AGENTDASH_CLAUDE_DIR")
    if env:
        return env
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    if base:
        return os.path.join(base, "projects")
    return os.path.join(os.path.expanduser("~"), ".claude", "projects")


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _load_state():
    global _state
    if not _state_path or not os.path.exists(_state_path):
        return
    try:
        with open(_state_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            _state = {k: int(v) for k, v in raw.items() if isinstance(v, (int, float))}
    except Exception:
        _state = {}


def _save_state():
    if not _state_path:
        return
    try:
        items = sorted(_state.items(), key=lambda kv: kv[1])[-KEEP_STATE:]
        tmp = _state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(items), f)
        os.replace(tmp, _state_path)
    except Exception:
        pass


def _project_of(path, obj):
    """项目名：优先用行里的 cwd，退而用目录 slug 的最后一段。"""
    cwd = (obj.get("cwd") or "").strip() if isinstance(obj, dict) else ""
    if cwd:
        name = os.path.basename(cwd.rstrip("\\/"))
        if name:
            return name
    slug = os.path.basename(os.path.dirname(path))
    parts = [p for p in slug.split("-") if p]
    return parts[-1] if parts else (slug or "CLAUDE")


def _classify(obj):
    """只认三种：done / error / 其余忽略。绝不读消息内容。"""
    if not isinstance(obj, dict):
        return ""
    t = obj.get("type")
    if t == "assistant":
        if obj.get("isApiErrorMessage"):
            return "error"
        msg = obj.get("message") or {}
        if (msg.get("stop_reason") or "") == "end_turn":
            return "done"
        return ""
    if t == "system":
        sub = str(obj.get("subtype") or "").lower()
        if sub in ("error", "api_error") or str(obj.get("level") or "").lower() == "error":
            return "error"
    return ""


def _files_now():
    root = _root()
    out = []
    if not os.path.isdir(root):
        return out
    try:
        projects = os.listdir(root)
    except Exception:
        return out
    for p in projects:
        d = os.path.join(root, p)
        if not os.path.isdir(d):
            continue
        try:
            names = os.listdir(d)
        except Exception:
            continue
        for n in names:
            if n.endswith(".jsonl"):
                f = os.path.join(d, n)
                try:
                    out.append((os.path.getmtime(f), f))
                except Exception:
                    continue
    out.sort()
    return [f for _, f in out]


def _read_new(path):
    """从上次位置读到文件末尾，只处理完整的行。返回 (新位置, 行列表)。"""
    try:
        size = os.path.getsize(path)
    except Exception:
        return None, []
    start = _state.get(path)
    if start is None:
        # 第一次见到：从末尾开始，历史不重放
        _state[path] = size
        return size, []
    if size < start:            # 文件被截断/重建
        start = 0
    if size == start:
        return start, []
    try:
        with open(path, "rb") as f:
            f.seek(start)
            chunk = f.read(min(size - start, 4 * 1024 * 1024))
    except Exception:
        return start, []
    cut = chunk.rfind(b"\n")
    if cut < 0:
        return start, []        # 还没写完整行
    body = chunk[:cut + 1]
    lines = body.split(b"\n")[:-1]
    return start + len(body), lines


def _poll_once():
    global _last_poll, _last_event, _files, _events, _error
    files = _files_now()
    _files = len(files)
    if not files:
        _error = "no session files under %s" % _root()
        _last_poll = _now()
        return
    _error = ""
    for path in files:
        newpos, lines = _read_new(path)
        if newpos is None:
            continue
        _state[path] = newpos
        for raw in lines:
            if len(raw) > MAX_LINE:
                continue
            try:
                obj = json.loads(raw.decode("utf-8", "ignore"))
            except Exception:
                continue
            kind = _classify(obj)
            if not kind:
                continue
            key = "%s|%s|%s" % (obj.get("sessionId") or "",
                                obj.get("timestamp") or "", kind)
            if key in _seen:
                continue
            _seen[key] = 1
            if len(_seen) > 2000:
                _seen.clear()
            ev = {
                "source": "CLAUDE",
                "kind": kind,
                "text": _project_of(path, obj),   # 只放项目名，不放内容
            }
            if _emit:
                try:
                    _emit(ev)
                    _events += 1
                    _last_event = "%s %s %s" % (_now(), kind, ev["text"])
                except Exception as e:
                    _error = "emit failed: %s" % e
    _last_poll = _now()
    _save_state()


def _loop():
    while True:
        try:
            _poll_once()
        except Exception as e:
            globals()["_error"] = str(e)
        time.sleep(POLL_SEC)


def start(emit, log_dir):
    """由 server.py 调用一次。emit(ev) 就是 server.append_event。"""
    global _started, _emit, _log_dir, _state_path
    with _LOCK:
        if _started:
            return
        _started = True
        _emit = emit
        _log_dir = log_dir
        _state_path = os.path.join(log_dir, "claude_offsets.json")
        _load_state()
        t = threading.Thread(target=_loop, name="claude-l0", daemon=True)
        t.start()


def status():
    return {"ok": _started, "root": _root(), "files": _files,
            "events": _events, "last_poll": _last_poll,
            "last_event": _last_event, "error": _error, "poll_sec": POLL_SEC}


def selftest_event():
    """自检：读最新会话文件里最后一条「回答结束」，派生一条可播报事件。

    只取项目名，不碰对话内容；加「自检重播」后缀，方便和真实事件区分。
    """
    files = _files_now()
    if not files:
        return None
    path = files[-1]
    kind = ""
    proj = ""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 256 * 1024))
            tail = f.read().decode("utf-8", "ignore")
    except Exception:
        return None
    for line in reversed([x for x in tail.split("\n") if x.strip()]):
        try:
            obj = json.loads(line)
        except Exception:
            continue
        kind = _classify(obj)
        if kind:
            proj = _project_of(path, obj)
            break
    if not kind:
        kind, proj = "done", _project_of(path, {})
    return {"source": "CLAUDE", "kind": kind, "text": proj + " · 自检重播"}
