//! 配置读取：token / 端口 / 路径 / 文案表。
//! 全部只读 dashboard/ 下的文件，绝不写——和 Python 版并行时互不干扰。
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

pub const DEFAULT_PORT: u16 = 18865;
pub const DISCOVER_PORT: u16 = 8866;
pub const ADDON_PORT: u16 = 8865;
pub const ADDON_DISCOVER_PORT: u16 = 8866;
pub const DEFAULT_CAM_PORT: u16 = 18868;
pub const DEFAULT_MIC_PORT: u16 = 18869;
// 仅作兜底；对外版本只认 VERSION / rust/VERSION，见 version()。
// addon/rustyfiles 分支独立版本线 0.1.0，绝不用日常 r0.xx 号。
pub const VERSION: &str = "0.1.0";

/// addon/rustyfiles 加载项构建：只含免费核心，配置与数据放版本目录之外。
pub fn is_addon() -> bool {
    cfg!(feature = "addon")
}

/// 加载项用户数据目录：%APPDATA%\AgentDashAddon（可用 AGENTDASH_ADDON_DATA_DIR 重定向）。
/// 更新时 RustyFiles 会删除旧版本目录，设置/token/授权/日志绝不能写进版本目录。
pub fn addon_data_dir() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_ADDON_DATA_DIR") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    if let Ok(p) = env::var("APPDATA") {
        if !p.trim().is_empty() {
            return PathBuf::from(p).join("AgentDashAddon");
        }
    }
    env::temp_dir().join("AgentDashAddon")
}

static RUNTIME_PORT: std::sync::OnceLock<u16> = std::sync::OnceLock::new();
pub fn set_runtime_port(p: u16) {
    let _ = RUNTIME_PORT.set(p);
}

/// dashboard 目录（Python 版的前端和资源都在这里）。
/// 优先环境变量，其次按 exe 位置找 ../dashboard，最后退回 cwd/dashboard。
pub fn dashboard_dir() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_DASHBOARD_DIR") {
        let pb = PathBuf::from(&p);
        if pb.join("index.html").exists() {
            return pb;
        }
    }
    // exe 在 rust/target/release/，仓库根要往上三级；但也兼容从 rust/ 或仓库根直接跑。
    let exe = env::current_exe().ok();
    if let Some(exe) = exe {
        let parent = exe.parent().unwrap_or(Path::new("."));
        let candidates = [
            parent.join("..").join("..").join("..").join("dashboard"), // target/release → 仓库根
            parent.join("..").join("dashboard"),                        // rust/ 下直接跑
            parent.join("dashboard"),                                   // 仓库根跑
            PathBuf::from("dashboard"),                                // cwd
        ];
        for cand in &candidates {
            if cand.join("index.html").exists() {
                return cand.clone();
            }
        }
    }
    PathBuf::from("dashboard")
}

/// 仓库根目录（dashboard 的上一级）。托盘图标、端口修复脚本都从这里取。
pub fn repo_root() -> PathBuf {
    dashboard_dir().parent().unwrap_or(Path::new(".")).to_path_buf()
}

/// Rust 版静态资源（文案表）目录。
pub fn assets_dir() -> PathBuf {
    let exe = env::current_exe().ok();
    if let Some(exe) = exe {
        let parent = exe.parent().unwrap_or(Path::new("."));
        let candidates = [
            parent.join("assets"),                                      // 和 exe 同目录
            parent.join("..").join("..").join("assets"),                // target/release → rust/
            parent.join("..").join("assets"),                           // rust/ 下直接跑
            PathBuf::from("assets"),                                   // cwd
        ];
        for cand in &candidates {
            if cand.join("ui_zh.json").exists() {
                return cand.clone();
            }
        }
    }
    PathBuf::from("assets")
}

fn env_port(name: &str, default: u16) -> u16 {
    if let Ok(v) = env::var(name) {
        if let Ok(p) = v.trim().parse::<u16>() {
            if p > 0 {
                return p;
            }
        }
    }
    default
}

