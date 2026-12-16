//! r0.18：Claude Code 只读 L0 适配器（对齐 dashboard/claude_l0.py）。
//! 只读 ~/.claude/projects/<项目>/<会话>.jsonl 的新增行；事件只有来源 / 项目名 / 类型，
//! 不读 prompt、不读回复正文、不读凭证；首次见文件从末尾开始，历史不重放。
use std::collections::{HashMap, HashSet};
use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::config;
use crate::json::{self, JVal};

const MAX_LINE: usize = 512 * 1024;
const KEEP_STATE: usize = 400;

struct St {
    started: bool,
    offsets: HashMap<String, u64>,
    seen: HashSet<String>,
    files: usize,
    events: usize,
    last_poll: String,
    last_event: String,
    error: String,
}

static STATE: OnceLock<Mutex<St>> = OnceLock::new();

fn state() -> &'static Mutex<St> {
    STATE.get_or_init(|| Mutex::new(St {
        started: false,
        offsets: HashMap::new(),
        seen: HashSet::new(),
        files: 0,
        events: 0,
        last_poll: String::new(),
        last_event: String::new(),
        error: String::new(),
    }))
}

fn now_text() -> String {
    let secs = SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64).unwrap_or(0);
    let days = secs.div_euclid(86400);
    let sod = secs.rem_euclid(86400);
    let (y, m, d) = civil(days);
    format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}",
        y, m, d, sod / 3600, (sod % 3600) / 60, sod % 60)
}

fn civil(z: i64) -> (i64, i64, i64) {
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

fn poll_sec() -> u64 {
    let v = std::env::var("AGENTDASH_CLAUDE_POLL").ok()
        .and_then(|s| s.parse::<f64>().ok()).unwrap_or(3.0);
    v.max(1.0) as u64
}

pub fn root() -> PathBuf {
    if let Ok(p) = std::env::var("AGENTDASH_CLAUDE_DIR") {
        if !p.trim().is_empty() {
            return PathBuf::from(p.trim());
        }
    }
    if let Ok(base) = std::env::var("CLAUDE_CONFIG_DIR") {
        if !base.trim().is_empty() {
            return PathBuf::from(base.trim()).join("projects");
        }
    }
    let home = std::env::var("USERPROFILE").unwrap_or_default();
    PathBuf::from(home).join(".claude").join("projects")
}

fn state_path() -> PathBuf {
    if let Ok(p) = std::env::var("AGENTDASH_RUST_CLAUDE_STATE") {
        if !p.trim().is_empty() {
            return PathBuf::from(p.trim());
        }
    }
    config::logs_dir().join("claude_offsets.json")
}

fn load_state() {
    let raw = fs::read_to_string(state_path()).unwrap_or_default();
    let v = match json::parse(&raw) {
        Some(v) => v,
        None => return,
    };
    if let JVal::Obj(items) = v {
        let mut g = state().lock().unwrap();
        g.offsets = items.into_iter()
            .filter_map(|(k, v)| v.as_f64().map(|n| (k, n as u64)))
            .collect();
    }
}

fn save_state() {
    let mut items: Vec<(String, u64)> = {
        let g = state().lock().unwrap();
        g.offsets.iter().map(|(k, v)| (k.clone(), *v)).collect()
    };
    items.sort_by_key(|x| x.1);
    if items.len() > KEEP_STATE {
        items.drain(..items.len() - KEEP_STATE);
    }
    let body = JVal::Obj(items.into_iter()
        .map(|(k, v)| (k, JVal::Num(v as f64))).collect()).to_compact();
    let p = state_path();
    if let Some(parent) = p.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp = p.with_extension("json.tmp");
    if fs::write(&tmp, body.as_bytes()).is_ok() {
        let _ = fs::rename(&tmp, &p);
    }
}

fn mtime(path: &Path) -> u64 {
    fs::metadata(path).and_then(|m| m.modified()).ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs()).unwrap_or(0)
}

fn files_now() -> Vec<PathBuf> {
    let root = root();
    let mut out: Vec<(u64, PathBuf)> = Vec::new();
    let projects = match fs::read_dir(&root) {
        Ok(rd) => rd,
        Err(_) => return Vec::new(),
    };
    for ent in projects.flatten() {
        if !ent.file_type().map(|t| t.is_dir()).unwrap_or(false) {
            continue;
        }
        if let Ok(rd) = fs::read_dir(ent.path()) {
            for f in rd.flatten() {
                let name = f.file_name().to_string_lossy().to_string();
                if !name.ends_with(".jsonl") {
                    continue;
                }
                let p = f.path();
                if p.is_file() {
                    out.push((mtime(&p), p));
                }
            }
        }
    }
    out.sort_by_key(|x| x.0);
    out.into_iter().map(|x| x.1).collect()
}

