//! r0.14：WorkBuddy 语音提示钩子（对齐 dashboard/workbuddy_hook.py + workbuddy_notify.py）。
//!
//! 为什么需要它：Rust 版没有 Python 运行时，原来的钩子命令指向
//! `runtime/python/pythonw.exe dashboard/workbuddy_notify.py`，Python 服务停掉后
//! 事件根本到不了 Rust，手机就不播报「任务完成了 / 需要你确认」。
//!
//! 现在由同一个 exe 承担两件事：
//!   1. `--hook-notify [--port N]`：WorkBuddy 钩子进程从 stdin 读事件 JSON，
//!      按 hook_event_name 派生 done/approval，POST 本机 `/api/events`；
//!      任何异常都 exit 0 —— 钩子挂掉绝不能拖累 WorkBuddy 本体。
//!   2. `/api/workbuddy/hook` 状态 + `/api/workbuddy/hook/install|uninstall`：
//!      读写 `~/.workbuddy-ai/settings.json` 的 hooks 段。
//!
//! 安全 / 兼容边界（和 Python 版逐条对齐）：
//!   * 只认本模块写入的条目（description 带 MARKER；老 v1.64 手装的
//!     `workbuddy_notify.py` 条目也认领替换），别人的钩子一字不动；
//!   * 改 settings.json 前一律先备份；临时文件 + rename 原子替换；写后自检失败回滚；
//!   * 路径全部运行时推导（current_exe），绝不写死开发机路径；
//!     Windows 下 WorkBuddy 的 command hook 走 Git Bash，路径统一正斜杠并加引号；
//!   * 只 POST 127.0.0.1，token 运行时从 dashboard/apps.json 读，不写死、不落盘；
//!   * 命令/消息先脱敏，只留很短摘要；不发送对话正文。
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::json::{self, JVal};

pub const MARKER: &str = "AgentDash WorkBuddy voice hook (v1.65)";
const EVENTS: [&str; 3] = ["Stop", "PermissionRequest", "Notification"];
const NOTIFY_FLAG: &str = "--hook-notify";
const SOURCE: &str = "WORKBUDDY";
const TEXT_DONE: &str = "WorkBuddy 任务完成";
const TEXT_APPROVAL: &str = "WorkBuddy 需要你确认";
const TEXT_MAX: usize = 40;

fn desc_for(ev: &str) -> &'static str {
    match ev {
        "Stop" => "AgentDash: 回答结束后手机播报任务完成",
        "PermissionRequest" => "AgentDash: 需要权限时手机播报请确认",
        "Notification" => "AgentDash: 权限类通知手机播报请确认",
        _ => "AgentDash 语音提示",
    }
}

/// WorkBuddy 用户配置目录：支持环境变量覆盖，默认 ~/.workbuddy-ai。
fn home() -> PathBuf {
    for key in ["WORKBUDDY_HOME", "WORKBUDDY_CONFIG_DIR"] {
        if let Ok(v) = env::var(key) {
            let t = v.trim();
            if !t.is_empty() && Path::new(t).is_dir() {
                return PathBuf::from(t);
            }
        }
    }
    let base = env::var("USERPROFILE").ok().filter(|s| !s.trim().is_empty())
        .or_else(|| env::var("HOME").ok().filter(|s| !s.trim().is_empty()))
        .unwrap_or_else(|| ".".into());
    PathBuf::from(base).join(".workbuddy-ai")
}

fn exe_path() -> PathBuf {
    env::current_exe().unwrap_or_else(|_| PathBuf::from("agentdash-rust.exe"))
}

/// Git Bash 里用正斜杠；加引号包住空格路径。
fn bash_path(p: &Path) -> String {
    format!("\"{}\"", p.to_string_lossy().replace('\\', "/"))
}

/// 钩子命令：同一个 exe 的 `--hook-notify` 子命令，端口随安装时写入。
fn command_for(port: u16) -> String {
    format!("{} {} --port {}", bash_path(&exe_path()), NOTIFY_FLAG, port)
}

fn norm_slashes(s: &str) -> String {
    s.replace('\\', "/")
}

