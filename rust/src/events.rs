//! r0.04：AI Agent 事件流（对齐 dashboard/server.py::append_event/read_events）。
//! 服务端统一分配单调 id、按 kind 决定播报短句，前端/调用方不能自报 speak。
//! 落盘格式与 Python 完全一致（events.jsonl，一行一个 JSON），两版可互为回退。
use std::fs;
use std::io::Write;
use std::path::Path;
#[cfg(test)]
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

use crate::{config, json};
use crate::json::JVal;

static FILE_LOCK: OnceLock<Mutex<()>> = OnceLock::new();

fn lock() -> &'static Mutex<()> {
    FILE_LOCK.get_or_init(|| Mutex::new(()))
}

fn now_ms() -> i64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64).unwrap_or(0)
}

/// 不引 chrono：把 epoch 秒转成本地日期串。本机时区偏移由系统 API 拿不到时按 UTC 记，
/// 只用于看板展示（Python 用 time.strftime 也是本机时区），误差只影响显示秒数前的日期。
fn now_text() -> String {
    let secs = now_ms() / 1000;
    let days = secs.div_euclid(86400);
    let sod = secs.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}",
        y, m, d, sod / 3600, (sod % 3600) / 60, sod % 60)
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

fn read_lines(path: &Path) -> Vec<JVal> {
    let raw = match fs::read(path) {
        Ok(b) => b,
        Err(_) => return Vec::new(),
    };
    // 与 Python 一致：文件超过 64KB 只从尾部 64KB 读，跳过半行。
    let start = if raw.len() > 65536 { raw.len() - 65536 } else { 0 };
    let bytes = if start > 0 {
        match raw[start..].iter().position(|b| *b == b'\n') {
            Some(i) => &raw[start + i + 1..],
            None => &raw[start..],
        }
    } else { &raw[..] };
    let text = String::from_utf8_lossy(bytes);
    text.lines().filter_map(|l| json::parse(l)).collect()
}

pub fn cursor_of(path: &Path) -> i64 {
    let last = read_lines(path).iter()
        .filter_map(|e| e.get("id").and_then(|v| v.as_f64()))
        .fold(0i64, |m, n| m.max(n as i64));
    last.max(now_ms())
}

fn speakable(kind: &str) -> bool {
    matches!(kind, "done" | "error" | "fallback" | "approval" | "need_input")
}

fn speak_text(kind: &str) -> String {
    let raw = config::tts_strings(&config::locale());
    let table = json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()));
    table.get(kind).and_then(|v| v.as_str()).map(|s| s.to_string())
        .or_else(|| table.get("fallback").and_then(|v| v.as_str()).map(|s| s.to_string()))
        .unwrap_or_else(|| "出问题了，看一下".into())
}

fn field(body: &JVal, key: &str, max: usize) -> String {
    body.get(key).and_then(|v| v.as_str()).unwrap_or("")
        .trim().chars().take(max).collect()
}

pub fn append_to(path: &Path, body_text: &str) -> Result<String, String> {
    let body = json::parse(body_text).ok_or_else(|| "bad request".to_string())?;
    append_val(path, &body)
}

pub fn append_val(path: &Path, body: &JVal) -> Result<String, String> {
    let text = field(body, "text", 160);
    if text.is_empty() {
        return Err("empty event".into());
    }
    let source = {
        let s = field(body, "source", 24);
        if s.is_empty() { "AGENT".to_string() } else { s }
    };
    let kind = {
        let k = field(body, "kind", 24).to_ascii_lowercase();
        if k.is_empty() { "info".to_string() } else { k }
    };
    let _g = lock().lock().unwrap();
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("建日志目录失败: {}", e))?;
    }
    let id = cursor_of(path) + 1;
    let can_speak = speakable(&kind);
    let spoken = if can_speak { speak_text(&kind) } else { String::new() };
    let ev = JVal::Obj(vec![
        ("id".into(), JVal::Num(id as f64)),
        ("ts".into(), JVal::Str(now_text())),
        ("source".into(), JVal::Str(source)),
        ("kind".into(), JVal::Str(kind)),
        ("text".into(), JVal::Str(text)),
        ("speak".into(), JVal::Bool(can_speak)),
        ("speak_text".into(), JVal::Str(spoken)),
    ]);
    let line = ev.to_compact();
    let mut f = fs::OpenOptions::new().create(true).append(true).open(path)
        .map_err(|e| format!("写事件失败: {}", e))?;
    writeln!(f, "{}", line).map_err(|e| format!("写事件失败: {}", e))?;
    drop(f);
    // 和 Python 一样压到最近 500 行，避免长期跑撑爆。
    if fs::metadata(path).map(|m| m.len()).unwrap_or(0) > 512 * 1024 {
        let lines = read_lines(path);
        let keep: Vec<JVal> = lines.into_iter().rev().take(500).collect::<Vec<_>>()
            .into_iter().rev().collect();
        let mut text = String::new();
        for e in keep { text.push_str(&e.to_compact()); text.push('\n'); }
        let _ = fs::write(path, text);
    }
    Ok(line)
}

pub fn read_json(path: &Path, after: i64, limit: usize) -> String {
    let _g = lock().lock().unwrap();
    let mut events: Vec<JVal> = read_lines(path).into_iter().rev().take(limit).collect();
    events.reverse();
    if after > 0 {
        events.retain(|e| e.get("id").and_then(|v| v.as_f64()).unwrap_or(0.0) > after as f64);
    }
    JVal::Obj(vec![
        ("cursor".into(), JVal::Num(cursor_of(path) as f64)),
        ("events".into(), JVal::Arr(events)),
    ]).to_compact()
}

pub fn append(body: &str) -> Result<String, String> { append_to(&config::events_path(), body) }
pub fn read(after: i64, limit: usize) -> String { read_json(&config::events_path(), after, limit) }

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp() -> PathBuf {
        std::env::temp_dir().join(format!("agentdash-rust-events-{}-{}.jsonl",
            std::process::id(), now_ms()))
    }

    #[test]
    fn append_assigns_id_and_speak_text() {
        let p = tmp();
        let line = append_to(&p, r#"{"source":"HERMES","kind":"done","text":"任务结束"}"#).unwrap();
        let ev = json::parse(&line).unwrap();
        assert!(ev.get("id").and_then(|v| v.as_f64()).unwrap() > 0.0);
        assert_eq!(ev.get("speak").and_then(|v| v.as_bool()), Some(true));
        // 播报短句跟随系统语言（中文 Windows 是「任务完成了」，英文 Windows 是
        // "Task complete."）；这里按当前 locale 的 TTS 表取 done 短句做断言，
        // 避免 GitHub Actions 英文 runner 上因硬编码中文而失败。
        let expect = {
            let raw = config::tts_strings(&config::locale());
            let table = json::parse(&raw).unwrap();
            table.get("done").and_then(|v| v.as_str()).unwrap_or("").to_string()
        };
        assert!(!expect.is_empty(), "tts table must define a done phrase");
        assert_eq!(ev.get("speak_text").and_then(|v| v.as_str()), Some(expect.as_str()));
        let out = read_json(&p, 0, 10);
        assert!(out.contains("任务结束"));
        let _ = fs::remove_file(&p);
    }

    #[test]
    fn empty_text_rejected() {
        let p = tmp();
        assert!(append_to(&p, r#"{"kind":"info","text":""}"#).is_err());
        let _ = fs::remove_file(&p);
    }
}
