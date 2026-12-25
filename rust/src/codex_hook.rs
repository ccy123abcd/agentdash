//! r0.56：Codex hooks 接入（LABOR t_99494dca76ba629e）。
//!
//! 把 Codex 接到 AgentDash 的 Vibe Coding 面板：任务完成有声音提醒，请求批准时
//! 手机跳出批准/拒绝按钮。只做 Codex hooks 接入，不改摄像头/麦克风/配对/Pro。
//!
//! 由同一个 exe 承担三件事：
//!   1. `~/.codex/hooks.json` 一键写入/卸载：备份原文件，只追加/替换带 MARKER 的
//!      AgentDash 条目，别人的钩子一字不动；原子写 + 结构自检 + 失败回滚。
//!   2. `--codex-hook --port N`：Codex 以子进程调用，stdin 读事件 JSON。
//!      - PermissionRequest 是**同步决策**钩子：登记待批准 → 轮询本机决策 →
//!        stdout 打印 Codex 决策格式（allow / deny）→ 退出 0；超时/异常一律
//!        不打印决策（交回 Codex 终端处理），绝不自动放行。
//!      - Stop：上报完成事件（触发手机声音提醒 + 完成通知）→ 退出 0、无输出。
//!      任何异常都 exit 0，钩子挂掉绝不能拖累 Codex 本体。
//!   3. 服务端本地审批状态（内存态）+ `/api/codex/*` 接口：全部沿用配对 token 鉴权，
//!      未配对设备无法批准；批准卡片始终显示完整命令，防误点。
//!
//! 决策输出格式以 Codex hooks 源码为准（output_parser.rs / permission_request.rs）：
//!   {"continue":true,"hookSpecificOutput":{"hookEventName":"PermissionRequest",
//!    "decision":{"behavior":"allow"}}}
//!   {"continue":true,"hookSpecificOutput":{"hookEventName":"PermissionRequest",
//!    "decision":{"behavior":"deny","message":"..."}}}
//! 不输出决策 / 退出 0 无输出 = Codex 交回终端审批（超时默认不批准）。
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::json::{self, JVal};

pub const MARKER: &str = "AgentDash Codex hook (r0.56)";
const NOTIFY_FLAG: &str = "--codex-hook";
const EVENTS: [&str; 2] = ["PermissionRequest", "Stop"];
const DEFAULT_WAIT_SECS: i64 = 150;    // 略小于 hooks.json 里 PermissionRequest 的 timeout=180
const PKG_TTL_SECS: i64 = 185;         // 待批准请求过期时间，略大于等待窗口
const MAX_PENDING: usize = 20;
const MAX_CMD: usize = 4000;
const TEXT_MAX: usize = 150;

// ---------- 服务端本地审批状态 ----------

#[derive(Clone, Debug)]
struct Pending {
    id: String,
    command: String,
    cwd: String,
    tool: String,
    session_id: String,
    created_at: i64,
    expires_at: i64,
    decision: String, // "" | "allow" | "deny"
}

#[derive(Default)]
struct State {
    pending: Vec<Pending>,
    session: String,  // "idle" | "running" | "waiting_approval" | "done"
    summary: String,
    updated_at: i64,
}

static STATE: OnceLock<Mutex<State>> = OnceLock::new();
fn state() -> &'static Mutex<State> {
    STATE.get_or_init(|| Mutex::new(State { session: "idle".into(), ..Default::default() }))
}

fn now_secs() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

fn trunc(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

/// 脱敏：只用于写进事件流/摘要的短文本，批准卡片用的是原始完整命令（另走 token 鉴权）。
fn mask_text(s: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut prev_bearer = false;
    for tok in s.split_whitespace() {
        let lower = tok.to_ascii_lowercase();
        let masked = if prev_bearer && tok.len() >= 8
            && tok.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-')) {
            "[redacted]".to_string()
        } else if let Some(rest) = tok.strip_prefix("sk-") {
            if rest.len() >= 6 && rest.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') {
                "[redacted]".to_string()
            } else { tok.to_string() }
        } else if lower.starts_with("token=") && tok.len() >= 14 {
            "token=[redacted]".to_string()
        } else if tok.len() >= 32 && tok.chars().all(|c| c.is_ascii_hexdigit()) {
            "[redacted]".to_string()
        } else {
            tok.to_string()
        };
        prev_bearer = lower == "bearer";
        out.push(masked);
    }
    trunc(&out.join(" "), TEXT_MAX)
}