fn read_json(path: &Path) -> Option<JVal> {
    let raw = fs::read_to_string(path).ok()?;
    let raw = raw.strip_prefix('\u{feff}').unwrap_or(&raw);
    json::parse(raw)
}

fn now_secs() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs() as i64).unwrap_or(0)
}

/// 备份文件名时间戳（UTC，仅用于唯一命名，不用于展示）。
fn stamp() -> String {
    let secs = now_secs();
    let days = secs.div_euclid(86400);
    let sod = secs.rem_euclid(86400);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}{:02}{:02}-{:02}{:02}{:02}",
        y, m, d, sod / 3600, (sod % 3600) / 60, sod % 60)
}

fn backup(path: &Path) -> Option<PathBuf> {
    if !path.exists() {
        return None;
    }
    let dst = PathBuf::from(format!("{}.bak-agentdash-{}", path.display(), stamp()));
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

/// 某个事件组里有没有我们写的条目。两种都认：
///   * 新版：description 带 MARKER；
///   * v1.64 手工装的旧版：command 含 workbuddy_notify.py（没有 marker）。
fn ours_item(item: &JVal) -> bool {
    let hooks = match item.get("hooks") {
        Some(JVal::Arr(hs)) => hs,
        _ => return false,
    };
    for h in hooks {
        let desc = h.get("description").and_then(|v| v.as_str()).unwrap_or("");
        let cmd = h.get("command").and_then(|v| v.as_str()).unwrap_or("");
        if desc.contains(MARKER) || cmd.contains("workbuddy_notify.py") || cmd.contains(NOTIFY_FLAG) {
            return true;
        }
    }
    false
}

fn ours_group(group: &JVal) -> bool {
    let items = match group {
        JVal::Arr(xs) => xs,
        _ => return false,
    };
    items.iter().any(ours_item)
}

fn entry(ev: &str, cmd: &str) -> JVal {
    let hook = JVal::Obj(vec![
        ("type".into(), JVal::Str("command".into())),
        ("command".into(), JVal::Str(cmd.into())),
        ("description".into(), JVal::Str(format!("{} [{}]", desc_for(ev), MARKER))),
        ("timeout".into(), JVal::Num(10.0)),
    ]);
    let mut items = vec![("hooks".into(), JVal::Arr(vec![hook]))];
    if ev == "Notification" {
        items.insert(0, ("matcher".into(), JVal::Str("permission_prompt".into())));
    }
    JVal::Obj(items)
}

fn set_hook_event(hooks_items: &mut Vec<(String, JVal)>, ev: &str, new: Vec<JVal>) {
    if let Some(pos) = hooks_items.iter().position(|(k, _)| k == ev) {
        if new.is_empty() {
            hooks_items.remove(pos);
        } else {
            hooks_items[pos].1 = JVal::Arr(new);
        }
    } else if !new.is_empty() {
        hooks_items.push((ev.to_string(), JVal::Arr(new)));
    }
}

fn status_at(home: &Path, cmd: &str) -> String {
    let settings = home.join("settings.json");
    let cfg = read_json(&settings).unwrap_or(JVal::Obj(Vec::new()));
    let hooks = cfg.get("hooks").cloned().unwrap_or(JVal::Obj(Vec::new()));
    let mut written: Vec<JVal> = Vec::new();
    let mut correct_total = 0usize;
    let mut correct_ok = 0usize;
    for ev in EVENTS {
        let group = hooks.get(ev).cloned().unwrap_or(JVal::Null);
        if ours_group(&group) {
            written.push(JVal::Str(ev.to_string()));
        }
        if let JVal::Arr(items) = &group {
            for item in items {
                if let Some(JVal::Arr(hs)) = item.get("hooks") {
                    for h in hs {
                        let desc = h.get("description").and_then(|v| v.as_str()).unwrap_or("");
                        if desc.contains(MARKER) {
                            correct_total += 1;
                            let c = h.get("command").and_then(|v| v.as_str()).unwrap_or("");
                            if norm_slashes(c) == norm_slashes(cmd) {
                                correct_ok += 1;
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
        ("workbuddy_installed".into(), JVal::Bool(home.is_dir())),
        ("settings_exists".into(), JVal::Bool(settings.is_file())),
        ("script_installed".into(), JVal::Bool(script_installed)),
        ("hook_written".into(), JVal::Arr(written)),
        ("hook_paths_ok".into(), JVal::Bool(all_ok)),
        ("ready".into(), JVal::Bool(ready)),
        ("settings".into(), JVal::Str(norm_slashes(&settings.to_string_lossy()))),
        ("command".into(), JVal::Str(cmd.to_string())),
    ]);
    obj.to_compact()
}

fn fail_json(code: u32, msgs: &[String], error: &str) -> String {
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(false)),
        ("code".into(), JVal::Num(code as f64)),
        ("messages".into(), JVal::Arr(msgs.iter().map(|m| JVal::Str(m.clone())).collect())),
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
    if let Some(b) = backup {
        items.push(("backup".into(), JVal::Str(basename(b))));
    }
    JVal::Obj(items).to_compact()
}

/// 安装：只删自己的三个事件条目，别人的钩子（含 SessionStart）原样保留。
fn install_at(home: &Path, cmd: &str) -> String {
    let msgs: Vec<String> = Vec::new();
    if !home.is_dir() {
        return fail_json(2, &msgs, &format!("没找到 WorkBuddy 用户目录（{}）", home.display()));
    }
    if !exe_path().is_file() {
        return fail_json(2, &msgs, "分发包里缺少 agentdash-rust.exe");
    }
    let settings = home.join("settings.json");
    let mut cfg = match read_json(&settings) {
        Some(v) => v,
        None if settings.exists() => {
            return fail_json(3, &msgs, "settings.json 解析失败，为避免覆盖不自动写入");
        }
        None => JVal::Obj(Vec::new()),
    };
    if !matches!(cfg, JVal::Obj(_)) {
        return fail_json(3, &msgs, "settings.json 顶层不是对象，不自动写入");
    }
    let hooks_val = cfg.get("hooks").cloned().unwrap_or(JVal::Obj(Vec::new()));
    let mut hooks_items = match hooks_val {
        JVal::Obj(items) => items,
        JVal::Null => Vec::new(),
        _ => return fail_json(3, &msgs, "settings.json 的 hooks 不是对象，不自动写入"),
    };

    let bak = backup(&settings);
    for ev in EVENTS {
        let mut old: Vec<JVal> = hooks_items.iter().find(|(k, _)| k == ev)
            .map(|(_, v)| match v {
                JVal::Arr(xs) => xs.clone(),
                _ => Vec::new(),
            })
            .unwrap_or_default();
        old.retain(|g| !ours_item(g));
        old.push(entry(ev, cmd));
        set_hook_event(&mut hooks_items, ev, old);
    }
    cfg.set("hooks", JVal::Obj(hooks_items));
    let text = format!("{}\n", cfg.to_pretty());
    if let Err(e) = write_atomic(&settings, &text) {
        return fail_json(3, &msgs, &format!("写入 settings.json 失败: {}", e));
    }
    let mut msgs = msgs;
    match &bak {
        Some(b) => msgs.push(format!("settings.json 已更新（已备份 {}）", basename(b))),
        None => msgs.push("settings.json 已更新".into()),
    }

    let st = status_at(home, cmd);
    let ready = json::parse(&st)
        .and_then(|v| v.get("ready").and_then(|b| b.as_bool()))
        .unwrap_or(false);
    if !ready {
        if let Some(b) = &bak {
            let _ = fs::copy(b, &settings);
        }
        return fail_json(4, &msgs, &format!("自检失败（已回滚）：{}", st));
    }
    msgs.push("结构自检通过".into());
    ok_json(&msgs, bak.as_deref())
}

/// 断开：删掉自己的三个事件条目，别人的钩子原样保留。
fn uninstall_at(home: &Path) -> String {
    let settings = home.join("settings.json");
    let mut cfg = match read_json(&settings) {
        Some(v) => v,
        None => return ok_json(&["没有 settings.json，无需卸载".to_string()], None),
    };
    if !matches!(cfg, JVal::Obj(_)) {
        return fail_json(3, &[], "hooks 结构异常");
    }
    let hooks_val = cfg.get("hooks").cloned().unwrap_or(JVal::Obj(Vec::new()));
    let mut hooks_items = match hooks_val {
        JVal::Obj(items) => items,
        JVal::Null => Vec::new(),
        _ => return fail_json(3, &[], "hooks 结构异常"),
    };
    let mut touched = false;
    for ev in EVENTS {
        if let Some(pos) = hooks_items.iter().position(|(k, _)| k == ev) {
            if let JVal::Arr(old) = &hooks_items[pos].1 {
                let new: Vec<JVal> = old.iter().filter(|g| !ours_item(g)).cloned().collect();
                if new.len() != old.len() {
                    touched = true;
                    if new.is_empty() {
                        hooks_items.remove(pos);
                    } else {
                        hooks_items[pos].1 = JVal::Arr(new);
                    }
                }
            }
        }
    }
    if !touched {
        return ok_json(&["没有找到 AgentDash 钩子".to_string()], None);
    }
    let bak = backup(&settings);
    cfg.set("hooks", JVal::Obj(hooks_items));
    let text = format!("{}\n", cfg.to_pretty());
    if let Err(e) = write_atomic(&settings, &text) {
        return fail_json(3, &[], &format!("写入 settings.json 失败: {}", e));
    }
    let msg = match &bak {
        Some(b) => format!("已删除 AgentDash 钩子（备份 {}）", basename(b)),
        None => "已删除 AgentDash 钩子".to_string(),
    };
    ok_json(&[msg], None)
}

pub fn status_json() -> String {
    status_at(&home(), &command_for(crate::config::port()))
}

pub fn install() -> String {
    install_at(&home(), &command_for(crate::config::port()))
}

pub fn uninstall() -> String {
    uninstall_at(&home())
}

// ---------------- 通知子命令：`agentdash-rust.exe --hook-notify` ----------------

fn truthy(v: Option<&JVal>) -> bool {
    match v {
        Some(JVal::Bool(b)) => *b,
        Some(JVal::Num(n)) => *n != 0.0,
        Some(JVal::Str(s)) => !s.is_empty(),
        Some(JVal::Arr(a)) => !a.is_empty(),
        Some(JVal::Obj(o)) => !o.is_empty(),
        _ => false,
    }
}

/// 返回 (kind, 摘要)；空 kind 表示这条钩子不用播报。
fn classify(payload: &JVal) -> (&'static str, &'static str) {
    let ev = payload.get("hook_event_name").and_then(|v| v.as_str()).unwrap_or("");
    match ev {
        "Stop" => {
            // stop_hook_active=true 表示是 stop hook 让自己继续，不是真的干完了
            if truthy(payload.get("stop_hook_active")) {
                ("", "")
            } else {
                ("done", TEXT_DONE)
            }
        }
        "PermissionRequest" | "PermissionDenied" => ("approval", TEXT_APPROVAL),
        "Notification" => {
            let ntype = payload.get("notification_type").and_then(|v| v.as_str())
                .unwrap_or("").to_ascii_lowercase();
            let msg = payload.get("message").and_then(|v| v.as_str()).unwrap_or("");
            let ml = msg.to_ascii_lowercase();
            if ntype.contains("permission") || ml.contains("permission") || msg.contains("权限") {
                ("approval", TEXT_APPROVAL)
            } else {
                // idle_prompt / auth_success 等不是用户要的提示，保持安静
                ("", "")
            }
        }
        _ => ("", ""),
    }
}

fn mask_sk(tok: &str) -> Option<String> {
    let rest = tok.strip_prefix("sk-")?;
    if rest.len() >= 6 && rest.chars().all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') {
        Some("[redacted]".into())
    } else {
        None
    }
}

fn mask_token_kv(tok: &str) -> Option<String> {
    let lower = tok.to_ascii_lowercase();
    let rest = lower.strip_prefix("token=")?;
    if rest.len() >= 8 && rest.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-')) {
        Some("token=[redacted]".into())
    } else {
        None
    }
}

/// 脱敏：凭证/Bearer/token=/32 位以上 hex/长 base64 一律不留在事件文本里；
/// 再压空白、截 40 字。我们实际只发固定短句，这里是兜底。
fn clean(s: &str) -> String {
    let mut out: Vec<String> = Vec::new();
    let mut prev_bearer = false;
    for tok in s.split_whitespace() {
        let lower = tok.to_ascii_lowercase();
        let masked = if prev_bearer && tok.len() >= 8
            && tok.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-')) {
            "[redacted]".to_string()
        } else if let Some(v) = mask_sk(tok) {
            v
        } else if let Some(v) = mask_token_kv(tok) {
            v
        } else if tok.len() >= 32 && tok.chars().all(|c| c.is_ascii_hexdigit()) {
            "[redacted]".to_string()
        } else if tok.len() >= 40
            && tok.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '/' | '=')) {
            "[redacted]".to_string()
        } else {
            tok.to_string()
        };
        prev_bearer = lower == "bearer";
        out.push(masked);
    }
    out.join(" ").chars().take(TEXT_MAX).collect()
}

