"""HERMES L0 只读适配器（自用版 v0.07）

只读 %LOCALAPPDATA%/hermes/state.db，绝不写 HERMES 的库，绝不读取 / 存储 API KEY。
一次轮询同时产出两样东西：

  1) 会话结束 / 异常  -> 统一事件流（交给 server.append_event，复用 v0.06 的 TTS 播报）
  2) session_model_usage 累计值增量 -> logs/usage.jsonl（独立账本，不污染 events.jsonl）

精度口径（必须如实告诉使用者）：
  * HERMES 的 actual_cost_usd 目前全是 0，不采信；只用 estimated_cost_usd。
  * cost_status != estimated 的分组单列为「未计价」，不能当 0 元显示。
  * 首次基线按每行 last_seen 的日期归属（表里是累计值，无法按天精确拆分），
    之后的增量按采集时间归属。
  * 只统计经过 HERMES 的调用；直接 curl 或别的 Agent 调的不算。
"""
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime
from urllib.parse import quote

DB_PATH = os.environ.get("AGENTDASH_HERMES_DB") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
    "hermes", "state.db")
POLL_SEC = max(1.0, float(os.environ.get("AGENTDASH_HERMES_POLL", "5") or 5))
LEDGER_MAX_BYTES = 1024 * 1024
LEDGER_KEEP_LINES = 20000

NUM_FIELDS = ("calls", "input_tokens", "output_tokens", "cache_read_tokens",
              "cache_write_tokens", "reasoning_tokens", "estimated_usd")
NOTE = ("HERMES 本机库只读；estimated_cost_usd 为估算值、非账单；"
        "actual_cost_usd 全为 0 未采信；基线按 last_seen 归属日期，增量按采集时间归属。")

_LOCK = threading.Lock()
_started = False
_emit = None
_log_dir = None
_ledger_path = None
_state_path = None

_db_ok = False
_db_error = ""
_last_poll = ""
_rows = 0
_trimmed = False
_session_sig = {}
_usage_snapshot = {}


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _connect(path):
    """只读打开。WAL 模式下 mode=ro 仍要能读到 -wal，所以不加 immutable。"""
    uri = "file:" + quote(path.replace("\\", "/"), safe="/:") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True, timeout=1.5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    return con


SESSION_SQL = ("SELECT id, title, display_name, session_key, ended_at, end_reason, "
               "handoff_error, compression_failure_error FROM sessions")
USAGE_SQL = ("SELECT model, billing_provider, cost_status, api_call_count, input_tokens, "
             "output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, "
             "estimated_cost_usd, last_seen FROM session_model_usage")


def _read_db(con):
    sessions = [dict(r) for r in con.execute(SESSION_SQL)]
    usage = [dict(r) for r in con.execute(USAGE_SQL)]
    return sessions, usage


def _add_row(g, r):
    g["calls"] += _num(r.get("api_call_count"))
    g["input_tokens"] += _num(r.get("input_tokens"))
    g["output_tokens"] += _num(r.get("output_tokens"))
    g["cache_read_tokens"] += _num(r.get("cache_read_tokens"))
    g["cache_write_tokens"] += _num(r.get("cache_write_tokens"))
    g["reasoning_tokens"] += _num(r.get("reasoning_tokens"))
    g["estimated_usd"] += _num(r.get("estimated_cost_usd"))


def _blank():
    return {f: 0.0 for f in NUM_FIELDS}


def _group_key(r):
    return "|".join((str(r.get("billing_provider") or "unknown"),
                     str(r.get("model") or "unknown"),
                     str(r.get("cost_status") or "unknown")))


def _usage_groups(usage):
    """按 (provider, model, cost_status) 汇总累计值，用于求增量。

    不按单行做差：HERMES 的主键含额外列，同名行会出现重复，单行 diff 会算错。
    """
    out = {}
    for r in usage:
        g = out.setdefault(_group_key(r), _blank())
        _add_row(g, r)
    return out


def _baseline_entries(usage):
    """首次启动时把库里已有的累计值按 last_seen 日期铺成基线。"""
    groups = {}
    for r in usage:
        try:
            d = datetime.fromtimestamp(float(r.get("last_seen") or 0)).strftime("%Y-%m-%d")
        except (TypeError, ValueError, OSError, OverflowError):
            d = time.strftime("%Y-%m-%d")
        key = (str(r.get("billing_provider") or "unknown"),
               str(r.get("model") or "unknown"),
               str(r.get("cost_status") or "unknown"), d)
        g = groups.setdefault(key, _blank())
        _add_row(g, r)
    ts = _now()
    entries = []
    for (provider, model, status, date), g in sorted(groups.items(), key=lambda x: str(x[0])):
        e = {"ts": ts, "date": date, "source": "HERMES",
             "key_label": "HERMES 本机", "provider": provider,
             "model": model, "cost_status": status, "baseline": True}
        e.update(g)
        entries.append(e)
    return entries