/// 从 Codex PermissionRequest 的 tool_input 里取完整命令（不截断）。
fn command_of(payload: &JVal) -> String {
    let tool_input = payload.get("tool_input");
    if let Some(ti) = tool_input {
        if let Some(c) = ti.get("command").and_then(|v| v.as_str()) {
            return c.to_string();
        }
        if let Some(JVal::Str(s)) = tool_input {
            return s.clone();
        }
        // 没有 command 字段时给一个可读的 JSON 摘要，仍完整展示参数
        return ti.to_compact();
    }
    payload.get("command").and_then(|v| v.as_str()).unwrap_or("").to_string()
}

fn field(payload: &JVal, key: &str) -> String {
    payload.get(key).and_then(|v| v.as_str()).unwrap_or("").to_string()
}

/// POST /api/codex/hook/request：登记一条待批准请求（由 --codex-hook 子进程调用）。
pub fn request_json(body: &str) -> String {
    let payload = json::parse(body).unwrap_or(JVal::Obj(Vec::new()));
    let command = command_of(&payload);
    let cwd = field(&payload, "cwd");
    let tool = field(&payload, "tool_name");
    let session_id = field(&payload, "session_id");
    let t = now_secs();
    let id = format!("cx-{}-{}", t, (t * 131 + command.len() as i64) % 100000);
    let mut st = state().lock().unwrap();
    st.pending.retain(|p| p.expires_at > t && p.decision.is_empty());
    if st.pending.len() >= MAX_PENDING {
        st.pending.remove(0);
    }
    st.pending.push(Pending {
        id: id.clone(), command: command.clone(), cwd: cwd.clone(), tool: tool.clone(),
        session_id, created_at: t, expires_at: t + PKG_TTL_SECS, decision: String::new(),
    });
    st.session = "waiting_approval".into();
    st.updated_at = t;
    drop(st);
    // 派生一条 approval 事件，手机端可播报「需要你确认」，同时进 Vibe Coding 日志
    let ev = JVal::Obj(vec![
        ("source".into(), JVal::Str("CODEX".into())),
        ("kind".into(), JVal::Str("approval".into())),
        ("text".into(), JVal::Str(mask_text(&format!(
            "Codex 请求批准：{} {}", tool, mask_text(&command))))),
    ]);
    let _ = crate::events::append_val(&crate::config::events_path(), &ev);
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("id".into(), JVal::Str(id)),
        ("cwd".into(), JVal::Str(cwd)),
    ]).to_compact()
}

/// GET /api/codex/hook/decision?id=<id>：子进程轮询决策。
pub fn decision_json(id: &str) -> String {
    let t = now_secs();
    let mut st = state().lock().unwrap();
    st.pending.retain(|p| p.expires_at > t || !p.decision.is_empty());
    let found = st.pending.iter().find(|p| p.id == id);
    let decision = found.map(|p| p.decision.clone()).unwrap_or_default();
    let expired = found.map(|p| p.expires_at <= t).unwrap_or(true);
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("decision".into(), JVal::Str(decision)),
        ("expired".into(), JVal::Bool(expired)),
    ]).to_compact()
}

/// GET /api/codex/approval/poll：手机端拉待批准列表 + 会话状态（要 token）。
pub fn poll_json() -> String {
    let t = now_secs();
    let mut st = state().lock().unwrap();
    st.pending.retain(|p| p.expires_at > t && p.decision.is_empty());
    let items: Vec<JVal> = st.pending.iter().map(|p| JVal::Obj(vec![
        ("id".into(), JVal::Str(p.id.clone())),
        ("command".into(), JVal::Str(p.command.clone())),
        ("cwd".into(), JVal::Str(p.cwd.clone())),
        ("tool".into(), JVal::Str(p.tool.clone())),
        ("session_id".into(), JVal::Str(p.session_id.clone())),
        ("created_at".into(), JVal::Num(p.created_at as f64)),
        ("expires_at".into(), JVal::Num(p.expires_at as f64)),
    ])).collect();
    let session = JVal::Obj(vec![
        ("state".into(), JVal::Str(st.session.clone())),
        ("summary".into(), JVal::Str(st.summary.clone())),
        ("updated_at".into(), JVal::Num(st.updated_at as f64)),
    ]);
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("approvals".into(), JVal::Arr(items)),
        ("session".into(), session),
    ]).to_compact()
}