pub(crate) fn arg_port(args: &[String]) -> Option<u16> {
    let mut it = args.iter();
    while let Some(a) = it.next() {
        if a == "--port" {
            if let Some(v) = it.next() {
                if let Ok(p) = v.trim().parse::<u16>() {
                    if p > 0 {
                        return Some(p);
                    }
                }
            }
        }
    }
    None
}

/// 钩子进程的看板端口：命令行 --port 优先，其次 AGENTDASH_RUST_PORT，最后默认 18865。
fn notify_port(args: &[String]) -> u16 {
    if let Some(p) = arg_port(args) {
        return p;
    }
    if let Ok(v) = env::var("AGENTDASH_RUST_PORT") {
        if let Ok(p) = v.trim().parse::<u16>() {
            if p > 0 {
                return p;
            }
        }
    }
    crate::config::DEFAULT_PORT
}

/// r0.15：给其它通知模块（HERMES）复用的原始 POST：调用方自己负责脱敏/截断。
pub(crate) fn post_event_any(port: u16, source: &str, kind: &str, text: &str) -> bool {
    let token = crate::config::token();
    if token.is_empty() {
        return false;
    }
    let body = JVal::Obj(vec![
        ("source".into(), JVal::Str(source.into())),
        ("kind".into(), JVal::Str(kind.into())),
        ("text".into(), JVal::Str(text.into())),
    ]).to_compact();
    let addr = match format!("127.0.0.1:{}", port).parse() {
        Ok(a) => a,
        Err(_) => return false,
    };
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_secs(3)) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(3)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(3)));
    let req = format!(
        "POST /api/events HTTP/1.1\r\nHost: 127.0.0.1:{}\r\nContent-Type: application/json\r\nX-Token: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        port, token, body.as_bytes().len());
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    if stream.write_all(body.as_bytes()).is_err() {
        return false;
    }
    let _ = stream.flush();
    let mut resp = Vec::new();
    let _ = stream.read_to_end(&mut resp);
    let text = String::from_utf8_lossy(&resp);
    let code = text.lines().next()
        .and_then(|l| l.split_whitespace().nth(1))
        .and_then(|c| c.parse::<u16>().ok())
        .unwrap_or(0);
    (200..300).contains(&code)
}

