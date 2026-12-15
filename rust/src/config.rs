//! 配置读取：token / 端口 / 路径 / 文案表。
//! 全部只读 dashboard/ 下的文件，绝不写——和 Python 版并行时互不干扰。
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

pub const DEFAULT_PORT: u16 = 18865;
pub const DEFAULT_CAM_PORT: u16 = 18868;
pub const DEFAULT_MIC_PORT: u16 = 18869;
// 仅作兜底；对外版本只认 rust/VERSION，见 version()。
pub const VERSION: &str = "r0.02";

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
    env_port("AGENTDASH_RUST_PORT", DEFAULT_PORT)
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
        repo.join("rust").join("VERSION"),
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
        if pb.is_file() {
            return pb;
        }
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

/// 读 apps.json 里的 lang（zh/en），默认 zh。
pub fn locale() -> String {
    let path = apps_path();
    match fs::read_to_string(&path) {
        Ok(s) => crate::json::get_string_field(&s, "lang").unwrap_or_else(|| "zh".into()),
        Err(_) => "zh".into(),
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
    dashboard_dir().parent().unwrap_or(Path::new(".")).join("logs").join("events.jsonl")
}

/// 候选主机表（一期简化：只回本机局域网 IP + 端口）。
pub fn hosts_csv() -> String {
    // 一期用 127.0.0.1 + 实际网卡 IP 的占位；完整 netinfo 采集后续搬。
    "127.0.0.1".into()
}
