//! HERMES L0 只读适配器（r0.17，对齐 Python dashboard/hermes_l0.py）。
//!
//! 只读 %LOCALAPPDATA%/hermes/state.db（用系统自带 winsqlite3.dll，零新增 crate），
//! 绝不写 HERMES 的库，绝不读取 / 存储 API KEY。
//! 一次轮询同时产出两样东西：
//!   1) 会话结束 / 异常 → 统一事件流（复用 events::append，进 TTS 播报）
//!   2) session_model_usage 累计值增量 → logs/usage.jsonl（独立账本）
//! 精度口径：只用 estimated_cost_usd（actual 全 0 不采信）；cost_status != estimated 单列未计价；
//! 首次基线按每行 last_seen 归属日期，之后的增量按采集时间归属。
use std::collections::{BTreeMap, HashMap};
use std::ffi::c_void;
use std::fs;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use windows_sys::Win32::Foundation::{FILETIME, SYSTEMTIME};
use windows_sys::Win32::Storage::FileSystem::FileTimeToLocalFileTime;
use windows_sys::Win32::System::Time::FileTimeToSystemTime;
use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};
use windows_sys::Win32::System::SystemInformation::GetLocalTime;

use crate::json::{self, JVal};

const LEDGER_MAX_BYTES: u64 = 1024 * 1024;
const LEDGER_KEEP_LINES: usize = 20000;
const NOTE: &str = "HERMES 本机库只读；estimated_cost_usd 为估算值、非账单；\
actual_cost_usd 全为 0 未采信；基线按 last_seen 归属日期，增量按采集时间归属。";

const SESSION_SQL: &str = "SELECT id, title, display_name, session_key, ended_at, end_reason, \
handoff_error, compression_failure_error FROM sessions";
const USAGE_SQL: &str = "SELECT model, billing_provider, cost_status, api_call_count, input_tokens, \
output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_cost_usd, last_seen \
FROM session_model_usage";

// ---------------------------------------------------------------- winsqlite3 动态加载

type Sqlite3OpenV2 = unsafe extern "system" fn(*const i8, *mut *mut c_void, i32, *const i8) -> i32;
type Sqlite3BusyTimeout = unsafe extern "system" fn(*mut c_void, i32) -> i32;
type Sqlite3PrepareV2 = unsafe extern "system" fn(*mut c_void, *const i8, i32, *mut *mut c_void, *mut *const i8) -> i32;
type Sqlite3Step = unsafe extern "system" fn(*mut c_void) -> i32;
type Sqlite3Finalize = unsafe extern "system" fn(*mut c_void) -> i32;
type Sqlite3Close = unsafe extern "system" fn(*mut c_void) -> i32;
type Sqlite3ColumnCount = unsafe extern "system" fn(*mut c_void) -> i32;
type Sqlite3ColumnName = unsafe extern "system" fn(*mut c_void, i32) -> *const i8;
type Sqlite3ColumnType = unsafe extern "system" fn(*mut c_void, i32) -> i32;
type Sqlite3ColumnText = unsafe extern "system" fn(*mut c_void, i32) -> *const u8;
type Sqlite3ColumnBytes = unsafe extern "system" fn(*mut c_void, i32) -> i32;
type Sqlite3ColumnDouble = unsafe extern "system" fn(*mut c_void, i32) -> f64;
type Sqlite3ColumnInt64 = unsafe extern "system" fn(*mut c_void, i32) -> i64;
type Sqlite3Errmsg = unsafe extern "system" fn(*mut c_void) -> *const i8;

struct SqliteApi {
    open_v2: Sqlite3OpenV2,
    busy_timeout: Sqlite3BusyTimeout,
    prepare_v2: Sqlite3PrepareV2,
    step: Sqlite3Step,
    finalize: Sqlite3Finalize,
    close: Sqlite3Close,
    column_count: Sqlite3ColumnCount,
    column_name: Sqlite3ColumnName,
    column_type: Sqlite3ColumnType,
    column_text: Sqlite3ColumnText,
    column_bytes: Sqlite3ColumnBytes,
    column_double: Sqlite3ColumnDouble,
    column_int64: Sqlite3ColumnInt64,
    errmsg: Sqlite3Errmsg,
}

unsafe impl Send for SqliteApi {}
unsafe impl Sync for SqliteApi {}

static API: OnceLock<Option<SqliteApi>> = OnceLock::new();