/// Rust 版端口：默认 18865，可用 AGENTDASH_RUST_PORT 覆盖。
pub fn port() -> u16 {
    if is_addon() {
        if let Some(&p) = RUNTIME_PORT.get() {
            return p;
        }
        return env_port("AGENTDASH_RUST_PORT", ADDON_PORT);
    }
    env_port("AGENTDASH_RUST_PORT", DEFAULT_PORT)
}

/// UDP 发现端口：日常默认 8866；加载项默认 18966（可与本机日常版并行），均可环境变量覆盖。
pub fn discover_port() -> u16 {
    env_port("AGENTDASH_RUST_DISCOVER_PORT",
             if is_addon() { ADDON_DISCOVER_PORT } else { DISCOVER_PORT })
}

/// 桥服务端口：与 Python 8868/8869 错开，默认 18868/18869。
pub fn cam_port() -> u16 {
    env_port("AGENTDASH_RUST_CAM_PORT", DEFAULT_CAM_PORT)
}
pub fn mic_port() -> u16 {
    env_port("AGENTDASH_RUST_MIC_PORT", DEFAULT_MIC_PORT)
}

/// 对外版本只认 rust/VERSION，杜绝 r0.02 了 /api/ping 还写 r0.01 的漂移。
pub fn version() -> String {
    let dash = dashboard_dir();
    let repo = dash.parent().unwrap_or(Path::new("."));
    let candidates = [
        repo.join("rust").join("VERSION"), // 仓库内 rust/ 运行
        repo.join("VERSION"),              // 独立包：VERSION 在包根
        PathBuf::from("rust/VERSION"),
        PathBuf::from("VERSION"),
    ];
    for p in &candidates {
        if let Ok(s) = fs::read_to_string(p) {
            let v = s.trim();
            if !v.is_empty() {
                return v.to_string();
            }
        }
    }
    VERSION.to_string()
}

/// apps.json 路径。r0.04 写入接口可用 AGENTDASH_RUST_CONFIG_PATH 指到测试副本，
/// 闸门测试绝不碰生产 apps.json。
pub fn apps_path() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_RUST_CONFIG_PATH") {
        let pb = PathBuf::from(p);
        if pb.is_file() || is_addon() {
            return pb;
        }
    }
    if is_addon() {
        return addon_data_dir().join("apps.json");
    }
    dashboard_dir().join("apps.json")
}

/// 读 apps.json 里的 token。用极简字段查找，避免完整 JSON 依赖。
pub fn token() -> String {
    let path = apps_path();
    match fs::read_to_string(&path) {
        Ok(s) => crate::json::get_string_field(&s, "token").unwrap_or_default(),
        Err(_) => String::new(),
    }
}

/// 独立包首启：token 为空时生成一次并写回 apps.json。
/// 并行验证时 production apps.json 已有 token，这里只读不写，绝不覆盖。
pub fn ensure_token() -> String {
    let existing = token();
    if !existing.is_empty() {
        return existing;
    }
    let fresh = crate::pair_auth::new_nonce();
    let path = apps_path();
    let raw = fs::read_to_string(&path).unwrap_or_else(|_| "{}".to_string());
    let patched = crate::json::set_string_field(&raw, "token", &fresh);
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp = path.with_extension("token.tmp");
    if fs::write(&tmp, patched.as_bytes()).is_ok() && fs::rename(&tmp, &path).is_ok() {
        fresh
    } else {
        // 写盘失败也返回内存 token，本次进程还能配对；下次会重新生成。
        fresh
    }
}

/// r0.40：Windows 系统 UI 语言（LANGID）→ 默认界面语言。
/// 中文（primary 0x04，含简繁/港澳台）→ zh；其它（英文等）→ en。
pub fn lang_from_langid(langid: u16) -> &'static str {
    if (langid & 0x03ff) == 0x04 { "zh" } else { "en" }
}