fn post_event(port: u16, kind: &str, text: &str) -> bool {
    post_event_any(port, SOURCE, kind, &clean(text))
}

/// `--hook-install` / `--hook-uninstall` / `--hook-status`：给安装脚本 / 诊断用的小命令。
/// 返回 None 表示命令行里没有这些开关（继续走正常启动）。
pub fn run_cli(args: &[String]) -> Option<i32> {
    let (res, install_like) = if args.iter().any(|a| a == "--hook-install") {
        (install(), true)
    } else if args.iter().any(|a| a == "--hook-uninstall") {
        (uninstall(), true)
    } else if args.iter().any(|a| a == "--hook-status") {
        (status_json(), false)
    } else {
        return None;
    };
    println!("{}", res);
    let ok = json::parse(&res)
        .and_then(|v| v.get("ok").and_then(|b| b.as_bool()))
        .unwrap_or(true);
    Some(if install_like && !ok { 1 } else { 0 })
}

/// `--hook-notify` 入口。返回进程退出码：普通钩子永远 0（失败不拖累 WorkBuddy）。
pub fn run_notify(args: &[String]) -> i32 {
    if env::var("AGENTDASH_WB_NOTIFY").map(|v| v == "0").unwrap_or(false) {
        return 0;
    }
    let port = notify_port(args);
    if args.iter().any(|a| a == "--print-config") {
        let tok = crate::config::token();
        println!("dashboard_dir={}", crate::config::dashboard_dir().display());
        println!("port={}", port);
        println!("token={}", if tok.is_empty() { "<missing>" } else { "<set>" });
        println!("lang={}", crate::config::locale());
        return 0;
    }
    if args.iter().any(|a| a == "--selftest") {
        let ok = post_event(port, "done", "WorkBuddy 语音提示自测");
        println!("selftest {}", if ok { "ok" } else { "failed" });
        return if ok { 0 } else { 1 };
    }
    let mut raw = String::new();
    let _ = std::io::stdin().read_to_string(&mut raw);
    let payload = if raw.trim().is_empty() {
        JVal::Obj(Vec::new())
    } else {
        json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()))
    };
    let (kind, text) = classify(&payload);
    if !kind.is_empty() {
        let _ = post_event(port, kind, text);
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static SEQ: AtomicUsize = AtomicUsize::new(0);

    fn tmp_home(tag: &str) -> PathBuf {
        let n = SEQ.fetch_add(1, Ordering::SeqCst);
        let p = env::temp_dir().join(format!(
            "agentdash-rust-wb-{}-{}-{}", std::process::id(), tag, n));
        let _ = fs::remove_dir_all(&p);
        fs::create_dir_all(&p).unwrap();
        p
    }

    #[test]
    fn install_status_uninstall_roundtrip() {
        let home = tmp_home("round");
        let settings = home.join("settings.json");
        let original = r#"{
  "other": {"x": 1},
  "hooks": {
    "SessionStart": [{"hooks": [{"type": "command", "command": "echo keep", "timeout": 10}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "\"C:/old/pythonw.exe\" \"C:/old/workbuddy_notify.py\"", "description": "old", "timeout": 10}]}]
  }
}"#;
        fs::write(&settings, original).unwrap();
        let cmd = "\"C:/fake/agentdash-rust.exe\" --hook-notify --port 18865";

        let res = json::parse(&install_at(&home, cmd)).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(true));
        assert!(res.get("backup").and_then(|v| v.as_str()).is_some());

        let st = json::parse(&status_at(&home, cmd)).unwrap();
        assert_eq!(st.get("ready").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(st.get("hook_paths_ok").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(st.get("workbuddy_installed").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(st.get("settings_exists").and_then(|v| v.as_bool()), Some(true));
        match st.get("hook_written") {
            Some(JVal::Arr(xs)) => assert_eq!(xs.len(), 3),
            _ => panic!("hook_written not array"),
        }

        let cfg = read_json(&settings).unwrap();
        assert_eq!(cfg.get("other").and_then(|v| v.get("x")).and_then(|v| v.as_f64()), Some(1.0));
        let hooks = cfg.get("hooks").unwrap();
        let raw = fs::read_to_string(&settings).unwrap();
        assert!(raw.contains("echo keep"));
        assert!(!raw.contains("workbuddy_notify.py"));
        assert!(raw.contains(NOTIFY_FLAG));
        match hooks.get("Stop") {
            Some(JVal::Arr(xs)) => assert_eq!(xs.len(), 1),
            _ => panic!("Stop not array"),
        }

        // 幂等：再装一次不重复
        let res2 = json::parse(&install_at(&home, cmd)).unwrap();
        assert_eq!(res2.get("ok").and_then(|v| v.as_bool()), Some(true));
        let cfg2 = read_json(&settings).unwrap();
        match cfg2.get("hooks").and_then(|h| h.get("Stop")) {
            Some(JVal::Arr(xs)) => assert_eq!(xs.len(), 1),
            _ => panic!("Stop not array"),
        }

        // 命令不一致 → 未就绪
        let st_bad = json::parse(&status_at(&home, "\"C:/other.exe\" --hook-notify --port 18865")).unwrap();
        assert_eq!(st_bad.get("hook_paths_ok").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(st_bad.get("ready").and_then(|v| v.as_bool()), Some(false));

        let un = json::parse(&uninstall_at(&home)).unwrap();
        assert_eq!(un.get("ok").and_then(|v| v.as_bool()), Some(true));
        let cfg3 = read_json(&settings).unwrap();
        let hooks3 = cfg3.get("hooks").unwrap();
        assert!(hooks3.get("SessionStart").is_some());
        assert!(hooks3.get("Stop").is_none());
        assert!(hooks3.get("PermissionRequest").is_none());
        assert!(hooks3.get("Notification").is_none());
        assert_eq!(cfg3.get("other").and_then(|v| v.get("x")).and_then(|v| v.as_f64()), Some(1.0));
        let st3 = json::parse(&status_at(&home, cmd)).unwrap();
        assert_eq!(st3.get("ready").and_then(|v| v.as_bool()), Some(false));

        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn bad_settings_not_overwritten() {
        let home = tmp_home("bad");
        let settings = home.join("settings.json");
        fs::write(&settings, "not json").unwrap();
        let res = json::parse(&install_at(&home, "x --hook-notify")).unwrap();
        assert_eq!(res.get("ok").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(res.get("code").and_then(|v| v.as_f64()), Some(3.0));
        assert_eq!(fs::read_to_string(&settings).unwrap(), "not json");
        let _ = fs::remove_dir_all(&home);
    }

    #[test]
    fn classify_events() {
        let p = json::parse(r#"{"hook_event_name":"Stop"}"#).unwrap();
        assert_eq!(classify(&p), ("done", TEXT_DONE));
        let p = json::parse(r#"{"hook_event_name":"Stop","stop_hook_active":true}"#).unwrap();
        assert_eq!(classify(&p), ("", ""));
        let p = json::parse(r#"{"hook_event_name":"PermissionRequest"}"#).unwrap();
        assert_eq!(classify(&p), ("approval", TEXT_APPROVAL));
        let p = json::parse(r#"{"hook_event_name":"Notification","notification_type":"permission_prompt"}"#).unwrap();
        assert_eq!(classify(&p), ("approval", TEXT_APPROVAL));
        let p = json::parse(r#"{"hook_event_name":"Notification","message":"需要权限"}"#).unwrap();
        assert_eq!(classify(&p), ("approval", TEXT_APPROVAL));
        let p = json::parse(r#"{"hook_event_name":"Notification","notification_type":"idle_prompt"}"#).unwrap();
        assert_eq!(classify(&p), ("", ""));
        let p = json::parse(r#"{"hook_event_name":"Other"}"#).unwrap();
        assert_eq!(classify(&p), ("", ""));
    }

    #[test]
    fn clean_masks_secrets() {
        assert_eq!(clean("sk-abcdef123456"), "[redacted]");
        assert_eq!(clean("Bearer abcdefgh12345"), "Bearer [redacted]");
        assert_eq!(clean("token=abcdefgh12345678"), "token=[redacted]");
        assert_eq!(clean("0123456789abcdef0123456789abcdef"), "[redacted]");
        assert_eq!(clean("WorkBuddy  任务完成"), "WorkBuddy 任务完成");
    }

    #[test]
    fn entry_structure() {
        let e = entry("Notification", "cmd");
        assert_eq!(e.get("matcher").and_then(|v| v.as_str()), Some("permission_prompt"));
        let e2 = entry("Stop", "cmd");
        assert!(e2.get("matcher").is_none());
        assert!(ours_group(&JVal::Arr(vec![e2.clone()])));
        assert!(ours_group(&JVal::Arr(vec![e])));
    }
}