/// POST /api/codex/hook/decide：手机批准/拒绝（要 token）。只收 allow / deny。
pub fn decide_json(body: &str) -> (bool, String) {
    let b = match json::parse(body) {
        Some(v) => v,
        None => return (false, "{\"ok\":false,\"error\":\"bad_json\"}".into()),
    };
    let id = b.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let decision = b.get("decision").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if decision != "allow" && decision != "deny" {
        return (false, "{\"ok\":false,\"error\":\"invalid_decision\"}".into());
    }
    let t = now_secs();
    let mut st = state().lock().unwrap();
    let hit = st.pending.iter_mut().find(|p| p.id == id && p.expires_at > t && p.decision.is_empty());
    match hit {
        Some(p) => {
            p.decision = decision.clone();
            st.session = if decision == "allow" { "running" } else { "done" }.into();
            st.updated_at = t;
            (true, JVal::Obj(vec![
                ("ok".into(), JVal::Bool(true)),
                ("id".into(), JVal::Str(id)),
                ("decision".into(), JVal::Str(decision)),
            ]).to_compact())
        }
        None => (false, "{\"ok\":false,\"error\":\"not_found_or_expired\"}".into()),
    }
}

/// POST /api/codex/hook/stop：Stop 到达，写完成事件 + 会话状态 done（要 token）。
pub fn stop_json(body: &str) -> String {
    let payload = json::parse(body).unwrap_or(JVal::Obj(Vec::new()));
    // Codex Stop 事件里若有最后一句摘要就取出来；没有就用固定短句。
    let raw = ["last_assistant_message", "stopReason", "message"]
        .iter().find_map(|k| payload.get(k).and_then(|v| v.as_str()).map(|s| s.to_string()))
        .unwrap_or_default();
    let summary = if raw.trim().is_empty() { "Codex 任务完成".to_string() } else { mask_text(&raw) };
    let t = now_secs();
    {
        let mut st = state().lock().unwrap();
        st.session = "done".into();
        st.summary = summary.clone();
        st.updated_at = t;
    }
    let ev = JVal::Obj(vec![
        ("source".into(), JVal::Str("CODEX".into())),
        ("kind".into(), JVal::Str("done".into())),
        ("text".into(), JVal::Str(summary.clone())),
    ]);
    let _ = crate::events::append_val(&crate::config::events_path(), &ev);
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)),
        ("summary".into(), JVal::Str(summary)),
    ]).to_compact()
}

