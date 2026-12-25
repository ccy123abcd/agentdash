//! r0.04：apps.json 配置写入（对齐 dashboard/server.py::apply_config）。
//! 只改白名单键，其余字段（尤其 token）原样保留；临时文件 + rename 原子落盘。
//! 可用 AGENTDASH_RUST_CONFIG_PATH 指向测试副本，闸门绝不碰生产配置。
//! r0.18：补齐 Python 的 apps 规范化校验 / block_sizes 形态表 / 全量 GET 字段。
use std::fs;
use std::io::Write;
use std::path::Path;
use std::sync::Mutex;

use crate::config;
use crate::json::{self, JVal};

/// r0.57：配置写入串行锁（/api/config 与 Dock 拖动排序写回共用，避免并发覆盖）。
static WRITE_LOCK: Mutex<()> = Mutex::new(());

pub const ALL_BLOCKS: &[&str] = &[
    "mem", "net", "top", "cpu", "gpu", "temp", "phone", "disk",
    "quad", "procs", "log", "hw", "quota",
];
/// r0.54：出厂默认看板排版（对齐用户本机最美观的排法）。
/// 仅决定首次安装、apps.json 未显式配 blocks 时显示哪些块与顺序；
/// ALL_BLOCKS 仍是设置页可勾选的全量清单，用户可自行加回 temp/phone/disk/hw/quota。
pub const DEFAULT_BLOCKS: &[&str] = &[
    "mem", "net", "top", "cpu", "gpu", "quad", "procs", "log",
];
pub const DEFAULT_DIAG_ENDPOINT: &str = "https://aivaultpro.com/api/agentdash/diag";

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

/// r0.43：内存设置数值字段统一 clamp，避免托盘/设置页写出越界阈值。
fn num_field(body: &JVal, key: &str, cfg: &mut JVal, min: u32, max: u32) {
    if let Some(v) = body.get(key).and_then(|x| x.as_f64()) {
        let n = (v.round() as u32).clamp(min, max);
        cfg.set(key, JVal::Num(n as f64));
    }
}

/// r0.57：浮点配置字段（Dock 放大倍率）统一保留两位小数并 clamp。
fn float_field(body: &JVal, key: &str, cfg: &mut JVal, min: f64, max: f64) {
    if let Some(v) = body.get(key).and_then(|x| x.as_f64()) {
        let n = ((v * 100.0).round() / 100.0).clamp(min, max);
        cfg.set(key, JVal::Num(n));
    }
}

fn cfg_float(cfg: &JVal, key: &str, default: f64, min: f64, max: f64) -> f64 {
    let v = cfg.get(key).and_then(|x| x.as_f64()).unwrap_or(default);
    ((v * 100.0).round() / 100.0).clamp(min, max)
}

/// r0.57：Dock 与桌面窗口预热配置（与 summary_of / patch 保持同一套默认值与范围）。
#[derive(Clone, Debug, PartialEq)]
pub struct DockSettings {
    pub enabled: bool,
    pub size: u32,
    pub magnify: bool,
    pub magnify_scale: f64,
    pub autohide: bool,
    pub prewarm: bool,
}

impl Default for DockSettings {
    fn default() -> Self {
        DockSettings {
            enabled: false,
            size: 56,
            magnify: true,
            magnify_scale: 1.35,
            autohide: false,
            prewarm: true,
        }
    }
}

pub fn dock_settings_from(cfg: &JVal) -> DockSettings {
    DockSettings {
        enabled: matches!(cfg.get("dock_enabled"), Some(JVal::Bool(true))),
        size: match cfg_num(cfg, "dock_size", 56, 36, 96) {
            JVal::Num(n) => n as u32,
            _ => 56,
        },
        magnify: !matches!(cfg.get("dock_magnify"), Some(JVal::Bool(false))),
        magnify_scale: cfg_float(cfg, "dock_magnify_scale", 1.35, 1.2, 1.6),
        autohide: matches!(cfg.get("dock_autohide"), Some(JVal::Bool(true))),
        prewarm: !matches!(cfg.get("desktop_prewarm"), Some(JVal::Bool(false))),
    }
}

/// 读取当前 apps.json 的 Dock 设置；文件缺失/损坏回落到默认值（Dock 默认关闭）。
pub fn dock_settings() -> DockSettings {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    match json::parse(&raw) {
        Some(cfg) => dock_settings_from(&cfg),
        None => DockSettings::default(),
    }
}

