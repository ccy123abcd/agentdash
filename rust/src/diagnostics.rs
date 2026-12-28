//! r0.18：匿名诊断（对齐 dashboard/diagnostics.py），默认关闭 opt-in。
//! 只收脱敏摘要：版本 / OS / 链路大类 / 错误摘要；绝不收 token / 码 / fp / IP / 路径 / 画面 / 录音。
//! 默认只写本地 logs/diagnostics.log；用户主动开且配置端点才 POST。
use std::collections::HashSet;
use std::fs;
use std::io::Write;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::config;
use crate::http_client;
use crate::json::{self, JVal};

const MAX_EVENTS: usize = 50;
const UA: &str = "AgentDash-Diag/1.0";
static EVENTS: OnceLock<Mutex<Vec<JVal>>> = OnceLock::new();

fn ring() -> &'static Mutex<Vec<JVal>> {
    EVENTS.get_or_init(|| Mutex::new(Vec::new()))
}

fn now() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64).unwrap_or(0)
}

fn cfg() -> JVal {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()))
}

fn enabled() -> bool {
    // 加载项版硬关闭匿名诊断：不上传任何遥测数据。
    if config::is_addon() { return false; }
    cfg().get("diag_enabled").and_then(|v| v.as_bool()).unwrap_or(false)
}

fn endpoint() -> String {
    cfg().get("diag_endpoint").and_then(|v| v.as_str())
        .unwrap_or("").trim().to_string()
}

// ---------------------------------------------------------------- 脱敏

fn take_while_chars(chars: &[char], start: usize, stop: &dyn Fn(char) -> bool) -> usize {
    let mut i = start;
    while i < chars.len() && !stop(chars[i]) {
        i += 1;
    }
    i
}

fn repl(chars: &[char], ranges: Vec<(usize, usize, &str)>) -> String {
    let mut out = String::new();
    let mut at = 0usize;
    for (s, e, text) in ranges {
        if s < at || e > chars.len() || e < s {
            continue;
        }
        for c in &chars[at..s] {
            out.push(*c);
        }
        out.push_str(text);
        at = e;
    }
    for c in &chars[at..] {
        out.push(*c);
    }
    out
}

fn token_stop(c: char) -> bool {
    c.is_whitespace() || c == '"' || c == '\''
}

fn redact_windows_paths(chars: &[char]) -> Vec<(usize, usize, &'static str)> {
    let mut ranges = Vec::new();
    let mut i = 0usize;
    while i + 2 < chars.len() {
        if chars[i].is_ascii_alphabetic() && chars[i + 1] == ':' &&
            (chars[i + 2] == '\\' || chars[i + 2] == '/') {
            let end = take_while_chars(chars, i, &token_stop);
            if end > i + 3 {
                ranges.push((i, end, "[path]"));
                i = end;
                continue;
            }
        }
        i += 1;
    }
    ranges
}

fn redact_user_paths(chars: &[char]) -> Vec<(usize, usize, &'static str)> {
    let mut ranges = Vec::new();
    let text: String = chars.iter().collect();
    let lower = text.to_ascii_lowercase();
    for needle in ["users\\", "users/", "home\\", "home/", "用户\\", "用户/"] {
        let mut from = 0usize;
        while let Some(pos) = lower[from..].find(needle) {
            let byte = from + pos;
            // byte → char 索引（needle 都是 ASCII/中文边界安全）
            let ci = text[..byte].chars().count();
            let word_len = if needle.starts_with("用户") { 2 } else { 4 };
            let end = take_while_chars(chars, ci + word_len + 1, &token_stop);
            ranges.push((ci, end.max(ci + word_len + 1), "[path]"));
            from = byte + needle.len();
        }
    }
    ranges
}

fn redact_tokens(chars: &[char]) -> Vec<(usize, usize, &'static str)> {
    let mut ranges = Vec::new();
    let text: String = chars.iter().collect();
    let lower = text.to_ascii_lowercase();
    for needle in ["token=", "code=", "key=", "fp="] {
        let mut from = 0usize;
        while let Some(pos) = lower[from..].find(needle) {
            let byte = from + pos;
            let ci = text[..byte].chars().count();
            let vstart = ci + needle.len();
            let mut vend = vstart;
            while vend < chars.len() && !token_stop(chars[vend]) && chars[vend] != '&' {
                vend += 1;
            }
            if vend > vstart {
                ranges.push((vstart, vend, "[redacted]"));
            }
            from = byte + needle.len();
        }
    }
    ranges
}