fn read_new(path: &Path) -> (Option<u64>, Vec<Vec<u8>>) {
    let size = match fs::metadata(path) {
        Ok(m) => m.len(),
        Err(_) => return (None, Vec::new()),
    };
    let key = path.to_string_lossy().to_string();
    let mut g = state().lock().unwrap();
    let saved = match g.offsets.get(&key) {
        Some(v) => *v,
        None => {
            g.offsets.insert(key, size);
            return (Some(size), Vec::new());
        }
    };
    let start = if size < saved { 0 } else { saved };
    if size == start {
        return (Some(start), Vec::new());
    }
    let mut f = match File::open(path) {
        Ok(f) => f,
        Err(_) => return (Some(start), Vec::new()),
    };
    if f.seek(SeekFrom::Start(start)).is_err() {
        return (Some(start), Vec::new());
    }
    let mut buf = Vec::new();
    let want = (size - start).min(4 * 1024 * 1024) as usize;
    if f.take(want as u64).read_to_end(&mut buf).is_err() {
        return (Some(start), Vec::new());
    }
    let cut = match buf.iter().rposition(|b| *b == b'\n') {
        Some(i) => i + 1,
        None => return (Some(start), Vec::new()),
    };
    let lines: Vec<Vec<u8>> = buf[..cut].split(|b| *b == b'\n')
        .filter(|l| !l.is_empty())
        .map(|l| l.to_vec()).collect();
    (Some(start + cut as u64), lines)
}

fn classify(obj: &JVal) -> &'static str {
    let typ = obj.get("type").and_then(|v| v.as_str()).unwrap_or("");
    if typ == "assistant" {
        if obj.get("isApiErrorMessage").and_then(|v| v.as_bool()).unwrap_or(false) {
            return "error";
        }
        let stop = obj.get("message").and_then(|m| m.get("stop_reason"))
            .and_then(|v| v.as_str()).unwrap_or("");
        return if stop == "end_turn" { "done" } else { "" };
    }
    if typ == "system" {
        let sub = obj.get("subtype").and_then(|v| v.as_str()).unwrap_or("").to_ascii_lowercase();
        let level = obj.get("level").and_then(|v| v.as_str()).unwrap_or("").to_ascii_lowercase();
        if matches!(sub.as_str(), "error" | "api_error") || level == "error" {
            return "error";
        }
    }
    ""
}

fn base_name(path: &Path) -> String {
    path.file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default()
}

fn project_of(path: &Path, obj: Option<&JVal>) -> String {
    if let Some(cwd) = obj.and_then(|o| o.get("cwd")).and_then(|v| v.as_str()) {
        let trimmed = cwd.trim_end_matches(['\\', '/']).replace('\\', "/");
        if let Some(name) = trimmed.rsplit('/').next() {
            if !name.is_empty() {
                return name.to_string();
            }
        }
    }
    let slug = path.parent().map(base_name).unwrap_or_default();
    let parts: Vec<&str> = slug.split('-').filter(|s| !s.is_empty()).collect();
    if let Some(last) = parts.last() {
        return last.to_string();
    }
    if slug.is_empty() { "CLAUDE".into() } else { slug }
}

