//! r0.10：Rust 版授权/兑换码（只验签，无私钥，不存明文码）。
//!
//! 对齐 Python `voucher_core.py` / `license_core.py` 的「AGENTDASH- 兑换码」
//! 分支：码规范化 → SHA-256 → 在**已签清单**里查 → 写本机 license_state.json。
//! 清单只有 hash + Ed25519 签名 + 公钥，没有明文码、没有生成算法。
//! Python v1.67 的 license_state.json/device_id.json 一概不读写，避免污染现版。
use std::fs;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use sha2::{Digest, Sha256};
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_LOCAL_MACHINE, KEY_READ,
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
    config::dashboard_dir().join("license_state.json")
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

fn read_state() -> String {
    let p = state_path();
    match fs::read_to_string(&p) {
        Ok(s) if s.trim().starts_with('{') => s,
        _ => format!("{{\"trial_start\":{}}}\n", now()),
    }
}

fn write_state(trial: u64, license_code: &str, bound_fp: &str, activated_at: u64,
               issued_at: u64, used: &[String], fails: u32, lock_until: u64, revoked: &[String]) {
    let mut used_json = String::new();
    for (i, h) in used.iter().enumerate() {
        if i > 0 { used_json.push(','); }
        used_json.push('"'); used_json.push_str(h); used_json.push('"');
    }
    let mut revoked_json = String::new();
    for (i, h) in revoked.iter().enumerate() {
        if i > 0 { revoked_json.push(','); }
        revoked_json.push('"'); revoked_json.push_str(h); revoked_json.push('"');
    }
    let state = format!(
        "{{\n  \"trial_start\": {},\n  \"license\": {{\"code\":{},\"kind\":\"voucher\",\
\"bound_fp\":{},\"activated_at\":{},\"issued_at\":{},\"code_cid\":\"VOUCHER\",\"rebind_count\":0}},\n\
  \"voucher\": {{\"used\":[{}],\"fails\":{},\"lock_until\":{},\"reported\":[],\"revoked\":[{}]}}\n}}\n",
        trial, json::escape(license_code), json::escape(bound_fp), activated_at, issued_at,
        used_json, fails, lock_until, revoked_json);
    let p = state_path();
    if let Some(parent) = p.parent() { let _ = fs::create_dir_all(parent); }
    let tmp = p.with_extension("rust.tmp");
    if fs::write(&tmp, state.as_bytes()).is_ok() { let _ = fs::rename(&tmp, &p); }
}

fn json_bool(b: bool) -> &'static str { if b { "true" } else { "false" } }

pub fn status_json() -> String {
    let st = read_state();
    let trial_start = number_field(&st, "trial_start");
    let t = now();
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

/// r0.18：兑换码同步用的只读状态文本 / 清单计数，不暴露私钥或明文码。
pub fn state_text() -> String { read_state() }

pub fn signed_hash_count() -> usize {
    signed_hashes().map(|v| v.len()).unwrap_or(0)
}

/// r0.18：把同步结果写回 voucher 段；保留 trial/license 其它字段，吊销当前码时清 license。
pub fn apply_voucher_sync(reported: &[String], revoked: &[String], deactivate: bool, revoked_since: u64) {
    let raw = read_state();
    let mut state = match json::parse(&raw) {
        Some(JVal::Obj(o)) => JVal::Obj(o),
        _ => JVal::Obj(Vec::new()),
    };
    if state.get("trial_start").is_none() { state.set("trial_start", JVal::Num(now() as f64)); }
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
    let p = state_path();
    if let Some(parent) = p.parent() { let _ = fs::create_dir_all(parent); }
    let tmp = p.with_extension("rust.tmp");
    if fs::write(&tmp, state.to_compact().as_bytes()).is_ok() { let _ = fs::rename(&tmp, &p); }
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
    let st = read_state();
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
}