/// POST /api/codex/hook/selftest：造一条模拟待批准（假命令，无真实路径/token），验收全链路用。
pub fn selftest_json() -> String {
    let payload = json::parse(r#"{"hook_event_name":"PermissionRequest","cwd":"C:/fake/codex-demo","tool_name":"Bash","tool_input":{"command":"echo agentdash-codex-selftest"},"session_id":"selftest"}"#).unwrap();
    request_json(&payload.to_compact())
}

// ---------- ~/.codex/hooks.json 安装 / 卸载 / 状态 ----------

fn env_nonempty(key: &str) -> Option<String> {
    env::var(key).ok().map(|v| v.trim().to_string()).filter(|s| !s.is_empty())
}

/// Codex 用户目录：CODEX_HOME（须存在）→ ~/.codex。
fn codex_home() -> PathBuf {
    if let Some(v) = env_nonempty("CODEX_HOME") {
        let p = PathBuf::from(&v);
        if p.is_dir() { return p; }
    }
    let base = env_nonempty("USERPROFILE").or_else(|| env_nonempty("HOME")).unwrap_or_else(|| ".".into());
    PathBuf::from(base).join(".codex")
}

fn exe_path() -> PathBuf {
    env::current_exe().unwrap_or_else(|_| PathBuf::from("agentdash-rust.exe"))
}

fn bash_path(p: &Path) -> String {
    format!("\"{}\"", p.to_string_lossy().replace('\\', "/"))
}

fn win_path(p: &Path) -> String {
    format!("\"{}\"", p.to_string_lossy())
}

/// hooks.json 的命令：POSIX 风格放 command，Windows 原生放 commandWindows。
fn commands_for(port: u16) -> (String, String) {
    let exe = exe_path();
    (format!("{} {} --port {}", bash_path(&exe), NOTIFY_FLAG, port),
     format!("{} {} --port {}", win_path(&exe), NOTIFY_FLAG, port))
}

fn read_json(path: &Path) -> Option<JVal> {
    let raw = fs::read_to_string(path).ok()?;
    let raw = raw.strip_prefix('\u{feff}').unwrap_or(&raw);
    json::parse(raw)
}

fn backup(path: &Path) -> Option<PathBuf> {
    if !path.exists() { return None; }
    let dst = PathBuf::from(format!("{}.bak-agentdash-{}", path.display(), now_secs()));
    fs::copy(path, &dst).ok()?;
    Some(dst)
}

fn basename(path: &Path) -> String {
    path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default()
}

fn write_atomic(path: &Path, text: &str) -> std::io::Result<()> {
    let tmp = PathBuf::from(format!("{}.tmp-agentdash", path.display()));
    fs::write(&tmp, text.as_bytes())?;
    fs::rename(&tmp, path)
}

fn ours_item(item: &JVal) -> bool {
    let hooks = match item.get("hooks") { Some(JVal::Arr(hs)) => hs, _ => return false };
    hooks.iter().any(|h| {
        let desc = h.get("description").and_then(|v| v.as_str()).unwrap_or("");
        let cmd = h.get("command").and_then(|v| v.as_str()).unwrap_or("");
        desc.contains(MARKER) || cmd.contains(NOTIFY_FLAG)
    })
}

fn entry(ev: &str, cmd: &str, win_cmd: &str) -> JVal {
    JVal::Obj(vec![
        ("type".into(), JVal::Str("command".into())),
        ("command".into(), JVal::Str(cmd.into())),
        ("commandWindows".into(), JVal::Str(win_cmd.into())),
        ("timeout".into(), JVal::Num(if ev == "PermissionRequest" { 180.0 } else { 15.0 })),
        ("description".into(), JVal::Str(format!(
            "{} [{}]",
            if ev == "PermissionRequest" {
                "AgentDash: 手机批准 Codex 命令"
            } else { "AgentDash: Codex 任务完成提醒" },
            MARKER))),
    ])
}

fn fail_json(code: u32, error: &str) -> String {
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(false)),
        ("code".into(), JVal::Num(code as f64)),
        ("error".into(), JVal::Str(error.to_string())),
    ]).to_compact()
}

fn ok_json(msgs: &[String], backup: Option<&Path>) -> String {
    let mut items = vec![
        ("ok".into(), JVal::Bool(true)),
        ("code".into(), JVal::Num(0.0)),
        ("messages".into(), JVal::Arr(msgs.iter().map(|m| JVal::Str(m.clone())).collect())),
        ("error".into(), JVal::Str(String::new())),
    ];
    if let Some(b) = backup { items.push(("backup".into(), JVal::Str(basename(b)))); }
    JVal::Obj(items).to_compact()
}

fn status_at(home: &Path, cmd: &str, win_cmd: &str) -> String {
    let settings = home.join("hooks.json");
    let cfg = read_json(&settings).unwrap_or(JVal::Obj(Vec::new()));
    let hooks = cfg.get("hooks").cloned().unwrap_or(JVal::Obj(Vec::new()));
    let mut written: Vec<JVal> = Vec::new();
    let mut correct_total = 0usize;
    let mut correct_ok = 0usize;
    for ev in EVENTS {
        let group = hooks.get(ev).cloned().unwrap_or(JVal::Null);
        if let JVal::Arr(items) = &group {
            for item in items {
                if ours_item(item) {
                    if !written.iter().any(|v| v.as_str() == Some(ev)) {
                        written.push(JVal::Str(ev.to_string()));
                    }
                    if let Some(JVal::Arr(hs)) = item.get("hooks") {
                        for h in hs {
                            let desc = h.get("description").and_then(|v| v.as_str()).unwrap_or("");
                            if desc.contains(MARKER) {
                                correct_total += 1;
                                let c = h.get("command").and_then(|v| v.as_str()).unwrap_or("");
                                let wc = h.get("commandWindows").and_then(|v| v.as_str()).unwrap_or("");
                                if c == cmd && wc == win_cmd { correct_ok += 1; }
                            }
                        }
                    }
                }
            }
        }
    }
    let script_installed = exe_path().is_file();
    let all_ok = correct_total == EVENTS.len() && correct_ok == EVENTS.len();
    let ready = written.len() == EVENTS.len() && script_installed && all_ok;
    let obj = JVal::Obj(vec![
        ("codex_installed".into(), JVal::Bool(home.is_dir())),
        ("settings_exists".into(), JVal::Bool(settings.is_file())),
        ("script_installed".into(), JVal::Bool(script_installed)),
        ("hook_written".into(), JVal::Arr(written)),
        ("hook_paths_ok".into(), JVal::Bool(all_ok)),
        ("ready".into(), JVal::Bool(ready)),
        ("settings".into(), JVal::Str(settings.to_string_lossy().replace('\\', "/"))),
    ]);
    obj.to_compact()
}

