//! r0.10：Rust 版授权/兑换码（只验签，无私钥，不存明文码）。
//!
//! 对齐 Python `voucher_core.py` / `license_core.py` 的「AGENTDASH- 兑换码」
//! 分支：码规范化 → SHA-256 → 在**已签清单**里查 → 写本机 license_state.json。
//! 清单只有 hash + Ed25519 签名 + 公钥，没有明文码、没有生成算法。
//! Python v1.67 的 license_state.json/device_id.json 一概不读写，避免污染现版。
use std::ffi::OsStr;
use std::fs;
use std::os::windows::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use sha2::{Digest, Sha256};
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegOpenKeyExW, RegQueryValueExW, RegSetValueExW,
    HKEY, HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, KEY_READ, KEY_WRITE, REG_SZ,
};

use crate::json::JVal;
use crate::{config, json, winutil};

const SIG_DOMAIN: &[u8] = b"AgentDash-Voucher-v1\n";
const ALPHABET: &[u8] = b"23456789ABCDEFGHJKMNPQRSTUVWXYZ";
const MAX_FAILS: u32 = 5;
const LOCK_BASE: u64 = 60;
const LOCK_MAX: u64 = 24 * 3600;
const TRIAL_SECONDS: u64 = 120 * 3600;
const BUY_URL: &str = "https://buy.stripe.com/3cI9AU1KV1H22qB3zk2kw00";

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_secs()
}

fn state_path() -> PathBuf {
    if let Ok(p) = std::env::var("AGENTDASH_RUST_LICENSE_STATE") {
        if !p.is_empty() {
            return PathBuf::from(p);
        }
    }
    // 单测缺省绝不读写仓库/生产的 license_state.json（隔离闸门用显式环境变量）。
    #[cfg(test)]
    return std::env::temp_dir().join(format!(
        "agentdash-rust-unit-{}-license_state.json", std::process::id()));
    #[allow(unreachable_code)]
    if config::is_addon() {
        return config::addon_data_dir().join("license_state.json");
    }
    config::dashboard_dir().join("license_state.json")
}

fn bak_path() -> PathBuf {
    PathBuf::from(format!("{}.bak", state_path().to_string_lossy()))
}

fn state_lock() -> &'static Mutex<()> {
    static L: OnceLock<Mutex<()>> = OnceLock::new();
    L.get_or_init(|| Mutex::new(()))
}

fn manifest_path() -> PathBuf {
    config::dashboard_dir().join("voucher_manifest.json")
}

fn pubkey_path() -> PathBuf {
    config::dashboard_dir().join("voucher_pubkey.json")
}

fn hex_decode(s: &str) -> Option<Vec<u8>> {
    if s.len() % 2 != 0 { return None; }
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len() / 2);
    for pair in b.chunks_exact(2) {
        let h = (pair[0] as char).to_digit(16)?;
        let l = (pair[1] as char).to_digit(16)?;
        out.push(((h << 4) | l) as u8);
    }
    Some(out)
}

fn hex_lower(bytes: &[u8]) -> String {
    const H: &[u8; 16] = b"0123456789abcdef";
    let mut s = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        s.push(H[(b >> 4) as usize] as char);
        s.push(H[(b & 15) as usize] as char);
    }
    s
}