pub fn prewarm_enabled() -> bool {
    dock_settings().prewarm
}

fn cfg_num(cfg: &JVal, key: &str, default: u32, min: u32, max: u32) -> JVal {
    let n = cfg.get(key).and_then(|v| v.as_f64()).unwrap_or(default as f64);
    JVal::Num((n.round() as u32).clamp(min, max) as f64)
}

/// 全新安装兜底文件夹：%USERPROFILE%\Desktop\杂\A（对齐 Python expanduser("~")/Desktop/杂/A）。
pub fn default_folder() -> String {
    let home = std::env::var("USERPROFILE").unwrap_or_default();
    if home.is_empty() {
        return "Desktop\\杂\\A".into();
    }
    format!("{}\\Desktop\\杂\\A", home.trim_end_matches(['\\', '/']))
}

fn allowed_shapes(k: &str) -> &'static [(i64, i64)] {
    match k {
        "mem" | "net" | "temp" | "phone" | "disk" => &[(1, 1), (2, 1), (2, 2)],
        "cpu" | "gpu" => &[(1, 1), (2, 1)],
        "quad" | "procs" | "top" | "hw" | "quota" => &[(2, 2)],
        "log" => &[(2, 2), (6, 2)],
        _ => &[],
    }
}

fn default_size(k: &str) -> (i64, i64) {
    match k {
        "temp" | "phone" | "disk" => (1, 1),
        "quad" | "procs" | "top" | "log" | "hw" | "quota" => (2, 2),
        _ => (2, 1),
    }
}

/// 只认形态表里的 [列,行]；老配置残留的 1×6 / 1×4 之类直接判无效。
fn valid_size(k: &str, v: &JVal) -> Option<(i64, i64)> {
    if !ALL_BLOCKS.contains(&k) {
        return None;
    }
    let xs = match v {
        JVal::Arr(xs) if xs.len() == 2 => xs,
        _ => return None,
    };
    let c = xs[0].as_f64()? as i64;
    let r = xs[1].as_f64()? as i64;
    let pair = (c.clamp(1, 6), r.clamp(1, 3));
    if allowed_shapes(k).contains(&pair) { Some(pair) } else { None }
}

fn block_sizes_val(cfg: &JVal) -> JVal {
    let mut out: Vec<(String, JVal)> = Vec::new();
    for k in ALL_BLOCKS {
        let pair = cfg.get("block_sizes")
            .and_then(|m| m.get(k))
            .and_then(|v| valid_size(k, v))
            .unwrap_or_else(|| default_size(k));
        out.push((k.to_string(), JVal::Arr(vec![
            JVal::Num(pair.0 as f64), JVal::Num(pair.1 as f64)])));
    }
    JVal::Obj(out)
}

fn api_keys_configured(cfg: &JVal) -> JVal {
    let keys = cfg.get("api_keys");
    let has = |p: &str| keys
        .and_then(|o| o.get(p))
        .and_then(|v| v.as_str())
        .map(|s| !s.trim().is_empty())
        .unwrap_or(false);
    JVal::Obj(vec![
        ("deepseek".into(), JVal::Bool(has("deepseek"))),
        ("openrouter".into(), JVal::Bool(has("openrouter"))),
    ])
}

fn slug_id(name: &str) -> String {
    let lower = name.to_lowercase();
    let mut out = String::new();
    let mut dash = false;
    for ch in lower.chars() {
        if ch.is_ascii_lowercase() || ch.is_ascii_digit() {
            out.push(ch);
            dash = false;
        } else if !dash && !out.is_empty() {
            out.push('-');
            dash = true;
        }
    }
    out.trim_matches('-').to_string()
}

fn basename(target: &str) -> &str {
    target.rsplit(['/', '\\']).next().unwrap_or(target)
}

fn stem(name: &str) -> &str {
    match name.rfind('.') {
        Some(i) if i > 0 => &name[..i],
        _ => name,
    }
}