fn install_at(home: &Path, cmd: &str, win_cmd: &str) -> String {
    if !home.is_dir() {
        return fail_json(2, "没找到 Codex 用户目录（~/.codex），请先运行一次 Codex");
    }
    if !exe_path().is_file() {
        return fail_json(2, "分发包里缺少 agentdash-rust.exe");
    }
    let settings = home.join("hooks.json");
    let mut cfg = match read_json(&settings) {
        Some(v) => v,
        None if settings.exists() => return fail_json(3, "hooks.json 解析失败，为避免覆盖不自动写入"),
        None => JVal::Obj(Vec::new()),
    };
    if !matches!(cfg, JVal::Obj(_)) { return fail_json(3, "hooks.json 顶层不是对象，不自动写入"); }
    let hooks_val = cfg.get("hooks").cloned().unwrap_or(JVal::Obj(Vec::new()));
    let mut hooks_items = match hooks_val {
        JVal::Obj(items) => items,
        JVal::Null => Vec::new(),
        _ => return fail_json(3, "hooks.json 的 hooks 不是对象，不自动写入"),
    };
    let bak = backup(&settings);
    for ev in EVENTS {
        let mut old: Vec<JVal> = hooks_items.iter().find(|(k, _)| k == ev)
            .map(|(_, v)| match v { JVal::Arr(xs) => xs.clone(), _ => Vec::new() })
            .unwrap_or_default();
        old.retain(|g| !ours_item(g));
        old.push(JVal::Obj(vec![("hooks".into(), JVal::Arr(vec![entry(ev, cmd, win_cmd)]))]));
        if let Some(pos) = hooks_items.iter().position(|(k, _)| k == ev) {
            hooks_items[pos].1 = JVal::Arr(old);
        } else {
            hooks_items.push((ev.to_string(), JVal::Arr(old)));
        }
    }
    cfg.set("hooks", JVal::Obj(hooks_items));
    let text = format!("{}\n", cfg.to_pretty());
    if let Err(e) = write_atomic(&settings, &text) {
        return fail_json(3, &format!("写入 hooks.json 失败: {}", e));
    }
    let mut msgs = Vec::new();
    match &bak {
        Some(b) => msgs.push(format!("hooks.json 已更新（已备份 {}）", basename(b))),
        None => msgs.push("hooks.json 已更新".into()),
    }
    let st = status_at(home, cmd, win_cmd);
    let ready = json::parse(&st).and_then(|v| v.get("ready").and_then(|b| b.as_bool())).unwrap_or(false);
    if !ready {
        if let Some(b) = &bak { let _ = fs::copy(b, &settings); }
        return fail_json(4, &format!("自检失败（已回滚）：{}", st));
    }
    msgs.push("结构自检通过".into());
    ok_json(&msgs, bak.as_deref())
}