unsafe fn sym<T>(module: isize, name: &str) -> Option<T> {
    let mut c = name.as_bytes().to_vec();
    c.push(0);
    let p = GetProcAddress(module, c.as_ptr());
    p.map(|f| std::mem::transmute_copy::<unsafe extern "system" fn() -> isize, T>(&f))
}

fn api() -> Option<&'static SqliteApi> {
    API.get_or_init(|| unsafe {
        let wide: Vec<u16> = "winsqlite3.dll".encode_utf16().chain(std::iter::once(0)).collect();
        let m = LoadLibraryW(wide.as_ptr());
        if m == 0 {
            return None;
        }
        Some(SqliteApi {
            open_v2: sym(m, "sqlite3_open_v2")?,
            busy_timeout: sym(m, "sqlite3_busy_timeout")?,
            prepare_v2: sym(m, "sqlite3_prepare_v2")?,
            step: sym(m, "sqlite3_step")?,
            finalize: sym(m, "sqlite3_finalize")?,
            close: sym(m, "sqlite3_close")?,
            column_count: sym(m, "sqlite3_column_count")?,
            column_name: sym(m, "sqlite3_column_name")?,
            column_type: sym(m, "sqlite3_column_type")?,
            column_text: sym(m, "sqlite3_column_text")?,
            column_bytes: sym(m, "sqlite3_column_bytes")?,
            column_double: sym(m, "sqlite3_column_double")?,
            column_int64: sym(m, "sqlite3_column_int64")?,
            errmsg: sym(m, "sqlite3_errmsg")?,
        })
    }).as_ref()
}

/// 一行查询结果（列名 → 值）。
#[derive(Clone, Debug)]
pub enum SqlVal {
    Null,
    Int(i64),
    Float(f64),
    Text(String),
}

impl SqlVal {
    fn as_f64(&self) -> f64 {
        match self {
            SqlVal::Int(i) => *i as f64,
            SqlVal::Float(f) => *f,
            SqlVal::Text(s) => s.trim().parse::<f64>().unwrap_or(0.0),
            SqlVal::Null => 0.0,
        }
    }
    fn as_opt_f64(&self) -> Option<f64> {
        match self {
            SqlVal::Null => None,
            SqlVal::Int(i) => Some(*i as f64),
            SqlVal::Float(f) => Some(*f),
            SqlVal::Text(s) => s.trim().parse::<f64>().ok(),
        }
    }
    fn as_str(&self) -> String {
        match self {
            SqlVal::Text(s) => s.clone(),
            SqlVal::Int(i) => i.to_string(),
            SqlVal::Float(f) => f.to_string(),
            SqlVal::Null => String::new(),
        }
    }
}

type Row = BTreeMap<String, SqlVal>;

/// 只读查询（SQLITE_OPEN_READONLY = 1），返回全部行。
fn query(path: &PathBuf, sql: &str) -> Result<Vec<Row>, String> {
    let api = api().ok_or_else(|| "winsqlite3.dll 不可用".to_string())?;
    let path_s = path.to_string_lossy().replace('/', "\\");
    let mut cpath = path_s.as_bytes().to_vec();
    cpath.push(0);
    let mut csql = sql.as_bytes().to_vec();
    csql.push(0);
    let mut db: *mut c_void = std::ptr::null_mut();
    let rc = unsafe { (api.open_v2)(cpath.as_ptr() as *const i8, &mut db, 1, std::ptr::null()) };
    if rc != 0 || db.is_null() {
        let msg = if db.is_null() {
            format!("sqlite open rc={}", rc)
        } else {
            let e = unsafe { cstr((api.errmsg)(db)) };
            unsafe { (api.close)(db) };
            e
        };
        return Err(msg);
    }
    unsafe { (api.busy_timeout)(db, 1500) };
    let mut stmt: *mut c_void = std::ptr::null_mut();
    let rc = unsafe {
        (api.prepare_v2)(db, csql.as_ptr() as *const i8, -1, &mut stmt, std::ptr::null_mut())
    };
    if rc != 0 || stmt.is_null() {
        let e = unsafe { cstr((api.errmsg)(db)) };
        unsafe { (api.close)(db) };
        return Err(e);
    }
    let mut out = Vec::new();
    loop {
        let step = unsafe { (api.step)(stmt) };
        if step == 100 {
            // SQLITE_ROW
            let cols = unsafe { (api.column_count)(stmt) };
            let mut row = Row::new();
            for i in 0..cols {
                let name = unsafe { cstr((api.column_name)(stmt, i)) };
                let typ = unsafe { (api.column_type)(stmt, i) };
                let val = match typ {
                    1 => SqlVal::Int(unsafe { (api.column_int64)(stmt, i) }),
                    2 => SqlVal::Float(unsafe { (api.column_double)(stmt, i) }),
                    3 => {
                        let p = unsafe { (api.column_text)(stmt, i) };
                        let n = unsafe { (api.column_bytes)(stmt, i) } as usize;
                        if p.is_null() {
                            SqlVal::Text(String::new())
                        } else {
                            let bytes = unsafe { std::slice::from_raw_parts(p, n) };
                            SqlVal::Text(String::from_utf8_lossy(bytes).to_string())
                        }
                    }
                    _ => SqlVal::Null,
                };
                row.insert(name, val);
            }
            out.push(row);
        } else if step == 101 {
            // SQLITE_DONE
            break;
        } else {
            let e = unsafe { cstr((api.errmsg)(db)) };
            unsafe { (api.finalize)(stmt) };
            unsafe { (api.close)(db) };
            return Err(e);
        }
    }
    unsafe { (api.finalize)(stmt) };
    unsafe { (api.close)(db) };
    Ok(out)
}