fn is_hash(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

/// 只在 `"key": [ ... ]` 方括号区间里抓 64 位小写 hex，避免把 sig 误当 hash。
fn hash_list(text: &str, key: &str) -> Vec<String> {
    let needle = format!("\"{}\"", key);
    let start = match text.find(&needle) {
        Some(i) => i + needle.len(),
        None => return Vec::new(),
    };
    let rest = &text[start..];
    let lb = match rest.find('[') { Some(i) => i, None => return Vec::new() };
    let rb = match rest[lb..].find(']') { Some(i) => lb + i, None => return Vec::new() };
    let mut out = Vec::new();
    let mut cur = String::new();
    for c in rest[lb + 1..rb].chars() {
        if c.is_ascii_hexdigit() && !c.is_ascii_uppercase() {
            cur.push(c);
        } else {
            if is_hash(&cur) { out.push(std::mem::take(&mut cur)); } else { cur.clear(); }
        }
    }
    if is_hash(&cur) { out.push(cur); }
    out
}

fn number_field(text: &str, key: &str) -> u64 {
    let needle = format!("\"{}\"", key);
    let start = match text.find(&needle) {
        Some(i) => i + needle.len(),
        None => return 0,
    };
    let rest = &text[start..];
    let colon = match rest.find(':') { Some(i) => i, None => return 0 };
    let rest = rest[colon + 1..].trim_start();
    let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    digits.parse().unwrap_or(0)
}

fn normalize(code: &str) -> Result<String, (&'static str, &'static str)> {
    let flat: String = code.trim().to_uppercase()
        .chars().filter(|c| !c.is_whitespace() && *c != '-' && *c != '_').collect();
    if !flat.starts_with("AGENTDASH") {
        return Err(("bad_code", "激活码格式不对，请检查是否复制完整"));
    }
    let body = &flat["AGENTDASH".len()..];
    if body.len() != 12 || !body.bytes().all(|c| ALPHABET.contains(&c)) {
        return Err(("bad_code", "激活码格式不对，请检查是否复制完整"));
    }
    Ok(format!("AGENTDASH-{}-{}-{}", &body[0..4], &body[4..8], &body[8..12]))
}

fn code_hash(norm: &str) -> String {
    hex_lower(&Sha256::digest(norm.as_bytes()))
}

/// 与 Python `voucher_core.canonical()` 逐字节一致：
/// SIG_DOMAIN + json.dumps({"v":1,"hashes":sorted(hashes)}, sort_keys=True, separators=(",",":"))
fn canonical(hashes: &mut [String]) -> Vec<u8> {
    hashes.sort();
    let mut s = String::from("{\"hashes\":[");
    for (i, h) in hashes.iter().enumerate() {
        if i > 0 { s.push(','); }
        s.push('"'); s.push_str(h); s.push('"');
    }
    s.push_str("],\"v\":1}");
    let mut out = SIG_DOMAIN.to_vec();
    out.extend_from_slice(s.as_bytes());
    out
}

fn signed_hashes() -> Result<Vec<String>, (&'static str, &'static str)> {
    let m = fs::read_to_string(manifest_path()).unwrap_or_default();
    let p = fs::read_to_string(pubkey_path()).unwrap_or_default();
    let hashes = hash_list(&m, "hashes");
    if hashes.is_empty() { return Err(("no_manifest", "兑换码清单缺失")); }
    let sig = json::get_string_field(&m, "sig").unwrap_or_default();
    let pub_hex = json::get_string_field(&p, "pub").unwrap_or_default();
    let sig_bytes = match hex_decode(&sig) { Some(v) if v.len() == 64 => v, _ =>
        return Err(("bad_manifest", "兑换码清单签名异常")) };
    let pub_bytes: [u8; 32] = match hex_decode(&pub_hex).and_then(|v| v.try_into().ok()) {
        Some(v) => v,
        None => return Err(("bad_manifest", "兑换码公钥异常")),
    };
    let mut hs = hashes;
    let msg = canonical(&mut hs);
    let vk = match VerifyingKey::from_bytes(&pub_bytes) { Ok(v) => v, Err(_) =>
        return Err(("bad_manifest", "兑换码公钥异常")) };
    let sig = match Signature::from_slice(&sig_bytes) { Ok(v) => v, Err(_) =>
        return Err(("bad_manifest", "兑换码签名异常")) };
    if vk.verify(&msg, &sig).is_err() {
        return Err(("bad_manifest", "兑换码清单验签失败，已拒收"));
    }
    Ok(hs)
}

fn machine_guid() -> String {
    let path = winutil::wide("SOFTWARE\\Microsoft\\Cryptography");
    let name = winutil::wide("MachineGuid");
    let mut key: HKEY = 0;
    let rc = unsafe { RegOpenKeyExW(HKEY_LOCAL_MACHINE, path.as_ptr(), 0, KEY_READ, &mut key) };
    if rc != 0 { return String::new(); }
    let mut kind: u32 = 0;
    let mut data = vec![0u8; 2048];
    let mut len = data.len() as u32;
    let rc = unsafe {
        RegQueryValueExW(key, name.as_ptr(), std::ptr::null(), &mut kind,
                         data.as_mut_ptr(), &mut len)
    };
    unsafe { RegCloseKey(key) };
    if rc != 0 || (kind != 1 && kind != 2) { return String::new(); }
    let units = (len as usize / 2).min(1024);
    let words: Vec<u16> = data[..units * 2].chunks_exact(2)
        .map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
    String::from_utf16_lossy(&words).trim_end_matches('\0').trim().to_string()
}

/// 32 位大写 hex 设备码。诚实边界：Rust 版只用 MachineGuid；
/// 兑换码是按 hash 认码，不依赖签名码里的设备指纹，所以不影响本单激活。
pub fn fingerprint() -> String {
    let guid = machine_guid();
    if guid.is_empty() { return "00000000000000000000000000000000".into(); }
    let d = Sha256::digest(guid.as_bytes());
    d[..16].iter().map(|b| format!("{:02X}", b)).collect()
}

// ---- r0.63 Fix A：首启立即落盘 + HKCU/%LOCALAPPDATA% 双锚点 + last_seen 防回拨 ----
// 对齐 dashboard/license_core.py（v0.35 起）的三处取最早时间戳语义；锚点只收紧不放宽。
// 测试重定向：AGENTDASH_RUST_ANCHOR_REG（HKCU 子键）/ AGENTDASH_RUST_ANCHOR_FILE（锚点文件），
// 隔离测试设置后绝不触碰真实 Software\AgentDash 或 %LOCALAPPDATA%\AgentDash\install.json。

const ANCHOR_REG_DEFAULT: &str = "Software\\AgentDash";
const ANCHOR_REG_NAME: &str = "first_seen";

fn wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
}