fn uninstall_at(home: &Path) -> String {
    let settings = home.join("hooks.json");
    let mut cfg = match read_json(&settings) {
        Some(v) => v,
        None => return ok_json(&["没有 hooks.json，无需卸载".to_string()], None),
    };
    if !matches!(cfg, JVal::Obj(_)) { return fail_json(3, "hooks 结构异常"); }
    let hooks_val = cfg.get("hooks").cloned().unwrap_or(JVal::Obj(Vec::new()));
    let mut hooks_items = match hooks_val {
        JVal::Obj(items) => items,
        JVal::Null => Vec::new(),
        _ => return fail_json(3, "hooks 结构异常"),
    };
    let mut touched = false;
    for ev in EVENTS {
        if let Some(pos) = hooks_items.iter().position(|(k, _)| k == ev) {
            if let JVal::Arr(old) = &hooks_items[pos].1 {
                let new: Vec<JVal> = old.iter().filter(|g| !ours_item(g)).cloned().collect();
                if new.len() != old.len() {
                    touched = true;
                    if new.is_empty() { hooks_items.remove(pos); }
                    else { hooks_items[pos].1 = JVal::Arr(new); }
                }
            }
        }
    }
    if !touched { return ok_json(&["没有找到 AgentDash Codex 钩子".to_string()], None); }
    let bak = backup(&settings);
    cfg.set("hooks", JVal::Obj(hooks_items));
    if let Err(e) = write_atomic(&settings, &format!("{}\n", cfg.to_pretty())) {
        return fail_json(3, &format!("写入 hooks.json 失败: {}", e));
    }
    let msg = match &bak {
        Some(b) => format!("已删除 AgentDash Codex 钩子（备份 {}）", basename(b)),
        None => "已删除 AgentDash Codex 钩子".to_string(),
    };
    ok_json(&[msg], None)
}

/// 合并 hooks 安装状态与实时会话状态（GET /api/codex/hook）。
pub fn status_json() -> String {
    let (cmd, win_cmd) = commands_for(crate::config::port());
    let st = status_at(&codex_home(), &cmd, &win_cmd);
    let sess = {
        let s = state().lock().unwrap();
        JVal::Obj(vec![
            ("state".into(), JVal::Str(s.session.clone())),
            ("summary".into(), JVal::Str(s.summary.clone())),
            ("updated_at".into(), JVal::Num(s.updated_at as f64)),
        ])
    };
    match json::parse(&st) {
        Some(mut v) => { v.set("session", sess); v.to_compact() }
        None => st,
    }
}

pub fn install() -> String {
    let (cmd, win_cmd) = commands_for(crate::config::port());
    install_at(&codex_home(), &cmd, &win_cmd)
}

pub fn uninstall() -> String {
    uninstall_at(&codex_home())
}

// ---------- `--codex-hook` 通知子命令 ----------

fn notify_port(args: &[String]) -> u16 {
    if let Some(p) = crate::workbuddy_hook::arg_port(args) { return p; }
    if let Ok(v) = env::var("AGENTDASH_RUST_PORT") {
        if let Ok(p) = v.trim().parse::<u16>() { if p > 0 { return p; } }
    }
    crate::config::DEFAULT_PORT
}

fn wait_secs() -> i64 {
    if let Ok(v) = env::var("AGENTDASH_CODEX_WAIT") {
        if let Ok(n) = v.trim().parse::<i64>() { return n.clamp(1, 600); }
    }
    DEFAULT_WAIT_SECS
}

/// 本地POST JSON，带 token；成功返回状态码。
fn local_post(port: u16, path: &str, body: &str) -> Option<(u16, String)> {
    let token = crate::config::token();
    if token.is_empty() { return None; }
    let addr = match format!("127.0.0.1:{}", port).parse() { Ok(a) => a, Err(_) => return None };
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(3)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(5)));
    let req = format!(
        "POST {} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nContent-Type: application/json\r\nX-Token: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
        path, port, token, body.as_bytes().len(), body);
    stream.write_all(req.as_bytes()).ok()?;
    stream.flush().ok()?;
    let mut resp = Vec::new();
    let _ = stream.read_to_end(&mut resp);
    let text = String::from_utf8_lossy(&resp).to_string();
    let code = text.lines().next()
        .and_then(|l| l.split_whitespace().nth(1))
        .and_then(|c| c.parse::<u16>().ok()).unwrap_or(0);
    let payload = text.split("\r\n\r\n").nth(1).unwrap_or("").to_string();
    Some((code, payload))
}