unsafe fn cstr(p: *const i8) -> String {
    if p.is_null() {
        return String::new();
    }
    let mut len = 0usize;
    while *p.add(len) != 0 {
        len += 1;
    }
    String::from_utf8_lossy(std::slice::from_raw_parts(p as *const u8, len)).to_string()
}

// ---------------------------------------------------------------- 时间工具

fn local_now() -> SYSTEMTIME {
    let mut st: SYSTEMTIME = unsafe { std::mem::zeroed() };
    unsafe { GetLocalTime(&mut st) };
    st
}

fn now_str() -> String {
    let t = local_now();
    format!("{:04}-{:02}-{:02} {:02}:{:02}:{:02}",
        t.wYear, t.wMonth, t.wDay, t.wHour, t.wMinute, t.wSecond)
}

fn today_str() -> String {
    let t = local_now();
    format!("{:04}-{:02}-{:02}", t.wYear, t.wMonth, t.wDay)
}

fn date_from_ts(secs: f64) -> String {
    let fallback = today_str();
    if !secs.is_finite() || secs <= 0.0 {
        return fallback;
    }
    let ticks = ((secs as i64 + 11_644_473_600) as u64).saturating_mul(10_000_000);
    let ft = FILETIME {
        dwLowDateTime: (ticks & 0xFFFF_FFFF) as u32,
        dwHighDateTime: (ticks >> 32) as u32,
    };
    let mut lft = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
    let mut st: SYSTEMTIME = unsafe { std::mem::zeroed() };
    let ok1 = unsafe { FileTimeToLocalFileTime(&ft, &mut lft) };
    let ok2 = if ok1 != 0 { unsafe { FileTimeToSystemTime(&lft, &mut st) } } else { 0 };
    if ok1 == 0 || ok2 == 0 {
        return fallback;
    }
    format!("{:04}-{:02}-{:02}", st.wYear, st.wMonth, st.wDay)
}

// ---------------------------------------------------------------- 聚合

#[derive(Clone, Default, Debug)]
struct Agg {
    calls: f64,
    input_tokens: f64,
    output_tokens: f64,
    cache_read_tokens: f64,
    cache_write_tokens: f64,
    reasoning_tokens: f64,
    estimated_usd: f64,
}

