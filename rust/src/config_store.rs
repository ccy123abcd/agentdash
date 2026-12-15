//! r0.04：apps.json 配置写入（对齐 dashboard/server.py::apply_config）。
//! 只改白名单键，其余字段（尤其 token）原样保留；临时文件 + rename 原子落盘。
//! 可用 AGENTDASH_RUST_CONFIG_PATH 指向测试副本，闸门绝不碰生产配置。
use std::fs;
use std::io::Write;
use std::path::Path;

use crate::config;
use crate::json::{self, JVal};

fn as_str(v: &JVal) -> Option<String> {
    v.as_str().map(|s| s.to_string())
}

fn norm_locale(s: &str) -> String {
    if s.trim().to_ascii_lowercase().starts_with("en") { "en".into() } else { "zh".into() }
}

fn bool_field(body: &JVal, key: &str, cfg: &mut JVal) {
    if let Some(v) = body.get(key).and_then(|x| x.as_bool()) {
        cfg.set(key, JVal::Bool(v));
    }
}

/// 把请求体补丁打到 apps.json 文本上。返回 (新文本, 回包摘要)。
pub fn patch(raw: &str, body_text: &str) -> Result<(String, String), String> {
    let mut cfg = json::parse(raw).ok_or_else(|| "apps.json 解析失败".to_string())?;
    let body = json::parse(body_text).ok_or_else(|| "bad request".to_string())?;
    if !matches!(cfg, JVal::Obj(_)) || !matches!(body, JVal::Obj(_)) {
        return Err("bad request".into());
    }

    // 数组/对象类：只收合法形状，坏值回落。
    if let Some(v) = body.get("blocks") {
        match v {
            JVal::Arr(xs) if !xs.is_empty() && xs.iter().all(|x| matches!(x, JVal::Str(_))) => {
                cfg.set("blocks", v.clone());
            }
            JVal::Arr(_) => return Err("至少要留一个模块".into()),
            _ => {}
        }
    }
    if let Some(JVal::Arr(xs)) = body.get("apps") {
        cfg.set("apps", JVal::Arr(xs.clone()));
    }
    if let Some(JVal::Obj(sizes)) = body.get("block_sizes") {
        let valid = sizes.iter().all(|(_, v)| matches!(v, JVal::Arr(a) if a.len() == 2));
        if valid && !sizes.is_empty() {
            cfg.set("block_sizes", JVal::Obj(sizes.clone()));
        }
    }
    if let Some(JVal::Obj(keys)) = body.get("api_keys") {
        let mut merged = match cfg.get("api_keys") {
            Some(JVal::Obj(o)) => o.clone(),
            _ => Vec::new(),
        };
        for prov in ["deepseek", "openrouter"] {
            if let Some(v) = keys.iter().find(|(k, _)| k == prov).map(|(_, v)| v) {
                let val = as_str(v).unwrap_or_default();
                let val = val.trim().chars().take(200).collect::<String>();
                merged.retain(|(k, _)| k != prov);
                if !val.is_empty() {
                    merged.push((prov.to_string(), JVal::Str(val)));
                }
            }
        }
        cfg.set("api_keys", JVal::Obj(merged));
    }

    // 简单标量。
    if let Some(v) = body.get("folder").and_then(as_str) {
        let f = v.trim().replace('/', "\\");
        if !f.is_empty() && !Path::new(&f).is_dir() {
            return Err("文件夹不存在".into());
        }
        cfg.set("folder", JVal::Str(f));
    }
    if let Some(v) = body.get("usb_tether").and_then(as_str) {
        let v = if matches!(v.as_str(), "auto" | "always" | "never") { v } else { "auto".into() };
        cfg.set("usb_tether", JVal::Str(v));
    }
    if let Some(v) = body.get("diag_endpoint").and_then(as_str) {
        if v.starts_with("https://") {
            cfg.set("diag_endpoint", JVal::Str(v.chars().take(300).collect()));
        }
    }
    if let Some(v) = body.get("lang").and_then(as_str) {
        cfg.set("lang", JVal::Str(norm_locale(&v)));
    }
    if let Some(v) = body.get("font_scale").and_then(as_str) {
        let v = v.trim().to_ascii_lowercase();
        let v = if matches!(v.as_str(), "small" | "normal" | "large") { v } else { "normal".into() };
        cfg.set("font_scale", JVal::Str(v));
    }
    if let Some(v) = body.get("theme").and_then(as_str) {
        cfg.set("theme", JVal::Str(
            if v.eq_ignore_ascii_case("light") { "light" } else { "dark" }.into()));
    }
    if let Some(v) = body.get("refresh_ms").and_then(|x| x.as_f64()) {
        let v = v as u64;
        let v = if matches!(v, 1500 | 3000 | 5000) { v } else { 3000 };
        cfg.set("refresh_ms", JVal::Num(v as f64));
    }
    for key in ["haptic", "mic_auto", "keep_screen", "auto_update", "diag_enabled"] {
        bool_field(&body, key, &mut cfg);
    }

    let text = cfg.to_compact();
    let summary = summary_of(&cfg);
    Ok((text, summary))
}