fn anchor_reg_subkey() -> Option<String> {
    if let Ok(v) = std::env::var("AGENTDASH_RUST_ANCHOR_REG") {
        if !v.trim().is_empty() { return Some(v.trim().to_string()); }
    }
    #[cfg(test)]
    return None;
    #[allow(unreachable_code)]
    Some(ANCHOR_REG_DEFAULT.to_string())
}

fn anchor_file_path() -> Option<PathBuf> {
    if let Ok(v) = std::env::var("AGENTDASH_RUST_ANCHOR_FILE") {
        if !v.trim().is_empty() { return Some(PathBuf::from(v)); }
    }
    #[cfg(test)]
    return None;
    #[allow(unreachable_code)]
    std::env::var("LOCALAPPDATA").ok().filter(|s| !s.is_empty())
        .map(|base| PathBuf::from(base).join("AgentDash").join("install.json"))
}

fn reg_read_sz(subkey: &str, name: &str) -> Option<String> {
    let path = wide(subkey);
    let n = wide(name);
    unsafe {
        let mut key: HKEY = 0;
        if RegOpenKeyExW(HKEY_CURRENT_USER, path.as_ptr(), 0, KEY_READ, &mut key) != 0 {
            return None;
        }
        let mut kind: u32 = 0;
        let mut data = vec![0u8; 512];
        let mut len = data.len() as u32;
        let rc = RegQueryValueExW(key, n.as_ptr(), std::ptr::null(), &mut kind,
                                 data.as_mut_ptr(), &mut len);
        RegCloseKey(key);
        if rc != 0 || kind != REG_SZ || len == 0 { return None; }
        let units = (len as usize / 2).min(256);
        let words: Vec<u16> = data[..units * 2].chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        Some(String::from_utf16_lossy(&words).trim_end_matches('\0').trim().to_string())
    }
}

fn reg_write_sz(subkey: &str, name: &str, value: &str) {
    let path = wide(subkey);
    let n = wide(name);
    let v = wide(value);
    unsafe {
        let mut key: HKEY = 0;
        if RegCreateKeyExW(HKEY_CURRENT_USER, path.as_ptr(), 0, std::ptr::null(), 0,
                           KEY_READ | KEY_WRITE, std::ptr::null(), &mut key,
                           std::ptr::null_mut()) != 0 {
            return;
        }
        let _ = RegSetValueExW(key, n.as_ptr(), 0, REG_SZ, v.as_ptr() as *const u8,
                               (v.len() * 2) as u32);
        RegCloseKey(key);
    }
}