/// 对齐 Python _norm_app：类型/目标文件校验 + 名称与 id 规范化。
fn norm_app(a: &JVal, idx: usize) -> Result<JVal, String> {
    let typ = a.get("type").and_then(as_str).unwrap_or_default().trim().to_string();
    let target = a.get("target").and_then(as_str).unwrap_or_default()
        .replace('\\', "/").trim().to_string();
    if !matches!(typ.as_str(), "exe" | "lnk" | "url") {
        return Err("类型不对".into());
    }
    if typ == "exe" || typ == "lnk" {
        let win = target.replace('/', "\\");
        if win.is_empty() || !Path::new(&win).is_file() {
            return Err(format!("文件不存在：{}", target));
        }
    }
    let base_raw = stem(basename(&target));
    let base = if base_raw.to_ascii_lowercase().ends_with(".exe") {
        &base_raw[..base_raw.len() - 4]
    } else {
        base_raw
    };
    let raw_name = a.get("name").and_then(as_str).unwrap_or_default();
    let raw_name = raw_name.trim();
    let name_src = if !raw_name.is_empty() {
        raw_name.to_string()
    } else if !base.is_empty() {
        base.to_string()
    } else {
        "应用".to_string()
    };
    let name: String = name_src.chars().take(20).collect();
    let aid_in = a.get("id").and_then(as_str).unwrap_or_default().trim().to_string();
    let aid = if !aid_in.is_empty() {
        aid_in
    } else {
        let s = slug_id(&name);
        if s.is_empty() { format!("app{}", idx) } else { s }
    };
    let mut fields: Vec<(String, JVal)> = vec![
        ("id".into(), JVal::Str(aid)),
        ("name".into(), JVal::Str(name)),
        ("type".into(), JVal::Str(typ.clone())),
        ("target".into(), JVal::Str(target)),
    ];
    if let Some(icon) = a.get("icon").and_then(as_str) {
        if !icon.is_empty() {
            fields.push(("icon".into(), JVal::Str(icon)));
        }
    }
    if typ == "exe" {
        if let Some(proc) = a.get("proc").and_then(as_str) {
            if !proc.is_empty() {
                fields.push(("proc".into(), JVal::Str(proc)));
            }
        }
    }
    Ok(JVal::Obj(fields))
}