impl Agg {
    fn add(&mut self, o: &Agg) {
        self.calls += o.calls;
        self.input_tokens += o.input_tokens;
        self.output_tokens += o.output_tokens;
        self.cache_read_tokens += o.cache_read_tokens;
        self.cache_write_tokens += o.cache_write_tokens;
        self.reasoning_tokens += o.reasoning_tokens;
        self.estimated_usd += o.estimated_usd;
    }
    fn from_row(r: &Row) -> Agg {
        let n = |k: &str| r.get(k).map(|v| v.as_f64()).unwrap_or(0.0);
        Agg {
            calls: n("api_call_count"),
            input_tokens: n("input_tokens"),
            output_tokens: n("output_tokens"),
            cache_read_tokens: n("cache_read_tokens"),
            cache_write_tokens: n("cache_write_tokens"),
            reasoning_tokens: n("reasoning_tokens"),
            estimated_usd: n("estimated_cost_usd"),
        }
    }
    fn from_entry(e: &JVal) -> Agg {
        let n = |k: &str| e.get(k).and_then(|v| v.as_f64()).unwrap_or(0.0);
        Agg {
            calls: n("calls"),
            input_tokens: n("input_tokens"),
            output_tokens: n("output_tokens"),
            cache_read_tokens: n("cache_read_tokens"),
            cache_write_tokens: n("cache_write_tokens"),
            reasoning_tokens: n("reasoning_tokens"),
            estimated_usd: n("estimated_usd"),
        }
    }
    fn to_fields_json(&self, ints: bool) -> String {
        if ints {
            format!(
                "\"calls\":{},\"input_tokens\":{},\"output_tokens\":{},\"cache_read_tokens\":{},\"cache_write_tokens\":{},\"reasoning_tokens\":{},\"estimated_usd\":{}",
                self.calls as i64, self.input_tokens as i64, self.output_tokens as i64,
                self.cache_read_tokens as i64, self.cache_write_tokens as i64,
                self.reasoning_tokens as i64,
                ((self.estimated_usd * 1_000_000.0).round() / 1_000_000.0)
            )
        } else {
            format!(
                "\"calls\":{},\"input_tokens\":{},\"output_tokens\":{},\"cache_read_tokens\":{},\"cache_write_tokens\":{},\"reasoning_tokens\":{},\"estimated_usd\":{}",
                fmt_num(self.calls), fmt_num(self.input_tokens), fmt_num(self.output_tokens),
                fmt_num(self.cache_read_tokens), fmt_num(self.cache_write_tokens),
                fmt_num(self.reasoning_tokens), fmt_num(self.estimated_usd)
            )
        }
    }
}

fn fmt_num(v: f64) -> String {
    if v == v.trunc() && v.abs() < 9e15 {
        format!("{}", v as i64)
    } else {
        format!("{}", v)
    }
}

fn group_key(r: &Row) -> String {
    let g = |k: &str, d: &str| {
        let s = r.get(k).map(|v| v.as_str()).unwrap_or_default();
        if s.is_empty() { d.to_string() } else { s }
    };
    format!("{}|{}|{}", g("billing_provider", "unknown"), g("model", "unknown"),
            g("cost_status", "unknown"))
}

fn usage_groups(usage: &[Row]) -> BTreeMap<String, Agg> {
    let mut out: BTreeMap<String, Agg> = BTreeMap::new();
    for r in usage {
        let g = out.entry(group_key(r)).or_default();
        g.add(&Agg::from_row(r));
    }
    out
}

fn baseline_entries(usage: &[Row]) -> Vec<String> {
    let mut groups: BTreeMap<(String, String, String, String), Agg> = BTreeMap::new();
    for r in usage {
        let last_seen = r.get("last_seen").and_then(|v| v.as_opt_f64()).unwrap_or(0.0);
        let d = date_from_ts(last_seen);
        let gs = |k: &str, dflt: &str| {
            let s = r.get(k).map(|v| v.as_str()).unwrap_or_default();
            if s.is_empty() { dflt.to_string() } else { s }
        };
        let key = (gs("billing_provider", "unknown"), gs("model", "unknown"),
                   gs("cost_status", "unknown"), d);
        groups.entry(key).or_default().add(&Agg::from_row(r));
    }
    let ts = now_str();
    let esc = json::escape;
    groups.into_iter().map(|((provider, model, status, date), g)| {
        format!(
            "{{\"ts\":{},\"date\":{},\"source\":\"HERMES\",\"key_label\":{},\"provider\":{},\"model\":{},\"cost_status\":{},\"baseline\":true,{}}}",
            esc(&ts), esc(&date), esc("HERMES 本机"), esc(&provider), esc(&model),
            esc(&status), g.to_fields_json(false)
        )
    }).collect()
}

fn entry_json(key: &str, date: &str, g: &Agg) -> String {
    let parts: Vec<&str> = key.splitn(3, '|').collect();
    let provider = parts.first().copied().unwrap_or("unknown");
    let model = parts.get(1).copied().unwrap_or("unknown");
    let status = parts.get(2).copied().unwrap_or("unknown");
    let esc = json::escape;
    format!(
        "{{\"ts\":{},\"date\":{},\"source\":\"HERMES\",\"key_label\":{},\"provider\":{},\"model\":{},\"cost_status\":{},\"baseline\":false,{}}}",
        esc(&now_str()), esc(date), esc("HERMES 本机"), esc(provider), esc(model),
        esc(status), g.to_fields_json(false)
    )
}

// ---------------------------------------------------------------- 状态 / 文件

#[derive(Clone)]
struct Sig {
    ended_at: Option<f64>,
    end_reason: String,
    handoff_error: String,
    compression_error: String,
}