fn redact_special_tokens(chars: &[char]) -> Vec<(usize, usize, &'static str)> {
    let mut ranges = Vec::new();
    let mut i = 0usize;
    while i < chars.len() {
        if token_stop(chars[i]) || chars[i] == '&' || chars[i] == '=' {
            i += 1;
            continue;
        }
        let end = take_while_chars(chars, i, &|c| token_stop(c) || c == '&' || c == '=');
        let tok: String = chars[i..end].iter().collect();
        if tok.contains('@') && tok.split('@').nth(1).map(|s| s.contains('.')).unwrap_or(false) {
            ranges.push((i, end, "[email]"));
        } else if tok.split('.').count() == 4 && tok.chars().all(|c| c.is_ascii_digit() || c == '.') {
            let ok = tok.split('.').all(|p| {
                !p.is_empty() && p.len() <= 3 && p.parse::<u8>().is_ok()
            });
            if ok {
                ranges.push((i, end, "[ip]"));
            }
        }
        i = end.max(i + 1);
    }
    ranges
}

/// 把敏感串从摘要里抹掉——宁可少报，不可泄露。
pub fn redact(text: &str) -> String {
    if text.is_empty() {
        return String::new();
    }
    let c = cfg();
    let mut s = text.to_string();
    for key in ["token", "license_code", "device_fp"] {
        if let Some(v) = c.get(key).and_then(|x| x.as_str()) {
            if v.len() >= 4 {
                s = s.replace(v, "[redacted]");
            }
        }
    }
    let chars: Vec<char> = s.chars().collect();
    let mut ranges = Vec::new();
    ranges.extend(redact_windows_paths(&chars));
    ranges.extend(redact_user_paths(&chars));
    ranges.extend(redact_tokens(&chars));
    ranges.extend(redact_special_tokens(&chars));
    ranges.sort_by_key(|r| r.0);
    s = repl(&chars, ranges);
    s.chars().take(500).collect()
}

/// 主流程调用：记一条脱敏摘要，永不抛异常。
pub fn note(kind: &str, detail: &str) {
    let rec = JVal::Obj(vec![
        ("t".into(), JVal::Num(now() as f64)),
        ("kind".into(), JVal::Str(redact(kind))),
        ("detail".into(), JVal::Str(redact(detail))),
    ]);
    let mut g = ring().lock().unwrap();
    g.push(rec);
    if g.len() > MAX_EVENTS {
        let extra = g.len() - MAX_EVENTS;
        g.drain(..extra);
    }
}

pub fn note_exception(kind: &str, err: &str) {
    note(kind, err);
}

fn link_type() -> &'static str {
    let n = crate::netinfo::info();
    if !n.usb.is_empty() {
        "usb"
    } else if !n.wifi.is_empty() {
        "wifi"
    } else {
        "unknown"
    }
}

fn collect() -> JVal {
    let events = { ring().lock().unwrap().clone() };
    let arch = match std::env::consts::ARCH {
        "x86_64" => "AMD64",
        "aarch64" => "ARM64",
        other => other,
    };
    let os_ver = {
        let s = crate::hardware::sysinfo_json();
        json::parse(&s).and_then(|v| v.get("os_ver").and_then(|x| x.as_str()).map(|x| x.to_string()))
            .unwrap_or_default()
    };
    JVal::Obj(vec![
        ("schema".into(), JVal::Num(1.0)),
        ("app".into(), JVal::Str("AgentDash".into())),
        ("version".into(), JVal::Str(config::version())),
        ("env".into(), JVal::Obj(vec![
            ("os".into(), JVal::Str("Windows".into())),
            ("os_ver".into(), JVal::Str(os_ver)),
            ("arch".into(), JVal::Str(arch.into())),
        ])),
        ("link".into(), JVal::Str(link_type().into())),
        ("events".into(), JVal::Arr(events)),
        ("ts".into(), JVal::Num(now() as f64)),
    ])
}