/// 把请求体补丁打到 apps.json 文本上。返回 (新文本, 回包摘要, 是否改了 api_keys)。
pub fn patch(raw: &str, body_text: &str) -> Result<(String, String, bool), String> {
    let mut cfg = json::parse(raw).ok_or_else(|| "apps.json 解析失败".to_string())?;
    let body = json::parse(body_text).ok_or_else(|| "bad request".to_string())?;
    if !matches!(cfg, JVal::Obj(_)) || !matches!(body, JVal::Obj(_)) {
        return Err("bad request".into());
    }
    // Python CONFIG 在加载时 setdefault 了这三项，save_config 会把默认值一起写盘。
    if cfg.get("auto_update").is_none() {
        cfg.set("auto_update", JVal::Bool(false));
    }
    if cfg.get("update_mode").is_none() {
        let legacy = matches!(cfg.get("auto_update"), Some(JVal::Bool(true)));
        cfg.set("update_mode", JVal::Str(if legacy { "download" } else { "manual" }.into()));
    }
    if cfg.get("diag_enabled").is_none() {
        cfg.set("diag_enabled", JVal::Bool(false));
    }
    if cfg.get("diag_endpoint").is_none() {
        cfg.set("diag_endpoint", JVal::Str(DEFAULT_DIAG_ENDPOINT.into()));
    }
    let mut keys_changed = false;

    if let Some(v) = body.get("blocks") {
        let xs = match v {
            JVal::Arr(xs) => xs,
            _ => return Err("至少要留一个模块".into()),
        };
        let kept: Vec<JVal> = xs.iter()
            .filter_map(|x| x.as_str())
            .filter(|s| ALL_BLOCKS.contains(s))
            .map(|s| JVal::Str(s.to_string()))
            .collect();
        if kept.is_empty() {
            return Err("至少要留一个模块".into());
        }
        cfg.set("blocks", JVal::Arr(kept));
    }
    if let Some(JVal::Arr(xs)) = body.get("apps") {
        let mut apps: Vec<JVal> = Vec::new();
        let mut seen: Vec<String> = Vec::new();
        for (i, a) in xs.iter().enumerate() {
            let mut item = norm_app(a, i)?;
            let mut id = item.get("id").and_then(as_str).unwrap_or_default();
            while seen.contains(&id) {
                id.push_str("-2");
            }
            seen.push(id.clone());
            item.set("id", JVal::Str(id));
            apps.push(item);
        }
        cfg.set("apps", JVal::Arr(apps));
    }
    if let Some(JVal::Obj(sizes)) = body.get("block_sizes") {
        let mut out: Vec<(String, JVal)> = Vec::new();
        for (k, v) in sizes {
            if let Some(pair) = valid_size(k, v) {
                out.push((k.clone(), JVal::Arr(vec![
                    JVal::Num(pair.0 as f64), JVal::Num(pair.1 as f64)])));
            }
        }
        if !out.is_empty() {
            cfg.set("block_sizes", JVal::Obj(out));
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
        keys_changed = true;
    }

    // 简单标量。
    if let Some(v) = body.get("folder").and_then(as_str) {
        let f = v.trim().replace('/', "\\");
        if !f.is_empty() {
            if !Path::new(&f).is_dir() {
                return Err("文件夹不存在".into());
            }
            cfg.set("folder", JVal::Str(f));
        }
    }
    if let Some(v) = body.get("usb_tether") {
        let s = v.as_str().unwrap_or("");
        let val = if matches!(s, "auto" | "always" | "never") { s } else { "auto" };
        cfg.set("usb_tether", JVal::Str(val.into()));
    }
    if let Some(v) = body.get("diag_endpoint").and_then(as_str) {
        let ep = v.trim();
        if ep.starts_with("https://") {
            cfg.set("diag_endpoint", JVal::Str(ep.chars().take(300).collect()));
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
    for key in ["haptic", "mic_auto", "keep_screen", "auto_update", "diag_enabled",
        "mem_auto", "mem_cpu_idle", "mem_clear_clipboard",
        "dock_enabled", "dock_magnify", "dock_autohide", "desktop_prewarm"] {
        bool_field(&body, key, &mut cfg);
    }
    // r0.49：三档更新方式 manual / download / full；同步旧 auto_update 布尔键。
    if let Some(v) = body.get("update_mode").and_then(as_str) {
        let m = if matches!(v.as_str(), "manual" | "download" | "full") { v } else { "manual".to_string() };
        let non_manual = m != "manual";
        cfg.set("update_mode", JVal::Str(m));
        cfg.set("auto_update", JVal::Bool(non_manual));
    } else if body.get("auto_update").is_some() {
        let on = matches!(cfg.get("auto_update"), Some(JVal::Bool(true)));
        cfg.set("update_mode", JVal::Str(if on { "download" } else { "manual" }.into()));
    }
    // r0.43：内存自动清理阈值 / 最小释放量，默认 20% / 100MB，范围写死在后端。
    num_field(&body, "mem_threshold", &mut cfg, 5, 80);
    num_field(&body, "mem_min_release_mb", &mut cfg, 0, 4096);
    // r0.57：Dock 栏配置（图标大小 36~96，悬停放大倍率 1.2~1.6）。
    num_field(&body, "dock_size", &mut cfg, 36, 96);
    float_field(&body, "dock_magnify_scale", &mut cfg, 1.2, 1.6);

    let text = cfg.to_compact();
    let summary = summary_of(&cfg);
    Ok((text, summary, keys_changed))
}

fn pick(cfg: &JVal, key: &str, default: JVal) -> JVal {
    cfg.get(key).cloned().unwrap_or(default)
}

/// POST /api/config 的回包（对齐 Python apply_config 后返回的字段集合，另补全配置页要的字段）。
pub fn summary_of(cfg: &JVal) -> String {
    // r0.40：apps.json 里没显式 lang 时，回包默认跟随系统语言（与 config::locale() 一致）。
    let lang = norm_locale(&pick(cfg, "lang", JVal::Str(crate::config::locale()))
        .as_str().unwrap_or("zh"));
    let folder = cfg.get("folder").and_then(as_str).filter(|s| !s.trim().is_empty())
        .unwrap_or_else(default_folder);
    let saved_blocks: Vec<String> = cfg.get("blocks")
        .and_then(|v| match v { JVal::Arr(xs) => Some(xs.iter().filter_map(|x| x.as_str())
            .filter(|s| ALL_BLOCKS.contains(s)).map(|s| s.to_string()).collect()), _ => None })
        .unwrap_or_default();
    let blocks: Vec<JVal> = if saved_blocks.is_empty() {
        DEFAULT_BLOCKS.iter().map(|s| JVal::Str(s.to_string())).collect()
    } else {
        saved_blocks.iter().map(|s| JVal::Str(s.clone())).collect()
    };
    let usb_tether = match pick(cfg, "usb_tether", JVal::Str("auto".into())).as_str() {
        Some(s) if matches!(s, "auto" | "always" | "never") => s.to_string(),
        _ => "auto".to_string(),
    };
    let font_scale = match pick(cfg, "font_scale", JVal::Str("normal".into())).as_str() {
        Some(s) if matches!(s, "small" | "normal" | "large") => s.to_string(),
        _ => "normal".to_string(),
    };
    let theme = if pick(cfg, "theme", JVal::Str("dark".into())).as_str()
        .map(|s| s.eq_ignore_ascii_case("light")).unwrap_or(false) { "light" } else { "dark" };
    let refresh = pick(cfg, "refresh_ms", JVal::Num(3000.0)).as_f64().unwrap_or(3000.0) as i64;
    let refresh = if matches!(refresh, 1500 | 3000 | 5000) { refresh } else { 3000 };
    let diag_ep = cfg.get("diag_endpoint").and_then(as_str)
        .unwrap_or_else(|| DEFAULT_DIAG_ENDPOINT.to_string());
    let update_mode = match cfg.get("update_mode").and_then(as_str) {
        Some(s) if matches!(s.as_str(), "manual" | "download" | "full") => s,
        _ => if matches!(cfg.get("auto_update"), Some(JVal::Bool(true))) {
            "download".to_string()
        } else {
            "manual".to_string()
        },
    };
    let msg = if lang == "en" { "Saved" } else { "已保存" };
    let items = vec![
        ("ok".to_string(), JVal::Bool(true)),
        ("msg".to_string(), JVal::Str(msg.to_string())),
        ("folder".to_string(), JVal::Str(folder)),
        ("blocks".to_string(), JVal::Arr(blocks)),
        ("all_blocks".to_string(), JVal::Arr(ALL_BLOCKS.iter()
            .map(|s| JVal::Str(s.to_string())).collect())),
        ("block_sizes".to_string(), block_sizes_val(cfg)),
        ("default_folder".to_string(), JVal::Str(default_folder())),
        ("apps".to_string(), pick(cfg, "apps", JVal::Arr(Vec::new()))),
        ("haptic".to_string(), pick(cfg, "haptic", JVal::Bool(true))),
        ("mic_auto".to_string(), pick(cfg, "mic_auto", JVal::Bool(true))),
        ("keep_screen".to_string(), pick(cfg, "keep_screen", JVal::Bool(true))),
        ("auto_update".to_string(), pick(cfg, "auto_update", JVal::Bool(false))),
        ("update_mode".to_string(), JVal::Str(update_mode)),
        ("mem_auto".to_string(), pick(cfg, "mem_auto", JVal::Bool(false))),
        ("mem_threshold".to_string(), cfg_num(cfg, "mem_threshold", 20, 5, 80)),
        ("mem_min_release_mb".to_string(), cfg_num(cfg, "mem_min_release_mb", 100, 0, 4096)),
        ("mem_cpu_idle".to_string(), pick(cfg, "mem_cpu_idle", JVal::Bool(true))),
        ("mem_clear_clipboard".to_string(), pick(cfg, "mem_clear_clipboard", JVal::Bool(false))),
        ("diag_enabled".to_string(), pick(cfg, "diag_enabled", JVal::Bool(false))),
        ("usb_tether".to_string(), JVal::Str(usb_tether)),
        ("font_scale".to_string(), JVal::Str(font_scale)),
        ("api_keys_configured".to_string(), api_keys_configured(cfg)),
        ("diag_endpoint".to_string(), JVal::Str(diag_ep)),
        ("lang".to_string(), JVal::Str(lang)),
        ("theme".to_string(), JVal::Str(theme.to_string())),
        ("refresh_ms".to_string(), JVal::Num(refresh as f64)),
        // r0.57：Dock 栏与桌面窗口预热
        ("dock_enabled".to_string(), pick(cfg, "dock_enabled", JVal::Bool(false))),
        ("dock_size".to_string(), cfg_num(cfg, "dock_size", 56, 36, 96)),
        ("dock_magnify".to_string(), pick(cfg, "dock_magnify", JVal::Bool(true))),
        ("dock_magnify_scale".to_string(), JVal::Num(cfg_float(cfg, "dock_magnify_scale", 1.35, 1.2, 1.6))),
        ("dock_autohide".to_string(), pick(cfg, "dock_autohide", JVal::Bool(false))),
        ("desktop_prewarm".to_string(), pick(cfg, "desktop_prewarm", JVal::Bool(true))),
    ];
    JVal::Obj(items).to_compact()
}

/// r0.57：只重排 apps 数组顺序（Dock 拖动排序），保留 folder / blocks / token 等其它字段。
fn reorder_apps_text(raw: &str, order: &[String]) -> Result<String, String> {
    let mut cfg = json::parse(raw).ok_or_else(|| "apps.json 解析失败".to_string())?;
    if !matches!(cfg, JVal::Obj(_)) {
        return Err("apps.json 解析失败".into());
    }
    let cur = match cfg.get("apps") {
        Some(JVal::Arr(xs)) => xs.clone(),
        _ => Vec::new(),
    };
    let mut by_id: Vec<(String, JVal)> = cur.into_iter().map(|a| {
        let id = a.get("id").and_then(as_str).unwrap_or_default();
        (id, a)
    }).collect();
    let mut out: Vec<JVal> = Vec::new();
    for id in order {
        if let Some(pos) = by_id.iter().position(|(k, _)| k == id) {
            out.push(by_id.remove(pos).1);
        }
    }
    for (_, a) in by_id {
        out.push(a);
    }
    cfg.set("apps", JVal::Arr(out));
    Ok(cfg.to_compact())
}

/// r0.57：Dock 拖动排序落盘（原子写 + 写锁，与 /api/config 互斥）。
pub fn reorder_apps(order: &[String]) -> Result<(), String> {
    let _g = WRITE_LOCK.lock().unwrap();
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).map_err(|e| format!("读取配置失败: {}", e))?;
    let next = reorder_apps_text(&raw, order)?;
    let tmp = path.with_extension("json.rust.tmp");
    let mut f = fs::File::create(&tmp).map_err(|e| format!("写临时文件失败: {}", e))?;
    f.write_all(next.as_bytes()).map_err(|e| format!("写配置失败: {}", e))?;
    f.sync_all().map_err(|e| format!("刷盘失败: {}", e))?;
    drop(f);
    fs::rename(&tmp, &path).map_err(|e| format!("替换配置失败: {}", e))?;
    Ok(())
}

/// 真正落盘；失败返回错误文本，绝不留半个 apps.json。
pub fn apply(body_text: &str) -> Result<String, String> {
    let _g = WRITE_LOCK.lock().unwrap();
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).map_err(|e| format!("读取配置失败: {}", e))?;
    let (next, summary, keys_changed) = patch(&raw, body_text)?;
    let tmp = path.with_extension("json.rust.tmp");
    let mut f = fs::File::create(&tmp).map_err(|e| format!("写临时文件失败: {}", e))?;
    f.write_all(next.as_bytes()).map_err(|e| format!("写配置失败: {}", e))?;
    f.sync_all().map_err(|e| format!("刷盘失败: {}", e))?;
    drop(f);
    fs::rename(&tmp, &path).map_err(|e| format!("替换配置失败: {}", e))?;
    if keys_changed {
        // 写盘之后再后台重查额度（与 Python _refresh_quota_async 一致）。
        crate::quota::refresh_async();
    }
    Ok(summary)
}

pub fn get_config_json() -> String {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    match json::parse(&raw) {
        Some(cfg) => summary_of(&cfg),
        None => summary_of(&JVal::Obj(Vec::new())),
    }
}

/// 老调用点兼容：GET /api/config 现在返回全量配置（r0.18）。
pub fn get_summary() -> String {
    get_config_json()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn patch_keeps_token_and_validates_values() {
        let raw = r#"{"token":"secret-abc","lang":"zh","theme":"dark","refresh_ms":3000,"mic_auto":true}"#;
        let body = r#"{"lang":"en","theme":"light","refresh_ms":9999,"mic_auto":false,"blocks":["status","mem"]}"#;
        let (next, summary, changed) = patch(raw, body).unwrap();
        let cfg = json::parse(&next).unwrap();
        assert_eq!(cfg.get("token").and_then(|v| v.as_str()), Some("secret-abc"));
        assert_eq!(cfg.get("lang").and_then(|v| v.as_str()), Some("en"));
        assert_eq!(cfg.get("theme").and_then(|v| v.as_str()), Some("light"));
        assert_eq!(cfg.get("refresh_ms").and_then(|v| v.as_f64()), Some(3000.0));
        assert_eq!(cfg.get("mic_auto").and_then(|v| v.as_bool()), Some(false));
        assert!(summary.contains("\"lang\":\"en\""));
        assert!(!summary.contains("secret-abc"));
        assert!(!changed);
        assert!(patch(raw, r#"{"blocks":[]}"#).is_err());
    }

    #[test]
    fn norm_app_rejects_bad_type_and_missing_file() {
        let a = json::parse(r#"{"name":"x","type":"bad","target":"https://x"}"#).unwrap();
        assert!(norm_app(&a, 0).is_err());
        let a = json::parse(r#"{"name":"x","type":"exe","target":"Z:/no/such.exe"}"#).unwrap();
        assert!(norm_app(&a, 0).is_err());
        let a = json::parse(r#"{"name":"YouTube","type":"url","target":"https://www.youtube.com/"}"#).unwrap();
        let got = norm_app(&a, 0).unwrap();
        assert_eq!(got.get("id").and_then(|v| v.as_str()), Some("youtube"));
        assert_eq!(got.get("name").and_then(|v| v.as_str()), Some("YouTube"));
    }

    #[test]
    fn block_sizes_keep_only_allowed_shapes() {
        let raw = r#"{"token":"t"}"#;
        let body = r#"{"block_sizes":{"cpu":[6,2],"log":[6,2],"mem":[2,2],"bogus":[1,1]}}"#;
        let (next, summary, _) = patch(raw, body).unwrap();
        let cfg = json::parse(&next).unwrap();
        let bs = cfg.get("block_sizes").unwrap();
        assert!(bs.get("cpu").is_none());
        assert_eq!(bs.get("log").and_then(|v| match v {
            JVal::Arr(xs) => xs[0].as_f64(), _ => None }), Some(6.0));
        assert_eq!(bs.get("mem").and_then(|v| match v {
            JVal::Arr(xs) => xs[1].as_f64(), _ => None }), Some(2.0));
        // 默认补全 + 摘要带全部键
        assert!(summary.contains("\"quota\":[2,2]") && summary.contains("\"all_blocks\""));
        let parsed = json::parse(&summary).unwrap();
        assert_eq!(parsed.get("default_folder").and_then(|v| v.as_str()).is_some(), true);
        assert_eq!(parsed.get("api_keys_configured").and_then(|v| v.get("deepseek"))
            .and_then(|v| v.as_bool()), Some(false));
    }

    #[test]
    fn default_blocks_match_user_layout_when_unset() {
        // r0.54：出厂默认看板排版 = 用户本机最美观的 8 块，ALL_BLOCKS 仍保留全量可选项
        let summary = summary_of(&json::parse(r#"{"token":"t"}"#).unwrap());
        let parsed = json::parse(&summary).unwrap();
        let blocks: Vec<String> = match parsed.get("blocks") {
            Some(JVal::Arr(xs)) => xs.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect(),
            _ => Vec::new(),
        };
        assert_eq!(blocks, vec!["mem", "net", "top", "cpu", "gpu", "quad", "procs", "log"]);
        let all: Vec<String> = match parsed.get("all_blocks") {
            Some(JVal::Arr(xs)) => xs.iter().filter_map(|x| x.as_str().map(|s| s.to_string())).collect(),
            _ => Vec::new(),
        };
        assert!(all.contains(&"temp".to_string()) && all.contains(&"quota".to_string()));
    }

    #[test]
    fn update_mode_clamped_and_syncs_legacy_bool() {
        let raw = r#"{"token":"t"}"#;
        for (body, want, legacy) in [
            (r#"{"update_mode":"manual"}"#, "manual", false),
            (r#"{"update_mode":"download"}"#, "download", true),
            (r#"{"update_mode":"full"}"#, "full", true),
            (r#"{"update_mode":"bogus"}"#, "manual", false),
            (r#"{"auto_update":true}"#, "download", true),
            (r#"{"auto_update":false}"#, "manual", false),
        ] {
            let (next, summary, _) = patch(raw, body).unwrap();
            let cfg = json::parse(&next).unwrap();
            assert_eq!(cfg.get("update_mode").and_then(|v| v.as_str()), Some(want), "body={}", body);
            assert_eq!(cfg.get("auto_update").and_then(|v| v.as_bool()), Some(legacy), "body={}", body);
            let parsed = json::parse(&summary).unwrap();
            assert_eq!(parsed.get("update_mode").and_then(|v| v.as_str()), Some(want), "body={}", body);
        }
        // 旧配置只有 auto_update=true：读摘要按 download 返回，patch 时补 update_mode。
        let raw_old = r#"{"token":"t","auto_update":true}"#;
        let (next, summary, _) = patch(raw_old, r#"{"haptic":true}"#).unwrap();
        let cfg = json::parse(&next).unwrap();
        assert_eq!(cfg.get("update_mode").and_then(|v| v.as_str()), Some("download"));
        let parsed = json::parse(&summary).unwrap();
        assert_eq!(parsed.get("update_mode").and_then(|v| v.as_str()), Some("download"));
    }

    #[test]
    fn dock_fields_defaults_and_clamp() {
        // r0.57：默认值 + 范围夹紧
        let raw = r#"{"token":"t"}"#;
        let summary = summary_of(&json::parse(raw).unwrap());
        let p = json::parse(&summary).unwrap();
        assert_eq!(p.get("dock_enabled").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(p.get("dock_size").and_then(|v| v.as_f64()), Some(56.0));
        assert_eq!(p.get("dock_magnify").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(p.get("dock_magnify_scale").and_then(|v| v.as_f64()), Some(1.35));
        assert_eq!(p.get("dock_autohide").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(p.get("desktop_prewarm").and_then(|v| v.as_bool()), Some(true));
        let d = dock_settings_from(&json::parse(raw).unwrap());
        assert_eq!(d, DockSettings::default());

        let (next, summary, _) = patch(raw, r#"{"dock_enabled":true,"dock_size":999,"dock_magnify":false,"dock_magnify_scale":9.9,"dock_autohide":true,"desktop_prewarm":false}"#).unwrap();
        let cfg = json::parse(&next).unwrap();
        assert_eq!(cfg.get("dock_enabled").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(cfg.get("dock_size").and_then(|v| v.as_f64()), Some(96.0));
        assert_eq!(cfg.get("dock_magnify").and_then(|v| v.as_bool()), Some(false));
        assert_eq!(cfg.get("dock_magnify_scale").and_then(|v| v.as_f64()), Some(1.6));
        assert_eq!(cfg.get("dock_autohide").and_then(|v| v.as_bool()), Some(true));
        assert_eq!(cfg.get("desktop_prewarm").and_then(|v| v.as_bool()), Some(false));
        let p = json::parse(&summary).unwrap();
        assert_eq!(p.get("dock_size").and_then(|v| v.as_f64()), Some(96.0));
        assert_eq!(p.get("dock_magnify_scale").and_then(|v| v.as_f64()), Some(1.6));

        let (next, _, _) = patch(raw, r#"{"dock_size":1,"dock_magnify_scale":0.1}"#).unwrap();
        let cfg = json::parse(&next).unwrap();
        assert_eq!(cfg.get("dock_size").and_then(|v| v.as_f64()), Some(36.0));
        assert_eq!(cfg.get("dock_magnify_scale").and_then(|v| v.as_f64()), Some(1.2));
    }

    #[test]
    fn reorder_apps_keeps_other_fields_and_app_payload() {
        let raw = r#"{"token":"secret","folder":"D:/Desktop/杂/A","blocks":["mem"],"apps":[{"id":"a","name":"A","type":"url","target":"https://a/"},{"id":"b","name":"B","type":"url","target":"https://b/"},{"id":"c","name":"C","type":"url","target":"https://c/"}]}"#;
        let order = vec!["c".to_string(), "a".to_string(), "b".to_string()];
        let next = reorder_apps_text(raw, &order).unwrap();
        let cfg = json::parse(&next).unwrap();
        assert_eq!(cfg.get("token").and_then(|v| v.as_str()), Some("secret"));
        assert_eq!(cfg.get("folder").and_then(|v| v.as_str()), Some("D:/Desktop/杂/A"));
        let ids: Vec<String> = match cfg.get("apps") {
            Some(JVal::Arr(xs)) => xs.iter().filter_map(|a| a.get("id").and_then(as_str)).collect(),
            _ => Vec::new(),
        };
        assert_eq!(ids, vec!["c", "a", "b"]);
        // 未知 id 忽略、缺失的 app 追加在末尾
        let next2 = reorder_apps_text(raw, &["zzz".to_string(), "b".to_string()]).unwrap();
        let cfg2 = json::parse(&next2).unwrap();
        let ids2: Vec<String> = match cfg2.get("apps") {
            Some(JVal::Arr(xs)) => xs.iter().filter_map(|a| a.get("id").and_then(as_str)).collect(),
            _ => Vec::new(),
        };
        assert_eq!(ids2, vec!["b", "a", "c"]);
        // 坏 JSON 报错，不产生新文本
        assert!(reorder_apps_text("{bad", &order).is_err());
    }
}