fn local_get(port: u16, path: &str) -> Option<String> {
    let token = crate::config::token();
    if token.is_empty() { return None; }
    let addr = match format!("127.0.0.1:{}", port).parse() { Ok(a) => a, Err(_) => return None };
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(3)).ok()?;
    let _ = stream.set_read_timeout(Some(Duration::from_secs(5)));
    let req = format!(
        "GET {} HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nX-Token: {}\r\nConnection: close\r\n\r\n",
        path, port, token);
    stream.write_all(req.as_bytes()).ok()?;
    stream.flush().ok()?;
    let mut resp = Vec::new();
    let _ = stream.read_to_end(&mut resp);
    let text = String::from_utf8_lossy(&resp).to_string();
    text.split("\r\n\r\n").nth(1).map(|s| s.to_string())
}

/// 生成 Codex PermissionRequest 决策 JSON（stdout）。
fn decision_output(decision: &str, message: &str) -> String {
    let inner = if decision == "allow" {
        "{\"behavior\":\"allow\"}".to_string()
    } else {
        format!("{{\"behavior\":\"deny\",\"message\":{}}}", json::escape(
            if message.trim().is_empty() { "用户在手机上拒绝了此操作" } else { message }))
    };
    JVal::Obj(vec![
        ("continue".into(), JVal::Bool(true)),
        ("hookSpecificOutput".into(), JVal::Obj(vec![
            ("hookEventName".into(), JVal::Str("PermissionRequest".into())),
            ("decision".into(), json::parse(&inner).unwrap_or(JVal::Obj(Vec::new()))),
        ])),
    ]).to_compact()
}

/// `--codex-hook --port N` 入口。普通钩子永远 exit 0，失败不拖累 Codex。
pub fn run_hook(args: &[String]) -> i32 {
    if args.iter().any(|a| a == "--selftest") {
        println!("{}", decision_output("allow", ""));
        println!("{}", decision_output("deny", "selftest"));
        return 0;
    }
    let port = notify_port(args);
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    let payload = if raw.trim().is_empty() {
        JVal::Obj(Vec::new())
    } else {
        json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()))
    };
    let ev = field(&payload, "hook_event_name");
    if ev == "Stop" {
        // 只上报完成，不输出任何内容；exit 0 = Codex 继续正常结束。
        let _ = local_post(port, "/api/codex/hook/stop", &payload.to_compact());
        return 0;
    }
    if ev == "PermissionRequest" {
        let Some((code, body)) = local_post(port, "/api/codex/hook/request", &payload.to_compact()) else {
            return 0; // 连不上本机服务 → 不打印决策，交回 Codex 终端审批
        };
        if code < 200 || code >= 300 { return 0; }
        let id = json::parse(&body).and_then(|j| j.get("id").and_then(|v| v.as_str()).map(|s| s.to_string()))
            .unwrap_or_default();
        if id.is_empty() { return 0; }
        let deadline = now_secs() + wait_secs();
        while now_secs() < deadline {
            if let Some(resp) = local_get(port, &format!("/api/codex/hook/decision?id={}", id)) {
                if let Some(j) = json::parse(&resp) {
                    let d = j.get("decision").and_then(|v| v.as_str()).unwrap_or("");
                    if d == "allow" || d == "deny" {
                        println!("{}", decision_output(d, ""));
                        return 0;
                    }
                    if j.get("expired").and_then(|v| v.as_bool()).unwrap_or(false) {
                        return 0; // 超时 → 不输出决策，交回 Codex 终端，绝不自动放行
                    }
                }
            }
            std::thread::sleep(Duration::from_secs(1));
        }
        return 0;
    }
    0
}