fn read_file_ts(p: &Path) -> u64 {
    fs::read_to_string(p).ok()
        .and_then(|s| json::parse(&s))
        .map(|v| v.get("first_seen").and_then(|x| x.as_f64()).unwrap_or(0.0).max(0.0) as u64)
        .unwrap_or(0)
}

fn read_anchors() -> Vec<u64> {
    let mut out = Vec::new();
    if let Some(sub) = anchor_reg_subkey() {
        if let Some(s) = reg_read_sz(&sub, ANCHOR_REG_NAME) {
            if let Ok(v) = s.parse::<u64>() { if v > 0 { out.push(v); } }
        }
    }
    if let Some(p) = anchor_file_path() {
        let v = read_file_ts(&p);
        if v > 0 { out.push(v); }
    }
    out
}

/// 只收紧不放宽：某一处锚点已有更早的值时不覆盖它；空/更晚的槽位才写成 ts。
fn tighten_anchors(ts: u64) {
    if ts == 0 { return; }
    if let Some(sub) = anchor_reg_subkey() {
        let cur = reg_read_sz(&sub, ANCHOR_REG_NAME)
            .and_then(|s| s.parse::<u64>().ok()).unwrap_or(0);
        if cur == 0 || ts < cur {
            reg_write_sz(&sub, ANCHOR_REG_NAME, &ts.to_string());
        }
    }
    if let Some(p) = anchor_file_path() {
        let cur = read_file_ts(&p);
        if cur == 0 || ts < cur {
            if let Some(parent) = p.parent() { let _ = fs::create_dir_all(parent); }
            let body = format!("{{\"first_seen\":{},\"v\":1}}", ts);
            let tmp = PathBuf::from(format!("{}.tmp", p.to_string_lossy()));
            if fs::write(&tmp, body.as_bytes()).is_ok() {
                let _ = fs::rename(&tmp, &p);
            }
        }
    }
}

fn obj_u64(v: &JVal, key: &str) -> u64 {
    v.get(key).and_then(|x| x.as_f64()).unwrap_or(0.0).max(0.0) as u64
}

/// 纯规则（无 I/O）：返回 (effective_now, changed)。
/// - last_seen 在 [now-∞, now+24h] 内视为可信单调下界，回拨系统时钟不会让时间倒退；
///   比当前时间晚超过 24h 的 last_seen 视为篡改，按当前真实时间处理。
/// - trial_start 取状态文件与全部外部锚点中「合理（>0 且 ≤ now+24h）」的最小值；无候选则从 now 起算。
/// - trial_start 变化立即写盘；last_seen 每 ≥60s 落盘一次（防频繁 IO），首建必落盘。
fn apply_trial_rules(state: &mut JVal, raw_now: u64, anchors: &[u64]) -> (u64, bool) {
    let seen = obj_u64(state, "last_seen");
    let eff_now = if seen <= raw_now.saturating_add(86400) { raw_now.max(seen) } else { raw_now };
    let plausible = |ts: u64| ts > 0 && ts <= eff_now.saturating_add(86400);
    let mut cands: Vec<u64> = Vec::new();
    let cur_ts = obj_u64(state, "trial_start");
    if plausible(cur_ts) { cands.push(cur_ts); }
    for &a in anchors { if plausible(a) { cands.push(a); } }
    let ts = cands.into_iter().min().unwrap_or(eff_now);
    let mut changed = false;
    if cur_ts != ts {
        state.set("trial_start", JVal::Num(ts as f64));
        changed = true;
    }
    if seen == 0 || eff_now.saturating_sub(seen) >= 60 || cur_ts != ts {
        state.set("last_seen", JVal::Num(eff_now as f64));
        changed = true;
    }
    if state.get("v").is_none() {
        state.set("v", JVal::Num(1.0));
        changed = true;
    }
    (eff_now, changed)
}