/// r0.40：自动检测系统语言：系统英文→en，系统中文→zh。结果进程内缓存一次。
#[cfg(windows)]
pub fn system_lang() -> &'static str {
    static CACHE: std::sync::OnceLock<&'static str> = std::sync::OnceLock::new();
    *CACHE.get_or_init(|| {
        let id = unsafe { windows_sys::Win32::Globalization::GetUserDefaultUILanguage() };
        lang_from_langid(id)
    })
}

#[cfg(not(windows))]
pub fn system_lang() -> &'static str { "en" }

/// 读 apps.json 里的 lang（zh/en）；没设过（无此字段或空串）就按系统语言默认（r0.40）。
/// 用户在设置页或托盘手动切过语言后，apps.json 里会有显式 lang，优先尊重它。
pub fn locale() -> String {
    let path = apps_path();
    let explicit = fs::read_to_string(&path).ok()
        .and_then(|s| crate::json::get_string_field(&s, "lang"))
        .map(|s| s.trim().to_ascii_lowercase())
        .filter(|s| !s.is_empty());
    match explicit {
        Some(l) => l,
        None => system_lang().to_string(),
    }
}

/// 读 apps.json 里的 theme，默认 dark。
pub fn theme() -> String {
    let path = apps_path();
    match fs::read_to_string(&path) {
        Ok(s) => crate::json::get_string_field(&s, "theme").unwrap_or_else(|| "dark".into()),
        Err(_) => "dark".into(),
    }
}

/// 载入文案表（已导出的 ui_zh.json / ui_en.json 原文）。
pub fn ui_strings(loc: &str) -> String {
    let name = if loc.starts_with("en") { "ui_en.json" } else { "ui_zh.json" };
    fs::read_to_string(assets_dir().join(name)).unwrap_or_else(|_| "{}".into())
}

/// TTS 短句表（只按 kind 取，绝不念原始 text），与 dashboard/i18n.py 同步导出。
pub fn tts_strings(loc: &str) -> String {
    let name = if loc.starts_with("en") { "tts_en.json" } else { "tts_zh.json" };
    fs::read_to_string(assets_dir().join(name)).unwrap_or_else(|_| "{}".into())
}

/// 事件流文件。闸门可用 AGENTDASH_RUST_EVENTS_PATH 指到临时文件。
pub fn events_path() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_RUST_EVENTS_PATH") {
        return PathBuf::from(p);
    }
    logs_dir().join("events.jsonl")
}

/// 日志目录（对齐 Python 的 ROOT/logs）。闸门可用 AGENTDASH_RUST_LOGS_DIR 指到临时目录。
pub fn logs_dir() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_RUST_LOGS_DIR") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    if is_addon() {
        return addon_data_dir().join("logs");
    }
    dashboard_dir().parent().unwrap_or(Path::new(".")).join("logs")
}

/// 候选主机表（给手机连电脑用）：USB 网络共享排第一，WiFi 兜底，对齐 Python netinfo.hosts_csv()。
/// r0.17 修复：此前写死 "127.0.0.1" 占位，导致页面注入的 camHosts/micHost 全是假地址。
pub fn hosts_csv() -> String {
    crate::netinfo::info().hosts
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lang_from_langid_maps_zh_and_others() {
        // 中文：简体 0x0804、繁体 0x0404、香港 0x0C04 → zh
        assert_eq!(lang_from_langid(0x0804), "zh");
        assert_eq!(lang_from_langid(0x0404), "zh");
        assert_eq!(lang_from_langid(0x0C04), "zh");
        // 英文（美/英/澳）与其它语言（日/德）→ en
        assert_eq!(lang_from_langid(0x0409), "en");
        assert_eq!(lang_from_langid(0x0809), "en");
        assert_eq!(lang_from_langid(0x0411), "en");
        assert_eq!(lang_from_langid(0x0407), "en");
    }

    #[test]
    fn system_lang_is_zh_or_en() {
        let l = system_lang();
        assert!(l == "zh" || l == "en", "{}", l);
    }
}