impl Sig {
    fn signature(&self) -> String {
        match self.ended_at {
            None => "active".into(),
            Some(v) => format!(
                "{}|{}|{}|{}",
                (v * 1000.0).round() / 1000.0,
                self.end_reason,
                trunc_chars(&self.handoff_error, 80),
                trunc_chars(&self.compression_error, 80)
            ),
        }
    }
}

fn trunc_chars(s: &str, n: usize) -> String {
    s.chars().take(n).collect()
}

fn sig_from_row(r: &Row) -> Sig {
    Sig {
        ended_at: r.get("ended_at").and_then(|v| v.as_opt_f64()),
        end_reason: r.get("end_reason").map(|v| v.as_str()).unwrap_or_default(),
        handoff_error: r.get("handoff_error").map(|v| v.as_str()).unwrap_or_default(),
        compression_error: r.get("compression_failure_error").map(|v| v.as_str()).unwrap_or_default(),
    }
}

fn session_title(r: &Row) -> String {
    let pick = |k: &str| r.get(k).map(|v| v.as_str()).unwrap_or_default();
    let mut t = pick("title");
    if t.is_empty() { t = pick("display_name"); }
    if t.is_empty() { t = pick("session_key"); }
    if t.is_empty() { t = "会话".into(); }
    // 空白折叠
    let collapsed: Vec<&str> = t.split_whitespace().collect();
    let joined = collapsed.join(" ");
    let cut: String = joined.chars().take(48).collect();
    if cut.is_empty() { "会话".into() } else { cut }
}

/// 会话事件（只取标题做一句话摘要，不取正文、不念报错原文）。
fn event_for(r: &Row) -> String {
    let t = session_title(r);
    let err = format!(
        "{}{}",
        r.get("handoff_error").map(|v| v.as_str()).unwrap_or_default(),
        r.get("compression_failure_error").map(|v| v.as_str()).unwrap_or_default()
    ).trim().to_string();
    let reason = r.get("end_reason").map(|v| v.as_str()).unwrap_or_default().to_ascii_lowercase();
    let (kind, text) = if !err.is_empty() {
        ("error", format!("{} 执行出错，请查看 HERMES", t))
    } else if reason.contains("orphan_reap") {
        ("fallback", format!("{} 会话被回收", t))
    } else if reason == "session_reset" {
        ("fallback", format!("{} 会话被重置", t))
    } else if reason == "cli_close" || reason == "agent_close" {
        ("done", format!("{} 会话结束", t))
    } else {
        ("done", format!("{} 已完成", t))
    };
    format!("{{\"source\":\"HERMES\",\"kind\":{},\"text\":{}}}", json::escape(kind), json::escape(&text))
}

struct State {
    started: bool,
    db_ok: bool,
    db_error: String,
    last_poll: String,
    rows: usize,
    trimmed: bool,
    session_sig: HashMap<String, String>,
    usage_snapshot: BTreeMap<String, Agg>,
}

static STATE: Mutex<Option<State>> = Mutex::new(None);

fn with_state<T>(f: impl FnOnce(&mut State) -> T) -> T {
    let mut g = STATE.lock().unwrap();
    if g.is_none() {
        *g = Some(State {
            started: false, db_ok: false, db_error: String::new(), last_poll: String::new(),
            rows: 0, trimmed: false, session_sig: HashMap::new(), usage_snapshot: BTreeMap::new(),
        });
    }
    f(g.as_mut().unwrap())
}

fn db_path() -> PathBuf {
    if let Ok(p) = std::env::var("AGENTDASH_HERMES_DB") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    let base = std::env::var("LOCALAPPDATA").unwrap_or_else(|_| ".".into());
    PathBuf::from(base).join("hermes").join("state.db")
}

fn ledger_path() -> PathBuf {
    crate::config::logs_dir().join("usage.jsonl")
}

fn state_path() -> PathBuf {
    crate::config::logs_dir().join("usage.state.json")
}

fn append_ledger(entries: &[String]) {
    if entries.is_empty() {
        return;
    }
    let path = ledger_path();
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let mut text = String::new();
    for e in entries {
        text.push_str(e);
        text.push('\n');
    }
    use std::io::Write;
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(&path) {
        let _ = f.write_all(text.as_bytes());
    }
    if let Ok(meta) = fs::metadata(&path) {
        if meta.len() > LEDGER_MAX_BYTES {
            if let Ok(raw) = fs::read_to_string(&path) {
                let lines: Vec<&str> = raw.lines().collect();
                let keep = &lines[lines.len().saturating_sub(LEDGER_KEEP_LINES)..];
                let mut out = keep.join("\n");
                out.push('\n');
                let _ = fs::write(&path, out);
                with_state(|s| s.trimmed = true);
            }
        }
    }
}