fn parse_state_file(p: &Path) -> Option<JVal> {
    let s = fs::read_to_string(p).ok()?;
    match json::parse(&s) {
        Some(v @ JVal::Obj(_)) if v.get("trial_start").is_some() => Some(v),
        _ => None,
    }
}

fn save_state(state: &JVal) {
    let _guard = state_lock().lock().unwrap_or_else(|e| e.into_inner());
    let p = state_path();
    if let Some(parent) = p.parent() { let _ = fs::create_dir_all(parent); }
    let text = state.to_pretty();
    let tmp = PathBuf::from(format!("{}.rust.tmp", p.to_string_lossy()));
    if fs::write(&tmp, text.as_bytes()).is_ok() {
        let _ = fs::rename(&tmp, &p);
    }
    // .bak 镜像（与 Python 一致），双写均在互斥锁内，减少断电/抢占半截文件风险。
    let bak = bak_path();
    let btmp = PathBuf::from(format!("{}.tmp", bak.to_string_lossy()));
    if fs::write(&btmp, text.as_bytes()).is_ok() {
        let _ = fs::rename(&btmp, &bak);
    }
}

/// 读取并确保试用起点已落盘（首启立即写，不等 20s voucher 同步），返回 (状态对象, effective_now)。
fn load_state() -> (JVal, u64) {
    let raw_now = now();
    let existed = state_path().is_file();
    let mut state = parse_state_file(&state_path())
        .or_else(|| parse_state_file(&bak_path()))
        .unwrap_or(JVal::Obj(Vec::new()));
    let anchors = read_anchors();
    let (eff_now, changed) = apply_trial_rules(&mut state, raw_now, &anchors);
    if !existed || changed {
        save_state(&state);
    }
    let ts = obj_u64(&state, "trial_start");
    tighten_anchors(ts);
    (state, eff_now)
}

fn str_list_json(items: &[String]) -> JVal {
    JVal::Arr(items.iter().map(|h| JVal::Str(h.clone())).collect())
}

#[allow(clippy::too_many_arguments)]
fn write_state(trial: u64, license_code: &str, bound_fp: &str, activated_at: u64,
               issued_at: u64, used: &[String], fails: u32, lock_until: u64, revoked: &[String]) {
    let (mut state, _) = load_state();
    state.set("trial_start", JVal::Num(trial as f64));
    state.set("license", JVal::Obj(vec![
        ("code".into(), JVal::Str(license_code.to_string())),
        ("kind".into(), JVal::Str("voucher".into())),
        ("bound_fp".into(), JVal::Str(bound_fp.to_string())),
        ("activated_at".into(), JVal::Num(activated_at as f64)),
        ("issued_at".into(), JVal::Num(issued_at as f64)),
        ("code_cid".into(), JVal::Str("VOUCHER".into())),
        ("rebind_count".into(), JVal::Num(0.0)),
    ]));
    let mut v = match state.get("voucher").cloned() {
        Some(JVal::Obj(o)) => JVal::Obj(o),
        _ => JVal::Obj(Vec::new()),
    };
    v.set("used", str_list_json(used));
    v.set("fails", JVal::Num(fails as f64));
    v.set("lock_until", JVal::Num(lock_until as f64));
    v.set("revoked", str_list_json(revoked));
    // reported / revoked_since 等其它键原样保留（旧的格式化重写会把它们抹掉）。
    state.set("voucher", v);
    save_state(&state);
}

/// Fix B 门控入口：当前是否允许 Pro 权益（试用未到期或已激活均 true，到期/吊销 false）。
/// 每次实时读状态与已签清单，不做长缓存；读取/解析异常时按 false（fail-closed）。
pub fn pro_allowed() -> bool {
    match json::parse(&status_json()) {
        Some(v) => v.get("pro").and_then(|x| x.as_bool()).unwrap_or(false),
        None => false,
    }
}

fn json_bool(b: bool) -> &'static str { if b { "true" } else { "false" } }