def _entry(key, date, d, baseline=False):
    provider, model, status = key.split("|", 2)
    e = {"ts": _now(), "date": date, "source": "HERMES",
         "key_label": "HERMES 本机", "provider": provider,
         "model": model, "cost_status": status, "baseline": baseline}
    e.update(d)
    return e


def _session_signature(s):
    if s.get("ended_at") is None:
        return "active"
    return "|".join((
        str(round(_num(s.get("ended_at")), 3)),
        str(s.get("end_reason") or ""),
        str(s.get("handoff_error") or "")[:80],
        str(s.get("compression_failure_error") or "")[:80],
    ))


def _title(s):
    t = str(s.get("title") or s.get("display_name") or s.get("session_key") or "会话")
    t = re.sub(r"\s+", " ", t).strip()
    return t[:48] or "会话"


def _event_for(s):
    """只取标题做一句话摘要，不取对话正文，也不把报错原文念出来（可能含敏感信息）。"""
    t = _title(s)
    err = (str(s.get("handoff_error") or "") +
           str(s.get("compression_failure_error") or "")).strip()
    reason = str(s.get("end_reason") or "").lower()
    if err:
        return {"source": "HERMES", "kind": "error",
                "text": "%s 执行出错，请查看 HERMES" % t}
    if "orphan_reap" in reason:
        return {"source": "HERMES", "kind": "fallback",
                "text": "%s 会话被回收" % t}
    if reason == "session_reset":
        return {"source": "HERMES", "kind": "fallback",
                "text": "%s 会话被重置" % t}
    if reason in ("cli_close", "agent_close"):
        return {"source": "HERMES", "kind": "done",
                "text": "%s 会话结束" % t}
    return {"source": "HERMES", "kind": "done", "text": "%s 已完成" % t}


def _append_entries_locked(entries):
    global _trimmed
    if not entries:
        return
    with open(_ledger_path, "a", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    try:
        if os.path.getsize(_ledger_path) > LEDGER_MAX_BYTES:
            with open(_ledger_path, "r", encoding="utf-8") as f:
                keep = f.readlines()[-LEDGER_KEEP_LINES:]
            with open(_ledger_path, "w", encoding="utf-8") as f:
                f.writelines(keep)
            _trimmed = True
    except OSError:
        pass


def _read_ledger_locked():
    out = []
    try:
        with open(_ledger_path, "r", encoding="utf-8") as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except (ValueError, TypeError):
                    continue
    except OSError:
        pass
    return out


def _load_state_locked():
    try:
        with open(_state_path, "r", encoding="utf-8") as f:
            st = json.load(f)
        if st.get("db") == DB_PATH and st.get("seeded"):
            return st
    except (OSError, ValueError, TypeError):
        pass
    return None


def _save_state_locked(st):
    tmp = _state_path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, _state_path)
    except OSError:
        pass


def poll_once():
    """一次只读轮询。异常全部吞掉并记到 /api/usage，不能拖垮看板进程。"""
    global _db_ok, _db_error, _last_poll, _rows, _session_sig, _usage_snapshot
    if not _started:
        return
    try:
        con = _connect(DB_PATH)
        try:
            sessions, usage = _read_db(con)
        finally:
            con.close()
    except Exception as e:
        with _LOCK:
            _db_ok = False
            _db_error = str(e)[:160]
            _last_poll = _now()
        return

    pending = []
    with _LOCK:
        st = _load_state_locked()
        if st is None:
            # 首次启动：铺基线 + 记下当前所有会话签名，绝不回放历史、绝不补播
            _append_entries_locked(_baseline_entries(usage))
            groups = _usage_groups(usage)
            sigs = {str(s["id"]): _session_signature(s) for s in sessions}
            _save_state_locked({"db": DB_PATH, "seeded": True,
                                "usage_snapshot": groups, "session_sig": sigs,
                                "updated": _now()})
            _usage_snapshot, _session_sig = groups, sigs
        else:
            _session_sig = st.get("session_sig") or {}
            _usage_snapshot = st.get("usage_snapshot") or {}
            new_sigs = {}
            for s in sessions:
                sid = str(s["id"])
                sig = _session_signature(s)
                new_sigs[sid] = sig
                if s.get("ended_at") is None or _session_sig.get(sid) == sig:
                    continue
                ev = _event_for(s)
                if ev:
                    pending.append(ev)
            groups = _usage_groups(usage)
            today = time.strftime("%Y-%m-%d")
            deltas = []
            for key, g in groups.items():
                prev = _usage_snapshot.get(key) or _blank()
                d = {f: max(0.0, g[f] - _num(prev.get(f))) for f in NUM_FIELDS}
                if sum(d.values()) <= 0:
                    continue
                deltas.append(_entry(key, today, d))
            _append_entries_locked(deltas)
            st["usage_snapshot"] = groups
            st["session_sig"] = new_sigs
            st["updated"] = _now()
            _save_state_locked(st)
            _usage_snapshot, _session_sig = groups, new_sigs
        _db_ok = True
        _db_error = ""
        _last_poll = _now()
        _rows = len(usage)

    for ev in pending:
        try:
            _emit(ev)
        except Exception:
            pass