fn pick(cfg: &JVal, key: &str, default: JVal) -> JVal {
    cfg.get(key).cloned().unwrap_or(default)
}

pub fn summary_of(cfg: &JVal) -> String {
    let items = vec![
        ("ok".to_string(), JVal::Bool(true)),
        ("msg".to_string(), JVal::Str("已保存".into())),
        ("folder".to_string(), pick(cfg, "folder", JVal::Str(String::new()))),
        ("blocks".to_string(), pick(cfg, "blocks", JVal::Arr(Vec::new()))),
        ("apps".to_string(), pick(cfg, "apps", JVal::Arr(Vec::new()))),
        ("haptic".to_string(), pick(cfg, "haptic", JVal::Bool(true))),
        ("mic_auto".to_string(), pick(cfg, "mic_auto", JVal::Bool(true))),
        ("keep_screen".to_string(), pick(cfg, "keep_screen", JVal::Bool(true))),
        ("usb_tether".to_string(), pick(cfg, "usb_tether", JVal::Str("auto".into()))),
        ("lang".to_string(), pick(cfg, "lang", JVal::Str("zh".into()))),
        ("theme".to_string(), pick(cfg, "theme", JVal::Str("dark".into()))),
        ("refresh_ms".to_string(), pick(cfg, "refresh_ms", JVal::Num(3000.0))),
    ];
    JVal::Obj(items).to_compact()
}

/// 真正落盘；失败返回错误文本，绝不留半个 apps.json。
pub fn apply(body_text: &str) -> Result<String, String> {
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).map_err(|e| format!("读取配置失败: {}", e))?;
    let (next, summary) = patch(&raw, body_text)?;
    let tmp = path.with_extension("json.rust.tmp");
    let mut f = fs::File::create(&tmp).map_err(|e| format!("写临时文件失败: {}", e))?;
    f.write_all(next.as_bytes()).map_err(|e| format!("写配置失败: {}", e))?;
    f.sync_all().map_err(|e| format!("刷盘失败: {}", e))?;
    drop(f);
    fs::rename(&tmp, &path).map_err(|e| format!("替换配置失败: {}", e))?;
    Ok(summary)
}

pub fn get_summary() -> String {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    match json::parse(&raw) {
        Some(cfg) => summary_of(&cfg),
        None => summary_of(&JVal::Obj(Vec::new())),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn patch_keeps_token_and_validates_values() {
        let raw = r#"{"token":"secret-abc","lang":"zh","theme":"dark","refresh_ms":3000,"mic_auto":true}"#;
        let body = r#"{"lang":"en","theme":"light","refresh_ms":9999,"mic_auto":false,"blocks":["status"]}"#;
        let (next, summary) = patch(raw, body).unwrap();
        let cfg = json::parse(&next).unwrap();
        assert_eq!(cfg.get("token").and_then(|v| v.as_str()), Some("secret-abc"));
        assert_eq!(cfg.get("lang").and_then(|v| v.as_str()), Some("en"));
        assert_eq!(cfg.get("theme").and_then(|v| v.as_str()), Some("light"));
        assert_eq!(cfg.get("refresh_ms").and_then(|v| v.as_f64()), Some(3000.0));
        assert_eq!(cfg.get("mic_auto").and_then(|v| v.as_bool()), Some(false));
        assert!(summary.contains("\"lang\":\"en\""));
        assert!(!summary.contains("secret-abc"));
        assert!(patch(raw, r#"{"blocks":[]}"#).is_err());
    }
}