pub fn status_json() -> String {
    let (st_val, t) = load_state();
    let st = st_val.to_compact();
    let trial_start = number_field(&st, "trial_start");
    let fp = fingerprint();
    let code = json::get_string_field(&st, "code").unwrap_or_default();
    let bound = json::get_string_field(&st, "bound_fp").unwrap_or_default();
    let activated_at = number_field(&st, "activated_at");
    let used = hash_list(&st, "used");
    let revoked = hash_list(&st, "revoked");
    let hash = if let Some(h) = code.strip_prefix("VOUCHER-") { h.to_string() } else { String::new() };
    let valid = !hash.is_empty() && bound == fp && used.contains(&hash) && !revoked.contains(&hash)
        && signed_hashes().map(|hs| hs.contains(&hash)).unwrap_or(false);
    let left = TRIAL_SECONDS.saturating_sub(t.saturating_sub(trial_start));
    let (state, pro) = if valid { ("activated", true) }
        else if left > 0 { ("trial", true) } else { ("expired", false) };
    let eff = if pro { "\"mic\",\"camera\",\"tts\",\"spirit-pet\"" } else { "" };
    format!(
        "{{\"state\":\"{}\",\"pro\":{},\"effective\":[{}],\
\"entitlements\":[\"mic\",\"camera\",\"tts\",\"spirit-pet\"],\
\"fp\":{},\"bound_fp\":{},\"bound_this_device\":{},\"activated_at\":{},\
\"code_cid\":{},\"code_iat\":{},\"trial_start\":{},\"trial_left_s\":{},\
\"trial_left_h\":{},\"trial_seconds\":{},\"rebind_month\":\"\",\"rebind_used\":0,\
\"rebind_left\":2,\"rebind_max\":2,\"rebind_window\":\"calendar_month\",\
\"online_mode\":\"online\",\"activation_url\":\"{}\",\"public_key\":\"\",\"public_keys\":[]}}",
        state, json_bool(pro), eff,
        json::escape(&fp), json::escape(&bound), json_bool(valid), activated_at,
        if valid { "\"VOUCHER\"" } else { "\"\"" }, if valid { activated_at } else { 0 },
        trial_start, left, format!("{:.1}", left as f64 / 3600.0), TRIAL_SECONDS, BUY_URL)
}

/// r0.18：兑换码同步用的状态文本 / 清单计数，不暴露私钥或明文码（先确保 trial_start 落盘）。
pub fn state_text() -> String { load_state().0.to_compact() }

pub fn signed_hash_count() -> usize {
    signed_hashes().map(|v| v.len()).unwrap_or(0)
}

/// r0.18：把同步结果写回 voucher 段；保留 trial/license 其它字段，吊销当前码时清 license。
pub fn apply_voucher_sync(reported: &[String], revoked: &[String], deactivate: bool, revoked_since: u64) {
    let (mut state, _) = load_state();
    let mut v = match state.get("voucher").cloned() {
        Some(JVal::Obj(o)) => JVal::Obj(o),
        _ => JVal::Obj(Vec::new()),
    };
    let mut merged_reported: Vec<String> = match v.get("reported").cloned() {
        Some(JVal::Arr(xs)) => xs.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect(),
        _ => Vec::new(),
    };
    for h in reported {
        if !merged_reported.contains(h) { merged_reported.push(h.clone()); }
    }
    let mut merged_revoked: Vec<String> = match v.get("revoked").cloned() {
        Some(JVal::Arr(xs)) => xs.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect(),
        _ => Vec::new(),
    };
    for h in revoked {
        if !merged_revoked.contains(h) { merged_revoked.push(h.clone()); }
    }
    v.set("reported", JVal::Arr(merged_reported.into_iter().map(JVal::Str).collect()));
    v.set("revoked", JVal::Arr(merged_revoked.iter().cloned().map(JVal::Str).collect()));
    if revoked_since > 0 { v.set("revoked_since", JVal::Num(revoked_since as f64)); }
    state.set("voucher", v);
    if deactivate { state.set("license", JVal::Obj(Vec::new())); }
    save_state(&state);
}