fn read_ledger() -> Vec<JVal> {
    let raw = match fs::read_to_string(ledger_path()) {
        Ok(s) => s,
        Err(_) => return Vec::new(),
    };
    raw.lines().filter_map(|ln| json::parse(ln)).collect()
}

fn load_state_file() -> Option<JVal> {
    let raw = fs::read_to_string(state_path()).ok()?;
    let v = json::parse(&raw)?;
    let db = v.get("db").and_then(|x| x.as_str()).unwrap_or("");
    let seeded = v.get("seeded").and_then(|x| x.as_bool()).unwrap_or(false);
    if db == db_path().to_string_lossy() && seeded {
        Some(v)
    } else {
        None
    }
}

fn save_state_file(v: &JVal) {
    let path = state_path();
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp = path.with_extension("json.tmp");
    if fs::write(&tmp, v.to_compact().as_bytes()).is_ok() {
        let _ = fs::rename(&tmp, &path);
    }
}

fn build_state_json(
    db: &str,
    groups: &BTreeMap<String, Agg>,
    sigs: &HashMap<String, String>,
) -> JVal {
    let usage_items: Vec<(String, JVal)> = groups.iter().map(|(k, g)| {
        let fields = vec![
            ("calls".to_string(), JVal::Num(g.calls)),
            ("input_tokens".to_string(), JVal::Num(g.input_tokens)),
            ("output_tokens".to_string(), JVal::Num(g.output_tokens)),
            ("cache_read_tokens".to_string(), JVal::Num(g.cache_read_tokens)),
            ("cache_write_tokens".to_string(), JVal::Num(g.cache_write_tokens)),
            ("reasoning_tokens".to_string(), JVal::Num(g.reasoning_tokens)),
            ("estimated_usd".to_string(), JVal::Num(g.estimated_usd)),
        ];
        (k.clone(), JVal::Obj(fields))
    }).collect();
    let sig_items: Vec<(String, JVal)> = sigs.iter()
        .map(|(k, v)| (k.clone(), JVal::Str(v.clone()))).collect();
    JVal::Obj(vec![
        ("db".into(), JVal::Str(db.to_string())),
        ("seeded".into(), JVal::Bool(true)),
        ("usage_snapshot".into(), JVal::Obj(usage_items)),
        ("session_sig".into(), JVal::Obj(sig_items)),
        ("updated".into(), JVal::Str(now_str())),
    ])
}

fn parse_groups(v: &JVal) -> BTreeMap<String, Agg> {
    let mut out = BTreeMap::new();
    if let JVal::Obj(items) = v {
        for (k, val) in items {
            out.insert(k.clone(), Agg::from_entry(val));
        }
    }
    out
}

fn parse_sigs(v: &JVal) -> HashMap<String, String> {
    let mut out = HashMap::new();
    if let JVal::Obj(items) = v {
        for (k, val) in items {
            out.insert(k.clone(), val.as_str().unwrap_or("").to_string());
        }
    }
    out
}

