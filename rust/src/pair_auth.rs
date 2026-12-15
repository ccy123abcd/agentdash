//! r0.04：配对窗口 + PC 确认 + 失败限速（对齐 dashboard/pair_auth.py）。
//!
//! 不写磁盘、不进分发包：窗口/待确认/批准/失败计数都在进程内，重启即清。
//! 关键坑（v1.61/v1.63/v1.67）全部照搬：
//!   - 批准一次性消费，来源 IP 必须一致；
//!   - 窗口开着 ≠ 可信，新设备必须 PC 确认；
//!   - rec.lock_until==0 是「累计中」，不能当过期清掉，否则永远到不了阈值。
use std::collections::HashMap;
use std::hash::{BuildHasher, Hash, Hasher};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const WINDOW_SECONDS: u64 = 120;
pub const CONFIRM_TTL: u64 = 120;
pub const FAIL_LIMIT: u32 = 10;
pub const LOCK_SECONDS: u64 = 300;

struct Entry {
    ip: String,
    at: Instant,
}

struct Fail {
    count: u32,
    lock_until: Option<Instant>,
}

struct Inner {
    window_until: Option<Instant>,
    pending: HashMap<String, Entry>,
    approved: HashMap<String, Entry>,
    fails: HashMap<String, Fail>,
    events: Vec<String>,
}

impl Default for Inner {
    fn default() -> Self {
        Self {
            window_until: None,
            pending: HashMap::new(),
            approved: HashMap::new(),
            fails: HashMap::new(),
            events: Vec::new(),
        }
    }
}

static STATE: OnceLock<Mutex<Inner>> = OnceLock::new();
static NONCE_SEQ: AtomicU64 = AtomicU64::new(0);

fn state() -> &'static Mutex<Inner> {
    STATE.get_or_init(|| Mutex::new(Inner::default()))
}

fn note(g: &mut Inner, kind: &str, ip: &str, detail: &str) {
    g.events.push(format!("{}|{}|{}|{}", now_secs(), kind, ip, detail));
    if g.events.len() > 30 {
        let n = g.events.len() - 30;
        g.events.drain(..n);
    }
}

fn now_secs() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

pub fn open_window(seconds: u64) -> u64 {
    let mut g = state().lock().unwrap();
    let until = Instant::now() + Duration::from_secs(seconds.max(1));
    g.window_until = Some(until);
    g.pending.clear();
    g.approved.clear();
    note(&mut g, "window_open", "", &until.duration_since(Instant::now()).as_secs().to_string());
    now_secs() + seconds.max(1)
}

pub fn open_window_default() -> u64 { open_window(WINDOW_SECONDS) }

pub fn close_window() {
    let mut g = state().lock().unwrap();
    g.window_until = None;
    g.pending.clear();
    g.approved.clear();
    note(&mut g, "window_close", "", "");
}

pub fn window_remaining() -> u64 {
    let g = state().lock().unwrap();
    match g.window_until {
        Some(t) => t.saturating_duration_since(Instant::now()).as_secs(),
        None => 0,
    }
}

pub fn window_open() -> bool { window_remaining() > 0 }

pub fn create_request(ip: &str, nonce: &str) -> bool {
    let mut g = state().lock().unwrap();
    if g.window_until.map(|t| t <= Instant::now()).unwrap_or(true) {
        return false;
    }
    g.pending.insert(nonce.to_string(), Entry { ip: ip.to_string(), at: Instant::now() });
    note(&mut g, "pair_request", ip, nonce);
    true
}

pub fn pending_list() -> Vec<(String, String, u64)> {
    let mut g = state().lock().unwrap();
    let now = Instant::now();
    g.pending.retain(|_, e| now.duration_since(e.at).as_secs() <= CONFIRM_TTL);
    g.pending.iter().map(|(k, e)| (k.clone(), e.ip.clone(), now.duration_since(e.at).as_secs()))
        .collect()
}

/// 返回被同意的请求 IP；None = 请求不存在/已过期。拒绝时返回 Some(ip) 但不写批准。
pub fn confirm(nonce: &str, allow: bool) -> Option<String> {
    let mut g = state().lock().unwrap();
    let e = g.pending.remove(nonce)?;
    if e.at.elapsed().as_secs() > CONFIRM_TTL {
        return None;
    }
    if allow {
        g.approved.insert(nonce.to_string(), Entry { ip: e.ip.clone(), at: Instant::now() });
    }
    note(&mut g, if allow { "pair_allow" } else { "pair_deny" }, &e.ip, nonce);
    Some(e.ip)
}