pub fn public_status_json() -> String {
    let s = status_json();
    let state = json::get_string_field(&s, "state").unwrap_or_else(|| "expired".into());
    let pro = s.contains("\"pro\":true");
    let left = number_field(&s, "trial_left_h");
    format!("{{\"state\":{},\"pro\":{},\"trial_left_h\":{},\"rebind_left\":2}}",
            json::escape(&state), json_bool(pro), left)
}

pub fn activate(body: &str) -> String {
    let code = json::get_string_field(body, "code").unwrap_or_default();
    if code.trim().is_empty() {
        return "{\"ok\":false,\"code\":\"empty\"}".into();
    }
    let norm = match normalize(&code) { Ok(v) => v, Err((c, m)) =>
        return format!("{{\"ok\":false,\"code\":{},\"msg\":{}}}", json::escape(c), json::escape(m)) };
    let (st_val, _) = load_state();
    let st = st_val.to_compact();
    let trial = number_field(&st, "trial_start");
    let t = now();
    let fails = number_field(&st, "fails") as u32;
    let lock_until = number_field(&st, "lock_until");
    let used = hash_list(&st, "used");
    let revoked = hash_list(&st, "revoked");
    let license_code = json::get_string_field(&st, "code").unwrap_or_default();
    let bound = json::get_string_field(&st, "bound_fp").unwrap_or_default();
    let activated_at = number_field(&st, "activated_at");
    if lock_until > t {
        return format!("{{\"ok\":false,\"code\":\"locked\",\"msg\":{}}}",
            json::escape(&format!("输错次数过多，请 {} 秒后再试", lock_until - t)));
    }
    let signed = match signed_hashes() { Ok(v) => v, Err((c, m)) =>
        return format!("{{\"ok\":false,\"code\":{},\"msg\":{}}}", json::escape(c), json::escape(m)) };
    let h = code_hash(&norm);
    if !signed.contains(&h) {
        let n = fails + 1;
        if n >= MAX_FAILS {
            let shift = n - MAX_FAILS;
            let secs = LOCK_BASE.saturating_mul(1u64 << shift.min(24)).min(LOCK_MAX);
            write_state(trial, &license_code, &bound, activated_at, activated_at,
                        &used, 0, t + secs, &revoked);
            return format!("{{\"ok\":false,\"code\":\"locked\",\"msg\":{}}}",
                json::escape(&format!("输错 {} 次，已锁定 {} 秒", MAX_FAILS, secs)));
        }
        write_state(trial, &license_code, &bound, activated_at, activated_at,
                    &used, n, 0, &revoked);
        return format!("{{\"ok\":false,\"code\":\"bad_code\",\"msg\":{}}}",
            json::escape(&format!("激活码无效（还可尝试 {} 次）", MAX_FAILS - n)));
    }
    if used.contains(&h) || revoked.contains(&h) {
        return "{\"ok\":false,\"code\":\"already_used\",\"msg\":\"这个激活码已经使用过了\"}".into();
    }
    let mut new_used = used;
    new_used.push(h.clone());
    let fp = fingerprint();
    write_state(trial, &format!("VOUCHER-{}", h), &fp, t, t, &new_used, 0, 0, &revoked);
    format!("{{\"ok\":true,\"kind\":\"voucher\",\"status\":{}}}", status_json())
}

pub fn buy_url() -> String {
    let fp = fingerprint();
    if fp.is_empty() {
        BUY_URL.to_string()
    } else {
        format!("{}?client_reference_id={}", BUY_URL, fp)
    }
}