/// 一次只读轮询。异常全部吞掉并记到 /api/usage，不能拖垮看板进程。
pub fn poll_once() {
    let started = with_state(|s| s.started);
    if !started {
        return;
    }
    let dbp = db_path();
    let sessions = match query(&dbp, SESSION_SQL) {
        Ok(v) => v,
        Err(e) => {
            with_state(|s| {
                s.db_ok = false;
                s.db_error = trunc_chars(&e, 160);
                s.last_poll = now_str();
            });
            return;
        }
    };
    let usage = match query(&dbp, USAGE_SQL) {
        Ok(v) => v,
        Err(e) => {
            with_state(|s| {
                s.db_ok = false;
                s.db_error = trunc_chars(&e, 160);
                s.last_poll = now_str();
            });
            return;
        }
    };

    let mut pending: Vec<String> = Vec::new();
    {
        let mut g = STATE.lock().unwrap();
        if g.is_none() {
            *g = Some(State {
                started: true, db_ok: false, db_error: String::new(), last_poll: String::new(),
                rows: 0, trimmed: false, session_sig: HashMap::new(), usage_snapshot: BTreeMap::new(),
            });
        }
        let st = g.as_mut().unwrap();
        let saved = load_state_file();
        match saved {
            None => {
                // 首次启动：铺基线 + 记下当前所有会话签名，绝不回放历史、绝不补播
                append_ledger(&baseline_entries(&usage));
                let groups = usage_groups(&usage);
                let mut sigs = HashMap::new();
                for s in &sessions {
                    let id = s.get("id").map(|v| v.as_str()).unwrap_or_default();
                    if !id.is_empty() {
                        sigs.insert(id, sig_from_row(s).signature());
                    }
                }
                let db_s = dbp.to_string_lossy().to_string();
                save_state_file(&build_state_json(&db_s, &groups, &sigs));
                st.usage_snapshot = groups;
                st.session_sig = sigs;
            }
            Some(prev) => {
                let prev_sig = prev.get("session_sig").map(parse_sigs).unwrap_or_default();
                let prev_usage = prev.get("usage_snapshot").map(parse_groups).unwrap_or_default();
                let mut new_sigs = HashMap::new();
                for s in &sessions {
                    let id = s.get("id").map(|v| v.as_str()).unwrap_or_default();
                    if id.is_empty() {
                        continue;
                    }
                    let sig = sig_from_row(s);
                    let sig_s = sig.signature();
                    new_sigs.insert(id.to_string(), sig_s.clone());
                    if sig.ended_at.is_none() || prev_sig.get(&id).map(|x| x.as_str()) == Some(sig_s.as_str()) {
                        continue;
                    }
                    pending.push(event_for(s));
                }
                let groups = usage_groups(&usage);
                let today = today_str();
                let mut deltas = Vec::new();
                for (key, grp) in &groups {
                    let prev_agg = prev_usage.get(key).cloned().unwrap_or_default();
                    let d = Agg {
                        calls: (grp.calls - prev_agg.calls).max(0.0),
                        input_tokens: (grp.input_tokens - prev_agg.input_tokens).max(0.0),
                        output_tokens: (grp.output_tokens - prev_agg.output_tokens).max(0.0),
                        cache_read_tokens: (grp.cache_read_tokens - prev_agg.cache_read_tokens).max(0.0),
                        cache_write_tokens: (grp.cache_write_tokens - prev_agg.cache_write_tokens).max(0.0),
                        reasoning_tokens: (grp.reasoning_tokens - prev_agg.reasoning_tokens).max(0.0),
                        estimated_usd: (grp.estimated_usd - prev_agg.estimated_usd).max(0.0),
                    };
                    let sum = d.calls + d.input_tokens + d.output_tokens + d.cache_read_tokens
                        + d.cache_write_tokens + d.reasoning_tokens + d.estimated_usd;
                    if sum <= 0.0 {
                        continue;
                    }
                    deltas.push(entry_json(key, &today, &d));
                }
                append_ledger(&deltas);
                let db_s = dbp.to_string_lossy().to_string();
                save_state_file(&build_state_json(&db_s, &groups, &new_sigs));
                st.usage_snapshot = groups;
                st.session_sig = new_sigs;
            }
        }
        st.db_ok = true;
        st.db_error.clear();
        st.last_poll = now_str();
        st.rows = usage.len();
    }

    for ev in pending {
        let _ = crate::events::append(&ev);
    }
}

fn poll_sec() -> f64 {
    std::env::var("AGENTDASH_HERMES_POLL")
        .ok()
        .and_then(|s| s.trim().parse::<f64>().ok())
        .map(|v| v.max(1.0))
        .unwrap_or(5.0)
}

fn poll_loop() {
    loop {
        poll_once();
        std::thread::sleep(Duration::from_secs_f64(poll_sec()));
    }
}

/// 启动适配器（由 main 调用）。先同步轮询一次，避免首屏 /api/usage 空。
pub fn start() {
    with_state(|s| s.started = true);
    poll_once();
    let _ = std::thread::Builder::new().name("hermes-l0".into()).spawn(poll_loop);
}

// ---------------------------------------------------------------- 快照

fn agg_json(items: &[&JVal]) -> String {
    let mut total = Agg::default();
    let mut by_provider: BTreeMap<String, Agg> = BTreeMap::new();
    let mut unpriced = 0usize;
    for e in items {
        let a = Agg::from_entry(e);
        total.add(&a);
        let p = e.get("provider").and_then(|v| v.as_str()).filter(|s| !s.is_empty())
            .unwrap_or("unknown").to_string();
        by_provider.entry(p).or_default().add(&a);
        let status = e.get("cost_status").and_then(|v| v.as_str()).unwrap_or("unknown");
        if status != "estimated" {
            unpriced += 1;
        }
    }
    let prov_items: Vec<String> = by_provider.iter().map(|(p, a)| {
        format!("{}:{{{}}}", json::escape(p), a.to_fields_json(true))
    }).collect();
    format!(
        "{{{},\"by_provider\":{{{}}},\"unpriced_groups\":{}}}",
        total.to_fields_json(true), prov_items.join(","), unpriced
    )
}