/// `--codex-hook-install` / `--codex-hook-uninstall` / `--codex-hook-status`：命令行入口。
pub fn run_cli(args: &[String]) -> Option<i32> {
    let (res, install_like) = if args.iter().any(|a| a == "--codex-hook-install") {
        (install(), true)
    } else if args.iter().any(|a| a == "--codex-hook-uninstall") {
        (uninstall(), true)
    } else if args.iter().any(|a| a == "--codex-hook-status") {
        (status_json(), false)
    } else {
        return None;
    };
    println!("{}", res);
    let ok = json::parse(&res).and_then(|v| v.get("ok").and_then(|b| b.as_bool())).unwrap_or(true);
    Some(if install_like && !ok { 1 } else { 0 })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn decision_output_matches_codex_wire_format() {
        let a = json::parse(&decision_output("allow", "")).unwrap();
        assert_eq!(a.get("continue").and_then(|v| v.as_bool()), Some(true));
        let hso = a.get("hookSpecificOutput").unwrap();
        assert_eq!(hso.get("hookEventName").and_then(|v| v.as_str()), Some("PermissionRequest"));
        assert_eq!(hso.get("decision").and_then(|d| d.get("behavior")).and_then(|v| v.as_str()), Some("allow"));
        let d = json::parse(&decision_output("deny", "no")).unwrap();
        assert_eq!(d.get("hookSpecificOutput").unwrap().get("decision").unwrap()
            .get("behavior").and_then(|v| v.as_str()), Some("deny"));
    }

    #[test]
    fn command_of_extracts_full_bash_command() {
        let p = json::parse(r#"{"tool_name":"Bash","tool_input":{"command":"git push --force && echo \"完整命令\""}}"#).unwrap();
        assert_eq!(command_of(&p), "git push --force && echo \"完整命令\"");
    }

    #[test]
    fn install_status_uninstall_roundtrip() {
        let home = env::temp_dir().join(format!("agentdash-codex-{}-{}", std::process::id(), now_secs()));
        let _ = fs::remove_dir_all(&home);
        fs::create_dir_all(&home).unwrap();
        let settings = home.join("hooks.json");
        let original = r#"{"hooks":{"PreToolUse":[{"hooks":[{"type":"command","command":"echo keep","description":"user hook"}]}]}}"#;
        fs::write(&settings, original).unwrap();
        let cmd = "\"C:/fake/agentdash-rust.exe\" --codex-hook --port 18865";
        let wcmd = "\"C:\\fake\\agentdash-rust.exe\" --codex-hook --port 18865";

        let res = json::parse(&install_at(&home, cmd, wcmd)).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(true));
        assert!(res.get("backup").and_then(|v| v.as_str()).is_some());
        let st = json::parse(&status_at(&home, cmd, wcmd)).unwrap();
        assert_eq!(st.get("ready").and_then(|v| v.as_bool()), Some(true));
        match st.get("hook_written") {
            Some(JVal::Arr(xs)) => assert_eq!(xs.len(), 2),
            _ => panic!("hook_written not array"),
        }
        let cfg = read_json(&settings).unwrap();
        let raw = fs::read_to_string(&settings).unwrap();
        assert!(raw.contains("echo keep")); // 别人的钩子一字不动
        assert!(raw.contains(NOTIFY_FLAG));
        assert!(cfg.get("hooks").unwrap().get("PreToolUse").is_some());

        // 幂等
        let res2 = json::parse(&install_at(&home, cmd, wcmd)).unwrap();
        assert_eq!(res2.get("ok").and_then(|v| v.as_bool()), Some(true));

        let un = json::parse(&uninstall_at(&home)).unwrap();
        assert_eq!(un.get("ok").and_then(|v| v.as_bool()), Some(true));
        let cfg3 = read_json(&settings).unwrap();
        let h = cfg3.get("hooks").unwrap();
        assert!(h.get("PreToolUse").is_some());
        assert!(h.get("PermissionRequest").is_none());
        assert!(h.get("Stop").is_none());
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn bad_hooks_json_not_overwritten() {
        let home = env::temp_dir().join(format!("agentdash-codex-bad-{}-{}", std::process::id(), now_secs()));
        let _ = fs::remove_dir_all(&home);
        fs::create_dir_all(&home).unwrap();
        let settings = home.join("hooks.json");
        fs::write(&settings, "not json").unwrap();
        let res = json::parse(&install_at(&home, "c", "w")).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(fs::read_to_string(&settings).unwrap(), "not json");
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn approval_decide_rejects_bad_and_unknown() {
        assert!(!decide_json(r#"{"id":"x","decision":"bypass"}"#).0);
        assert!(!decide_json(r#"{"id":"nope","decision":"allow"}"#).0);
    }

    #[test]
    fn mask_text_redacts_secrets() {
        assert_eq!(mask_text("sk-abcdef123456"), "[redacted]");
        assert!(mask_text("Bearer abcdefgh12345").contains("[redacted]"));
        assert!(mask_text("token=abcdefgh12345678").contains("[redacted]"));
    }
}