pub fn open_buy_json() -> String {
    format!("{{\"ok\":true,\"url\":{}}}", json::escape(BUY_URL))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalize_accepts_pasted_code() {
        let got = normalize(" agentdash-jhru gc63 k9hy ").unwrap();
        assert_eq!(got, "AGENTDASH-JHRU-GC63-K9HY");
    }

    #[test]
    fn normalize_rejects_bad_alphabet() {
        assert!(normalize("AGENTDASH-0000-0000-0000").is_err());
    }

    #[test]
    fn canonical_is_python_compatible() {
        let mut hs = vec!["bb".to_string(), "aa".to_string()];
        let msg = canonical(&mut hs);
        assert!(msg.starts_with(SIG_DOMAIN));
        assert!(String::from_utf8_lossy(&msg).contains("{\"hashes\":[\"aa\",\"bb\"],\"v\":1}"));
    }

    #[test]
    fn code_hash_is_lowercase_sha256() {
        let h = code_hash("AGENTDASH-JHRU-GC63-K9HY");
        assert_eq!(h.len(), 64);
        assert!(h.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)));
    }

    #[test]
    fn trial_first_creation_sets_start_and_last_seen_once() {
        let now0 = 1_800_000_000u64;
        let mut s = JVal::Obj(Vec::new());
        let (eff0, changed0) = apply_trial_rules(&mut s, now0, &[]);
        assert_eq!(eff0, now0);
        assert!(changed0);
        assert_eq!(obj_u64(&s, "trial_start"), now0);
        assert_eq!(obj_u64(&s, "last_seen"), now0);
        // 2.5 秒后再次读取：trial_start 不动，last_seen 不到 60s 不重写，但 effective_now 照常推进。
        let (eff1, changed1) = apply_trial_rules(&mut s, now0 + 2, &[]);
        assert_eq!(eff1, now0 + 2);
        assert!(!changed1);
        assert_eq!(obj_u64(&s, "trial_start"), now0);
        let left = TRIAL_SECONDS.saturating_sub(eff1 - obj_u64(&s, "trial_start"));
        assert_eq!(left, TRIAL_SECONDS - 2);
    }

    #[test]
    fn trial_anchor_prevents_reset_after_state_deletion() {
        let raw_now = 1_800_000_000u64;
        let anchor_ts = raw_now - 6 * 86400; // 锚点记录的是 6 天前
        // 模拟状态文件被删：空对象 + 外部锚点仍在 → trial_start 取锚点，剩余 0。
        let mut fresh = JVal::Obj(Vec::new());
        let (eff, _) = apply_trial_rules(&mut fresh, raw_now, &[anchor_ts]);
        assert_eq!(obj_u64(&fresh, "trial_start"), anchor_ts);
        assert_eq!(TRIAL_SECONDS.saturating_sub(eff - obj_u64(&fresh, "trial_start")), 0);
    }

    #[test]
    fn trial_min_of_state_and_anchors_and_ignore_absurd() {
        let raw_now = 1_800_000_000u64;
        let mut s = JVal::Obj(vec![("trial_start".into(), JVal::Num((raw_now - 3600) as f64))]);
        // 状态文件比锚点晚：取更早的锚点（只收紧）；比 24h 后还晚的异常锚点忽略。
        apply_trial_rules(&mut s, raw_now, &[raw_now - 9000, raw_now + 3 * 86400, 0]);
        assert_eq!(obj_u64(&s, "trial_start"), raw_now - 9000);
    }

    #[test]
    fn trial_last_seen_blocks_clock_rollback() {
        let base = 1_800_000_000u64;
        // 上次见到的时间为 base+3600（试用已跑 2 天 + 1h），现在时钟被回拨 1 小时到 base+? → raw_now 比 seen 早 1h。
        let mut s = JVal::Obj(vec![
            ("trial_start".into(), JVal::Num((base - 2 * 86400) as f64)),
            ("last_seen".into(), JVal::Num((base + 3600) as f64)),
        ]);
        let (eff, _) = apply_trial_rules(&mut s, base, &[]);
        assert_eq!(eff, base + 3600);
        // 剩余时长按 base+3600 算，而不是按回拨后的 base 算（否则白捡 1 小时）。
        let left = TRIAL_SECONDS.saturating_sub(eff - obj_u64(&s, "trial_start"));
        assert_eq!(left, TRIAL_SECONDS - (2 * 86400 + 3600));
        // 超出 24h 容忍窗口的伪造 last_seen 视为篡改，拉回真实时钟。
        let mut evil = JVal::Obj(vec![
            ("trial_start".into(), JVal::Num((base - 86400) as f64)),
            ("last_seen".into(), JVal::Num((base + 5 * 86400) as f64)),
        ]);
        let (eff2, _) = apply_trial_rules(&mut evil, base, &[]);
        assert_eq!(eff2, base);
    }
}