/// 给 /api/usage 用：今日 / 本月 / 全量，含按 provider 的分项。
pub fn usage_snapshot() -> String {
    let (started, db_ok, db_error, last_poll, rows, trimmed) = with_state(|s| {
        (s.started, s.db_ok, s.db_error.clone(), s.last_poll.clone(), s.rows, s.trimmed)
    });
    if !started {
        return "{\"ok\":false,\"db_ok\":false,\"error\":\"adapter not started\"}".into();
    }
    let entries = read_ledger();
    let today = today_str();
    let month: String = today.chars().take(7).collect();
    let today_items: Vec<&JVal> = entries.iter()
        .filter(|e| e.get("date").and_then(|v| v.as_str()) == Some(today.as_str())).collect();
    let month_items: Vec<&JVal> = entries.iter()
        .filter(|e| e.get("date").and_then(|v| v.as_str()).map(|d| d.starts_with(&month)).unwrap_or(false))
        .collect();
    let all_items: Vec<&JVal> = entries.iter().collect();
    let esc = json::escape;
    let db_name = db_path().file_name().map(|s| s.to_string_lossy().to_string()).unwrap_or_default();
    format!(
        concat!(
            "{{\"ok\":true,\"db_ok\":{},\"error\":{},\"source\":\"HERMES\",\"key_label\":{},",
            "\"keys_touched\":false,\"db\":{},\"rows\":{},\"last_poll\":{},\"poll_sec\":{},",
            "\"note\":{},\"today\":{},\"month\":{},\"all\":{},",
            "\"ledger_lines\":{},\"ledger_trimmed\":{}}}"
        ),
        db_ok, esc(&db_error), esc("HERMES 本机"), esc(&db_name),
        rows, esc(&last_poll), fmt_num(poll_sec()), esc(NOTE),
        agg_json(&today_items), agg_json(&month_items), agg_json(&all_items),
        entries.len(), trimmed
    )
}

/// POST /api/hermes/selftest：从真实 state.db 取最近一条已结束会话，
/// 走同一套 event_for 适配器派生；只读，不碰 key，不重放历史正文。
pub fn selftest_event() -> Option<String> {
    let rows = query(&db_path(), SESSION_SQL).ok()?;
    let row = rows.iter().rev().find(|r| match r.get("ended_at") {
        Some(SqlVal::Text(s)) => !s.trim().is_empty(),
        Some(SqlVal::Int(n)) => *n > 0,
        Some(SqlVal::Float(n)) => *n > 0.0,
        _ => false,
    })?;
    Some(event_for(row))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn title_collapses_and_truncates() {
        let mut r = Row::new();
        r.insert("title".into(), SqlVal::Text("  hello   world  ".into()));
        assert_eq!(session_title(&r), "hello world");
        let long = "x".repeat(80);
        r.insert("title".into(), SqlVal::Text(long));
        assert_eq!(session_title(&r).chars().count(), 48);
    }

    #[test]
    fn event_for_variants() {
        let mut r = Row::new();
        r.insert("title".into(), SqlVal::Text("T".into()));
        r.insert("end_reason".into(), SqlVal::Text("cli_close".into()));
        let ev = event_for(&r);
        assert!(ev.contains("\"kind\":\"done\"") && ev.contains("会话结束"));
        r.insert("handoff_error".into(), SqlVal::Text("boom".into()));
        let ev = event_for(&r);
        assert!(ev.contains("\"kind\":\"error\""));
    }

    #[test]
    fn agg_rounds_estimated_and_ints() {
        let mut e = JVal::Obj(Vec::new());
        e.set("provider", JVal::Str("deepseek".into()));
        e.set("cost_status", JVal::Str("estimated".into()));
        e.set("calls", JVal::Num(2.0));
        e.set("estimated_usd", JVal::Num(0.1234567));
        let s = agg_json(&[&e]);
        assert!(s.contains("\"calls\":2"));
        assert!(s.contains("\"estimated_usd\":0.123457"));
        assert!(s.contains("\"unpriced_groups\":0"));
    }
}