fn poll_once() {
    let files = files_now();
    {
        let mut g = state().lock().unwrap();
        g.files = files.len();
        if files.is_empty() {
            g.error = format!("no session files under {}", root().display());
            g.last_poll = now_text();
            return;
        }
        g.error.clear();
    }
    for path in &files {
        let key = path.to_string_lossy().to_string();
        let (newpos, lines) = read_new(path);
        if let Some(pos) = newpos {
            state().lock().unwrap().offsets.insert(key.clone(), pos);
        }
        for raw in lines {
            if raw.len() > MAX_LINE {
                continue;
            }
            let text = String::from_utf8_lossy(&raw);
            let obj = match json::parse(&text) {
                Some(v) => v,
                None => continue,
            };
            let kind = classify(&obj);
            if kind.is_empty() {
                continue;
            }
            let sess = obj.get("sessionId").and_then(|v| v.as_str()).unwrap_or("");
            let ts = obj.get("timestamp").and_then(|v| v.as_str()).unwrap_or("");
            let dedup = format!("{}|{}|{}", sess, ts, kind);
            let project = project_of(path, Some(&obj));
            let mut g = state().lock().unwrap();
            if g.seen.contains(&dedup) {
                continue;
            }
            g.seen.insert(dedup);
            if g.seen.len() > 2000 {
                g.seen.clear();
            }
            let ev = JVal::Obj(vec![
                ("source".into(), JVal::Str("CLAUDE".into())),
                ("kind".into(), JVal::Str(kind.into())),
                ("text".into(), JVal::Str(project.clone())),
            ]);
            let _ = crate::events::append_val(&crate::config::events_path(), &ev);
            g.events += 1;
            g.last_event = format!("{} {} {}", now_text(), kind, project);
        }
    }
    state().lock().unwrap().last_poll = now_text();
    save_state();
}

fn loop_forever() {
    loop {
        let sec = poll_sec();
        poll_once();
        std::thread::sleep(Duration::from_secs(sec));
    }
}

pub fn start() {
    {
        let mut g = state().lock().unwrap();
        if g.started {
            return;
        }
        g.started = true;
    }
    load_state();
    let _ = std::thread::Builder::new().name("claude-l0".into()).spawn(loop_forever);
}

pub fn status_json() -> String {
    let g = state().lock().unwrap();
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(g.started)),
        ("root".into(), JVal::Str(root().to_string_lossy().to_string())),
        ("files".into(), JVal::Num(g.files as f64)),
        ("events".into(), JVal::Num(g.events as f64)),
        ("last_poll".into(), JVal::Str(g.last_poll.clone())),
        ("last_event".into(), JVal::Str(g.last_event.clone())),
        ("error".into(), JVal::Str(g.error.clone())),
        ("poll_sec".into(), JVal::Num(poll_sec() as f64)),
    ]).to_compact()
}

/// POST /api/claude/selftest：从最新会话文件派生一条可播报事件（只取项目名）。
pub fn selftest_event() -> Option<String> {
    let files = files_now();
    let path = files.last()?.clone();
    let size = fs::metadata(&path).ok()?.len() as usize;
    let start = size.saturating_sub(256 * 1024);
    let mut f = File::open(&path).ok()?;
    f.seek(SeekFrom::Start(start as u64)).ok()?;
    let mut buf = Vec::new();
    f.read_to_end(&mut buf).ok()?;
    let text = String::from_utf8_lossy(&buf);
    let mut kind = String::new();
    let mut project = String::new();
    for line in text.lines().rev().filter(|l| !l.trim().is_empty()) {
        let obj = match json::parse(line) {
            Some(v) => v,
            None => continue,
        };
        let k = classify(&obj);
        if !k.is_empty() {
            kind = k.to_string();
            project = project_of(&path, Some(&obj));
            break;
        }
    }
    if kind.is_empty() {
        kind = "done".into();
        project = project_of(&path, None);
    }
    Some(JVal::Obj(vec![
        ("source".into(), JVal::Str("CLAUDE".into())),
        ("kind".into(), JVal::Str(kind)),
        ("text".into(), JVal::Str(format!("{} · 自检重播", project))),
    ]).to_compact())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn classify_only_done_and_error() {
        let e = json::parse(r#"{"type":"assistant","message":{"stop_reason":"end_turn"}}"#).unwrap();
        assert_eq!(classify(&e), "done");
        let e = json::parse(r#"{"type":"assistant","isApiErrorMessage":true}"#).unwrap();
        assert_eq!(classify(&e), "error");
        let e = json::parse(r#"{"type":"assistant","message":{"stop_reason":"tool_use"}}"#).unwrap();
        assert_eq!(classify(&e), "");
    }

    #[test]
    fn project_name_never_leaks_path_or_prompt() {
        let p = Path::new("C:/tmp/projects/my-repo/abc.jsonl");
        let obj = json::parse(r#"{"cwd":"/home/me/secret-project"}"#).unwrap();
        assert_eq!(project_of(p, Some(&obj)), "secret-project");
        // Python _project_of 取 slug 最后一段，my-repo → repo（只留项目短名，不带路径）。
        assert_eq!(project_of(p, None), "repo");
    }
}