/// 一次性取走批准。IP 不一致时不删，防别人猜 nonce 烧掉记录。
pub fn take_approved(nonce: &str, ip: &str) -> bool {
    let mut g = state().lock().unwrap();
    let rec = match g.approved.get(nonce) {
        Some(v) => v,
        None => return false,
    };
    if rec.at.elapsed().as_secs() > CONFIRM_TTL {
        g.approved.remove(nonce);
        return false;
    }
    if rec.ip != ip {
        note(&mut g, "pair_ip_mismatch", ip, nonce);
        return false;
    }
    g.approved.remove(nonce);
    true
}

pub fn is_locked(ip: &str) -> bool {
    let mut g = state().lock().unwrap();
    let rec = match g.fails.get_mut(ip) {
        Some(v) => v,
        None => return false,
    };
    if let Some(t) = rec.lock_until {
        if t > Instant::now() {
            return true;
        }
        rec.lock_until = None;
        rec.count = 0;
    }
    false
}

pub fn fail(ip: &str) -> bool {
    let mut g = state().lock().unwrap();
    let rec = g.fails.entry(ip.to_string()).or_insert(Fail { count: 0, lock_until: None });
    // v1.61 坑：lock_until==None 表示还在累计，不能重置计数。
    if let Some(t) = rec.lock_until {
        if t <= Instant::now() {
            rec.count = 0;
            rec.lock_until = None;
        }
    }
    rec.count += 1;
    if rec.count >= FAIL_LIMIT {
        rec.lock_until = Some(Instant::now() + Duration::from_secs(LOCK_SECONDS));
        rec.count = 0;
    }
    let count = rec.count;
    let locked = rec.lock_until.map(|t| t > Instant::now()).unwrap_or(false);
    note(&mut g, "auth_fail", ip, &count.to_string());
    locked
}

pub fn success(ip: &str) {
    let mut g = state().lock().unwrap();
    g.fails.remove(ip);
    note(&mut g, "auth_ok", ip, "");
}

#[allow(dead_code)] // 给后续托盘/设置页显示鉴权事件用
pub fn events() -> Vec<String> {
    state().lock().unwrap().events.clone()
}

/// 无 rand 依赖的 128bit nonce：OS 随机种子 + 时间 + PID + 原子计数。
pub fn new_nonce() -> String {
    let seq = NONCE_SEQ.fetch_add(1, Ordering::Relaxed);
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos() as u64).unwrap_or(0);
    let seed = std::collections::hash_map::RandomState::new();
    let mut h1 = seed.build_hasher();
    nanos.hash(&mut h1);
    std::process::id().hash(&mut h1);
    seq.hash(&mut h1);
    let mut h2 = seed.build_hasher();
    seq.hash(&mut h2);
    nanos.hash(&mut h2);
    format!("{:016x}{:016x}", h1.finish(), h2.finish())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn approve_is_one_shot_and_ip_bound() {
        close_window();
        open_window(5);
        let nonce = new_nonce();
        assert!(create_request("127.0.0.2", &nonce));
        assert!(pending_list().iter().any(|(n, _, _)| n == &nonce));
        assert_eq!(confirm(&nonce, true), Some("127.0.0.2".to_string()));
        assert!(!take_approved(&nonce, "127.0.0.3"));  // IP 不符不消费
        assert!(take_approved(&nonce, "127.0.0.2"));
        assert!(!take_approved(&nonce, "127.0.0.2"));  // 一次性
        close_window();
    }

    #[test]
    fn window_closed_rejects_new_request() {
        close_window();
        assert!(!create_request("127.0.0.2", &new_nonce()));
        assert!(!window_open());
    }

    #[test]
    fn fail_counter_reaches_limit() {
        let ip = "203.0.113.77";  // 文档测试网段
        for _ in 0..FAIL_LIMIT - 1 {
            assert!(!fail(ip));
        }
        assert!(fail(ip));
        assert!(is_locked(ip));
        success(ip);
        assert!(!is_locked(ip));
    }
}
