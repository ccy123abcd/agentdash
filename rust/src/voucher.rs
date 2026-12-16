//! r0.18：兑换码后台同步（对齐 dashboard/voucher_core.py::report_used/status）。
//! 只处理「已兑 hash」和「吊销 hash」：激活本身永远离线、绝不等待网络；
//! 所有请求/错误都不写明文码、不写 token、不写设备路径。
use std::fs;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::config;
use crate::http_client;
use crate::json::{self, JVal};
use crate::license;

const DEFAULT_BASE: &str = "https://aivaultpro.com/api/agentdash";
const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";

fn base() -> String {
    std::env::var("AGENTDASH_VOUCHER_API").ok()
        .map(|s| s.trim().trim_end_matches('/').to_string())
        .filter(|s| !s.is_empty()).unwrap_or_else(|| DEFAULT_BASE.into())
}

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs()).unwrap_or(0)
}

fn is_hash(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn list_of(v: Option<JVal>) -> Vec<String> {
    match v {
        Some(JVal::Arr(xs)) => xs.iter().filter_map(|x| x.as_str())
            .filter(|s| is_hash(s)).map(|s| s.to_string()).collect(),
        _ => Vec::new(),
    }
}

fn voucher_state() -> (Vec<String>, Vec<String>, Vec<String>, u64, u64, u64) {
    let raw = license::state_text();
    let Some(state) = json::parse(&raw) else {
        return (Vec::new(), Vec::new(), Vec::new(), 0, 0, 0);
    };
    let v = state.get("voucher");
    let get_list = |k: &str| list_of(v.and_then(|x| x.get(k)).cloned());
    let num = |k: &str| v.and_then(|x| x.get(k)).and_then(|x| x.as_f64()).unwrap_or(0.0) as u64;
    (get_list("used"), get_list("reported"), get_list("revoked"),
        num("fails"), num("lock_until"), num("revoked_since"))
}

pub fn status_json() -> String {
    let (used, reported, revoked, fails, lock_until, _) = voucher_state();
    let t = now();
    JVal::Obj(vec![
        ("valid_codes".into(), JVal::Num(license::signed_hash_count() as f64)),
        ("used".into(), JVal::Num(used.len() as f64)),
        ("locked".into(), JVal::Bool(lock_until > t)),
        ("lock_left_s".into(), JVal::Num(lock_until.saturating_sub(t) as f64)),
        ("fails".into(), JVal::Num(fails as f64)),
        ("reported".into(), JVal::Num(reported.len() as f64)),
        ("revoked".into(), JVal::Num(revoked.len() as f64)),
    ]).to_compact()
}

fn utc_now() -> String {
    // 契约只要 ISO-8601；用 epoch 秒转 Z 时间，避免引 chrono。
    let secs = now() as i64;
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
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z",
        y, m, d, sod / 3600, (sod % 3600) / 60, sod % 60)
}

fn error_of(code: u16, body: &[u8], err: &str) -> String {
    if let Some(j) = json::parse(&String::from_utf8_lossy(body)) {
        if let Some(s) = j.get("error").and_then(|v| v.as_str()) {
            if !s.is_empty() { return s.to_string(); }
        }
    }
    if code != 0 { format!("http_{}", code) }
    else if err.is_empty() { "network".into() }
    else { err.to_string() }
}

/// GET /api/voucher/sync：上报未报 hash + 拉增量吊销；失败静默，不影响已激活 Pro。
pub fn sync_json() -> String {
    let (used, mut reported, mut revoked, _, _, mut since) = voucher_state();
    let mut out_reported = 0usize;
    let mut out_revoked = 0usize;
    let mut ok = true;
    let mut error = String::new();
    let dev = license::fingerprint();
    let ver = config::version();
    let headers = [("Content-Type", "application/json"), ("User-Agent", UA),
        ("Accept", "application/json")];

    for h in &used {
        if reported.contains(h) { continue; }
        let body = JVal::Obj(vec![
            ("code_hash".into(), JVal::Str(h.clone())),
            ("pair_id".into(), JVal::Null),
            ("device_id".into(), JVal::Str(dev.clone())),
            ("platform".into(), JVal::Str("windows".into())),
            ("app_version".into(), JVal::Str(ver.clone())),
            ("redeemed_at".into(), JVal::Str(utc_now())),
        ]).to_compact();
        let resp = http_client::request("POST", &format!("{}/redeemed", base()),
            &headers, Some(body.as_bytes()), 8);
        let accepted = resp.code == 200
            && resp.json().and_then(|j| j.get("ok").and_then(|v| v.as_bool())).unwrap_or(false);
        if accepted {
            reported.push(h.clone());
            out_reported += 1;
        } else {
            ok = false;
            error = error_of(resp.code, &resp.body, &resp.err);
            break;
        }
    }

    let resp = http_client::request("GET", &format!("{}/revoked?since={}", base(), since),
        &[("User-Agent", UA), ("Accept", "application/json")], None, 8);
    let mut deactivate = false;
    let active = {
        let st = json::parse(&license::state_text());
        st.and_then(|v| json::get_string_field(&v.to_compact(), "code"))
            .unwrap_or_default().strip_prefix("VOUCHER-").unwrap_or("").to_string()
    };
    if resp.code == 200 {
        if let Some(j) = resp.json() {
            if let Some(JVal::Arr(items)) = j.get("revoked").cloned() {
                for item in items {
                    let h = match item {
                        JVal::Obj(_) => item.get("code_hash").and_then(|v| v.as_str()).unwrap_or("").to_string(),
                        JVal::Str(s) => s,
                        _ => String::new(),
                    };
                    if is_hash(&h) && !revoked.contains(&h) {
                        revoked.push(h.clone());
                        out_revoked += 1;
                    }
                    if !active.is_empty() && active == h { deactivate = true; }
                }
            }
            if let Some(upd) = j.get("updated_at").and_then(|v| v.as_f64()) {
                since = upd as u64;
            }
        }
    } else {
        ok = false;
        if error.is_empty() { error = error_of(resp.code, &resp.body, &resp.err); }
    }

    license::apply_voucher_sync(&reported, &revoked, deactivate, since);
    let mut out = JVal::Obj(vec![
        ("ok".into(), JVal::Bool(ok)),
        ("reported".into(), JVal::Num(out_reported as f64)),
        ("revoked".into(), JVal::Num(out_revoked as f64)),
        ("deactivated".into(), JVal::Num(if deactivate { 1.0 } else { 0.0 })),
    ]);
    if !error.is_empty() { out.set("error", JVal::Str(error.chars().take(120).collect())); }
    out.to_compact()
}

/// 后台首次同步（20 秒后，之后每小时）；只由 main 启动，不阻塞激活。
pub fn start_watcher() {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    let _ = json::parse(&raw); // 提前读一次，确保路径异常不会在线程里反复触发
    let _ = std::thread::Builder::new().name("voucher-sync".into()).spawn(|| loop {
        std::thread::sleep(std::time::Duration::from_secs(20));
        let _ = sync_json();
        std::thread::sleep(std::time::Duration::from_secs(3600));
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hash_validation_and_device_id_are_stable() {
        assert!(is_hash("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"));
        assert!(!is_hash("BAD"));
        assert_eq!(license::fingerprint().len(), 32);
    }

    #[test]
    fn error_shape_never_contains_raw_body() {
        let e = error_of(500, b"token=secret", "boom");
        assert_eq!(e, "http_500");
    }
}