fn local_write(report: &JVal) {
    let p = config::logs_dir().join("diagnostics.log");
    if let Some(parent) = p.parent() {
        let _ = fs::create_dir_all(parent);
    }
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(p) {
        let _ = writeln!(f, "{}", report.to_compact());
    }
}

/// 设置页「发送反馈」：opt-in 时才外发，任何失败都静默且只给通用文案。
pub fn send(reason: &str) -> String {
    let mut report = collect();
    if let JVal::Obj(ref mut items) = report {
        items.push(("reason".into(), JVal::Str(reason.chars().take(40).collect())));
    }
    local_write(&report);
    if !enabled() {
        return "{\"ok\":false,\"sent\":false,\"reason\":\"disabled\",\"msg\":\"匿名诊断未开启\"}".into();
    }
    let ep = endpoint();
    if ep.is_empty() {
        return "{\"ok\":false,\"sent\":false,\"reason\":\"no_endpoint\",\"msg\":\"未配置回传端点，已存本地日志\"}".into();
    }
    let headers = [("Content-Type", "application/json"), ("User-Agent", UA)];
    let body = report.to_compact();
    let resp = http_client::request("POST", &ep, &headers, Some(body.as_bytes()), 12);
    if (200..300).contains(&resp.code) {
        format!("{{\"ok\":true,\"sent\":true,\"status\":{},\"msg\":\"已发送\"}}", resp.code)
    } else {
        "{\"ok\":false,\"sent\":false,\"reason\":\"send_failed\",\"msg\":\"发送失败，已存本地日志\"}".into()
    }
}

pub fn preview() -> String {
    JVal::Obj(vec![
        ("fields".into(), JVal::Arr(vec![
            "version", "os", "os_ver", "arch", "link", "events(kind,detail)"
        ].into_iter().map(|s| JVal::Str(s.into())).collect())),
        ("excluded".into(), JVal::Arr(vec![
            "token", "license_code", "device_fp", "ip", "camera_frame", "audio", "file_path"
        ].into_iter().map(|s| JVal::Str(s.into())).collect())),
        ("event_count".into(), JVal::Num(ring().lock().unwrap().len() as f64)),
        ("enabled".into(), JVal::Bool(enabled())),
        ("endpoint_configured".into(), JVal::Bool(!endpoint().is_empty())),
    ]).to_compact()
}

/// 后台扫现有日志里的 ERROR / Traceback 摘要（默认关时连读都不读）。
fn watch_loop() {
    let mut seen: HashSet<String> = HashSet::new();
    loop {
        if enabled() {
            for name in ["tray-v2.log", "watchdog.log", "run.log"] {
                let p: PathBuf = config::logs_dir().join(name);
                let text = fs::read_to_string(&p).unwrap_or_default();
                for line in text.lines().rev().take(300) {
                    let low = line.to_ascii_lowercase();
                    let hit = ["error", "traceback", "exception", "failed", "失败", "错误"]
                        .iter().any(|k| low.contains(k));
                    if !hit {
                        continue;
                    }
                    let t = line.trim().chars().take(160).collect::<String>();
                    let key = format!("{}|{}", name, t);
                    if seen.insert(key) {
                        note(&format!("log.{}", name), &t);
                        if seen.len() > 200 {
                            seen.clear();
                        }
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_secs(60));
    }
}

pub fn start_watcher() {
    let _ = std::thread::Builder::new().name("diag-watcher".into()).spawn(watch_loop);
}

/// 供闸门验证脱敏口径（本地纯函数，不发网络）。
pub fn preview_report_json() -> String {
    collect().to_compact()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn redact_removes_path_ip_email_and_kv() {
        let ip = format!("192.168.{}.{}", 1, 50);
        let s = format!("C:\\Users\\me\\secret.log token=abc123 ip {} a@b.com fp=deadbeef", ip);
        let out = redact(&s);
        assert!(!out.contains(&ip), "{}", out);
        assert!(!out.contains("a@b.com"), "{}", out);
        assert!(!out.contains("C:\\Users"), "{}", out);
        assert!(out.contains("[ip]") && out.contains("[email]") && out.contains("[path]"));
        assert!(out.contains("token=[redacted]") && out.contains("fp=[redacted]"), "{}", out);
    }

    #[test]
    fn redact_keeps_plain_text() {
        assert_eq!(redact("一切正常"), "一切正常");
    }
}