def _loop():
    global _db_error
    while True:
        try:
            poll_once()
        except Exception as e:
            with _LOCK:
                _db_error = str(e)[:160]
        time.sleep(POLL_SEC)


def start(emit, log_dir):
    """由 server.main() 调用；emit 就是 server.append_event。"""
    global _started, _emit, _log_dir, _ledger_path, _state_path
    with _LOCK:
        if _started:
            return
        _emit = emit
        _log_dir = log_dir
        os.makedirs(log_dir, exist_ok=True)
        _ledger_path = os.path.join(log_dir, "usage.jsonl")
        _state_path = os.path.join(log_dir, "usage.state.json")
        _started = True
    threading.Thread(target=_loop, daemon=True, name="hermes-l0").start()


def _agg(items):
    out = _blank()
    by_provider = {}
    unpriced = 0
    for e in items:
        for f in NUM_FIELDS:
            out[f] += _num(e.get(f))
        p = str(e.get("provider") or "unknown")
        b = by_provider.setdefault(p, _blank())
        for f in NUM_FIELDS:
            b[f] += _num(e.get(f))
        if str(e.get("cost_status") or "unknown") != "estimated":
            unpriced += 1
    out["by_provider"] = by_provider
    out["unpriced_groups"] = unpriced
    out["estimated_usd"] = round(out["estimated_usd"], 6)
    for f in NUM_FIELDS:
        if f != "estimated_usd":
            out[f] = int(out[f])
    return out


def usage_snapshot():
    """给 /api/usage 用：今日 / 本月 / 全量，含按 provider 的分项。"""
    with _LOCK:
        if not _started:
            return {"ok": False, "db_ok": False, "error": "adapter not started"}
        entries = _read_ledger_locked()
        today = time.strftime("%Y-%m-%d")
        month = today[:7]
        return {
            "ok": True, "db_ok": _db_ok, "error": _db_error,
            "source": "HERMES", "key_label": "HERMES 本机",
            "keys_touched": False, "db": os.path.basename(DB_PATH),
            "rows": _rows, "last_poll": _last_poll, "poll_sec": POLL_SEC,
            "note": NOTE,
            "today": _agg([e for e in entries if e.get("date") == today]),
            "month": _agg([e for e in entries if str(e.get("date") or "").startswith(month)]),
            "all": _agg(entries),
            "ledger_lines": len(entries), "ledger_trimmed": _trimmed,
        }


def selftest_event():
    """L0 自检：从真实库里取最近一条已结束会话，走同一套派生逻辑产出事件。

    不是 v0.06 那种手写假文本 —— 标题、类型都来自 state.db，方便亲耳确认
    「HERMES 库 -> 适配器 -> 事件流 -> 手机 TTS」这条链路是通的。
    """
    con = _connect(DB_PATH)
    try:
        row = con.execute(
            "SELECT id, title, display_name, session_key, ended_at, end_reason, "
            "handoff_error, compression_failure_error FROM sessions "
            "WHERE ended_at IS NOT NULL "
            "ORDER BY CASE WHEN end_reason IN "
            "('webhook_complete', 'cli_close', 'agent_close') THEN 0 ELSE 1 END, "
            "ended_at DESC LIMIT 1").fetchone()
    finally:
        con.close()
    if row is None:
        return None
    ev = _event_for(dict(row))
    ev["text"] = ev["text"] + "，L0 自检重播"
    return ev
