//! r0.18：站内更新检查 / 校验下载 / 独立 worker 安装（对齐 Python updater.py）。
//! 不静默升级：只有用户点「检查」才联网，点「下载/安装」才落盘/切目录。
//! 清单 URL 是代码常量，不接受请求参数；下载链接只认白名单 HTTPS 域名。
use std::fs;
use std::path::PathBuf;
use std::process::Command;
use std::sync::{Mutex, OnceLock};
use std::time::{SystemTime, UNIX_EPOCH};

use sha2::{Digest, Sha256};

use crate::config;
use crate::http_client;
use crate::json::{self, JVal};

const MANIFEST_URL: &str = "https://aivaultpro.com/downloads/latest.json";
/// r0.30：Rust 独立线专用清单（Morty 服务端发布）。优先读它；没有再退回主清单，
/// 主清单是 v*（Python 线）时明确报「暂无法检查更新」，绝不误报已是最新。
const RUST_MANIFEST_URL: &str = "https://aivaultpro.com/downloads/latest-rust.json";
const DEFAULT_PAGE: &str = "https://aivaultpro.com/agentdash.html";
const UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";
const TIMEOUT: u64 = 12;
const MAX_BYTES: usize = 8192;

static STATE_LOCK: Mutex<()> = Mutex::new(());
static BUSY: OnceLock<Mutex<bool>> = OnceLock::new();

fn busy() -> &'static Mutex<bool> {
    BUSY.get_or_init(|| Mutex::new(false))
}

fn now() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs()).unwrap_or(0)
}

fn update_dir() -> PathBuf {
    // Python 把状态放安装目录父级，换目录后仍保留；Rust 照做。
    let root = config::repo_root();
    root.parent().unwrap_or(&root).join("AgentDash-Updates")
}

fn state_path() -> PathBuf {
    if let Ok(p) = std::env::var("AGENTDASH_RUST_UPDATE_STATE") {
        if !p.trim().is_empty() { return PathBuf::from(p.trim()); }
    }
    update_dir().join("state.json")
}

fn default_state() -> JVal {
    JVal::Obj(vec![
        ("status".into(), JVal::Str("idle".into())),
        ("current".into(), JVal::Str(config::version())),
        ("latest".into(), JVal::Str("".into())),
        ("percent".into(), JVal::Num(0.0)),
        ("file".into(), JVal::Str("".into())),
        ("downloaded".into(), JVal::Num(0.0)),
        ("size".into(), JVal::Num(0.0)),
        ("error".into(), JVal::Str("".into())),
        ("checked_at".into(), JVal::Num(0.0)),
        ("ts".into(), JVal::Num(0.0)),
        ("manifest".into(), JVal::Null),
    ])
}

fn load_state() -> JVal {
    let mut s = default_state();
    let cur = config::version();
    if let Ok(raw) = fs::read_to_string(state_path()) {
        if let Some(JVal::Obj(items)) = json::parse(&raw) {
            // r0.56：升级/降级/换目录后，state.json 里的 current 还是旧版本，
            // 其 status/latest/manifest/file 全是上一版残留。只覆写 current 不够，
            // 会把旧 available/downloaded 当成当前状态，显示「有更新可用 <旧版>」
            // 甚至拿旧 manifest 降级安装。版本不一致时整段作废，回到 idle。
            let saved_current = items.iter()
                .find(|(k, _)| k == "current")
                .and_then(|(_, v)| v.as_str())
                .unwrap_or("");
            if saved_current == cur {
                for (k, v) in items { s.set(&k, v); }
            }
        }
    }
    s.set("current", JVal::Str(cur));
    s
}

fn save_state(s: &JVal) {
    let p = state_path();
    let _g = STATE_LOCK.lock().unwrap();
    if let Some(parent) = p.parent() { let _ = fs::create_dir_all(parent); }
    let tmp = p.with_extension("json.rust.tmp");
    if fs::write(&tmp, s.to_compact().as_bytes()).is_ok() {
        let _ = fs::rename(&tmp, &p);
    }
}

fn patch_state(fields: Vec<(&str, JVal)>) -> JVal {
    let mut s = load_state();
    for (k, v) in fields { s.set(k, v); }
    s.set("ts", JVal::Num(now() as f64));
    save_state(&s);
    s
}

/// r0.44：每次真正的检查都让上一轮下载状态失效。
/// r0.41 联调遗留 `downloaded/100%/r0.41.zip`，r0.42 的 check_json 只改
/// status/latest/manifest，导致「发现 r0.43 + 100% 旧包」且前端安装按钮
/// 只在 downloaded 显示 → 用户看得到新版却点不到更新。
fn reset_download_state_fields(fields: &mut Vec<(&str, JVal)>) {
    fields.push(("percent", JVal::Num(0.0)));
    fields.push(("file", JVal::Str(String::new())));
    fields.push(("downloaded", JVal::Num(0.0)));
    fields.push(("size", JVal::Num(0.0)));
}

/// r0.56：缓存状态是否属于当前版本，且 manifest 指向的版本确实比当前新。
/// 两个条件同时满足才允许把 status=available/downloaded 呈现给前端或拿来安装，
/// 从根上杜绝「升级后显示有更新可用旧版」和降级。
fn state_is_fresh_and_newer(s: &JVal) -> bool {
    let cur = config::version();
    if s.get("current").and_then(|v| v.as_str()).unwrap_or("") != cur {
        return false;
    }
    let m = s.get("manifest").unwrap_or(&JVal::Null);
    let v = m.get("version").and_then(|x| x.as_str()).unwrap_or("");
    (v.starts_with('r') || v.starts_with('R'))
        && vtuple(&v).zip(vtuple(&cur))
            .map(|(remote, local)| remote > local).unwrap_or(false)
}

pub fn state_json() -> String {
    let mut s = load_state();
    // r0.56：读盘后二次校验——即便 current 恰好相同（如手工改过 current），
    // 只要 manifest 版本不比当前新，就把残留的 available/downloaded 清回 idle，
    // 并清掉下载字段，前端不会看到「有更新可用 <旧版>」或可点的降级按钮。
    let status = s.get("status").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if matches!(status.as_str(), "available" | "downloaded" | "downloading")
        && !state_is_fresh_and_newer(&s) {
        let mut fields = vec![("status", JVal::Str("idle".into()))];
        reset_download_state_fields(&mut fields);
        for (k, v) in fields { s.set(k, v); }
    }
    let b = *busy().lock().unwrap();
    s.set("busy", JVal::Bool(b));
    s.to_compact()
}

/// `v1.67` / `r0.18` → (1,67,0)；别的格式返回 None。
fn vtuple(v: &str) -> Option<(u64, u64, u64)> {
    let s = v.trim().trim_start_matches(['v', 'r', 'V', 'R']);
    let mut it = s.split('.');
    let a = it.next()?.parse::<u64>().ok()?;
    let b = it.next()?.parse::<u64>().ok()?;
    let c = it.next().map(|x| x.parse::<u64>().ok()).unwrap_or(Some(0))?;
    if it.next().is_some() { return None; }
    Some((a, b, c))
}

fn host_of(url: &str) -> String {
    let s = url.strip_prefix("https://").unwrap_or("");
    let host = s.split('/').next().unwrap_or("");
    host.split(':').next().unwrap_or("").to_ascii_lowercase()
}

fn test_mode() -> bool {
    std::env::var("AGENTDASH_RUST_UPDATE_TEST").ok().as_deref() == Some("1")
}

fn manifest_urls() -> Vec<String> {
    if test_mode() {
        if let Ok(u) = std::env::var("AGENTDASH_RUST_UPDATE_MANIFEST") {
            if !u.trim().is_empty() { return vec![u.trim().to_string()]; }
        }
    }
    // 生产也允许用环境变量指向服务端另发的 Rust 清单（不是请求参数，白名单仍生效）。
    if let Ok(u) = std::env::var("AGENTDASH_RUST_UPDATE_MANIFEST") {
        if !u.trim().is_empty() { return vec![u.trim().to_string()]; }
    }
    vec![RUST_MANIFEST_URL.into(), MANIFEST_URL.into()]
}

fn safe_download(url: &str) -> Option<String> {
    if test_mode() && url.starts_with("http://127.0.0.1:") { return Some(url.to_string()); }
    if !url.starts_with("https://") { return None; }
    let h = host_of(url);
    let ok = matches!(h.as_str(), "aivaultpro.com" | "www.aivaultpro.com" | "github.com" | "www.github.com"
        | "drive.usercontent.google.com")
        || h.ends_with(".aivaultpro.com") || h.ends_with(".githubusercontent.com");
    if ok { Some(url.to_string()) } else { None }
}

fn safe_page(url: &str) -> String {
    if url.starts_with("https://") {
        let h = host_of(url);
        if matches!(h.as_str(), "aivaultpro.com" | "www.aivaultpro.com" | "github.com" | "www.github.com"
            | "drive.usercontent.google.com") {
            return url.to_string();
        }
    }
    DEFAULT_PAGE.into()
}

fn sha256_file(path: &PathBuf) -> String {
    let mut h = Sha256::new();
    if let Ok(data) = fs::read(path) { h.update(&data); }
    h.finalize().iter().map(|b| format!("{:02x}", b)).collect()
}

fn manifest_valid(m: &JVal) -> bool {
    let sha = m.get("sha256").and_then(|v| v.as_str()).unwrap_or("");
    let size = m.get("size").and_then(|v| v.as_f64()).unwrap_or(0.0) as i64;
    let fnm = m.get("filename").and_then(|v| v.as_str()).unwrap_or("");
    m.get("download_url").and_then(|v| v.as_str()).and_then(safe_download).is_some()
        && sha.len() == 64 && sha.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        && size > 0 && fnm.ends_with(".zip") && !fnm.contains('/') && !fnm.contains('\\')
        && fnm != "." && fnm != ".."
}

fn fetch_manifest() -> Result<JVal, String> {
    let mut last = String::new();
    for url in manifest_urls() {
        let resp = http_client::request("GET", &url,
            &[("User-Agent", UA), ("Accept", "application/json")], None, TIMEOUT);
        if resp.code != 200 {
            last = format!("http {}", resp.code);
            continue;
        }
        if resp.body.len() > MAX_BYTES {
            last = "manifest too large".into();
            continue;
        }
        let m = match json::parse(&String::from_utf8_lossy(&resp.body)) {
            Some(m) => m,
            None => { last = "bad json".into(); continue; }
        };
        let v = m.get("version").and_then(|x| x.as_str()).unwrap_or("").trim().to_string();
        if vtuple(&v).is_none() {
            last = "bad version".into();
            continue;
        }
        return Ok(m);
    }
    Err(last)
}

/// GET /api/update/check：返回前端要的形状；断网/坏清单一律静默 unavailable。
pub fn check_json() -> String {
    if config::is_addon() {
        return "{\"ok\":false,\"status\":\"disabled\",\"store_managed\":true,\"reason\":\"updates_are_managed_by_rustyfiles\"}".into();
    }
    let cur = config::version();
    let checked = now();
    let m = match fetch_manifest() {
        Ok(v) => v,
        Err(e) => {
            let mut fields = vec![
                ("status", JVal::Str("unavailable".into())),
                ("latest", JVal::Str("".into())),
                ("error", JVal::Str(e.chars().take(200).collect())),
                ("checked_at", JVal::Num(checked as f64)),
                ("manifest", JVal::Null),
            ];
            reset_download_state_fields(&mut fields);
            patch_state(fields);
            return JVal::Obj(vec![
                ("ok".into(), JVal::Bool(false)), ("has_update".into(), JVal::Bool(false)),
                ("current".into(), JVal::Str(cur)), ("latest".into(), JVal::Str("".into())),
                ("page".into(), JVal::Str(DEFAULT_PAGE.into())), ("note".into(), JVal::Str("".into())),
                ("checked_at".into(), JVal::Num(checked as f64)),
            ]).to_compact();
        }
    };
    let latest = m.get("version").and_then(|x| x.as_str()).unwrap_or("").to_string();
    let note: String = m.get("note").and_then(|x| x.as_str()).unwrap_or("")
        .chars().take(120).collect();
    let url = m.get("download_url").and_then(|x| x.as_str()).unwrap_or("").to_string();
    let page = safe_page(&url);
    let valid = manifest_valid(&m);
    // Rust 是独立版本线：Python 的 v1.xx 清单绝不能被当成 Rust 更新去安装，
    // 也不能显示"已是最新"（r0.30 前会误报）。改为明确的 unavailable + 说明。
    let same_line = latest.starts_with('r') || latest.starts_with('R');
    let has = same_line && valid && vtuple(&latest).zip(vtuple(&cur))
        .map(|(remote, local)| remote > local).unwrap_or(false);
    let (status, note) = if !same_line {
        ("unavailable", "当前清单是 Python 版（v*），Rust 专用 r* 清单尚未发布，暂不能检查更新".to_string())
    } else if !valid {
        ("unavailable", "Rust 清单字段不完整（sha256/size/download_url/filename），暂不能升级".to_string())
    } else if has {
        ("available", note)
    } else {
        ("latest", note)
    };
    let mut fields = vec![
        ("status", JVal::Str(status.into())),
        ("latest", JVal::Str(latest.clone())),
        ("error", JVal::Str(if status == "unavailable" { note.clone() } else { String::new() })),
        ("checked_at", JVal::Num(checked as f64)),
        ("manifest", if valid { m.clone() } else { JVal::Null }),
    ];
    reset_download_state_fields(&mut fields);
    patch_state(fields);
    JVal::Obj(vec![
        ("ok".into(), JVal::Bool(true)), ("has_update".into(), JVal::Bool(has)),
        ("current".into(), JVal::Str(cur)), ("latest".into(), JVal::Str(latest)),
        ("page".into(), JVal::Str(page)), ("note".into(), JVal::Str(note)),
        ("checked_at".into(), JVal::Num(checked as f64)),
    ]).to_compact()
}

fn download_worker(m: JVal) {
    let fnm = m.get("filename").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let url = m.get("download_url").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let want_size = m.get("size").and_then(|v| v.as_f64()).unwrap_or(0.0) as u64;
    let want_sha = m.get("sha256").and_then(|v| v.as_str()).unwrap_or("").to_ascii_lowercase();
    let dir = update_dir();
    let _ = fs::create_dir_all(&dir);
    let final_path = dir.join(&fnm);
    let part_path = dir.join(format!("{}.part", fnm));
    let result = (|| -> Result<(), String> {
        if final_path.is_file() && fs::metadata(&final_path).map(|x| x.len()).unwrap_or(0) == want_size
            && sha256_file(&final_path) == want_sha {
            return Ok(());
        }
        let (code, err) = http_client::download(&url, &[("User-Agent", UA), ("Accept", "application/zip")],
            &part_path, 300);
        if code != 200 { return Err(if err.is_empty() { format!("http {}", code) } else { err }); }
        let got = fs::metadata(&part_path).map(|x| x.len()).unwrap_or(0);
        if got != want_size { return Err(format!("size mismatch: {} != {}", got, want_size)); }
        if sha256_file(&part_path) != want_sha { return Err("sha256 mismatch".into()); }
        fs::rename(&part_path, &final_path).map_err(|e| e.to_string())?;
        Ok(())
    })();
    let mut auto_install = false;
    match result {
        Ok(()) => {
            patch_state(vec![
                ("status", JVal::Str("downloaded".into())),
                ("percent", JVal::Num(100.0)),
                ("file", JVal::Str(final_path.to_string_lossy().to_string())),
                ("downloaded", JVal::Num(want_size as f64)),
                ("size", JVal::Num(want_size as f64)),
                ("error", JVal::Str("".into())),
            ]);
            // r0.49：全自动模式下载校验完成后直接静默安装（就地覆盖 + 自动重启）。
            auto_install = update_mode() == "full";
        }
        Err(e) => {
            let _ = fs::remove_file(&part_path);
            patch_state(vec![
                ("status", JVal::Str("error".into())),
                ("file", JVal::Str("".into())),
                ("error", JVal::Str(e.chars().take(200).collect())),
            ]);
        }
    }
    *busy().lock().unwrap() = false;
    if auto_install {
        let _ = install_json();
    }
}

/// r0.49：三档更新方式（与常见桌面软件一致）：
/// - "manual"   手动：不后台检查，用户点「检查更新 / 立即更新」，确认一次后静默下载安装；
/// - "download" 自动下载：后台每小时检查并自动下载校验，装之前问用户；
/// - "full"     全自动：后台自动下载、校验后静默安装并自动重启。
/// 兼容旧配置：只有 auto_update=true 时按 "download" 处理。
pub fn update_mode() -> String {
    let cfg = fs::read_to_string(config::apps_path()).ok()
        .and_then(|s| json::parse(&s));
    if let Some(m) = cfg.as_ref().and_then(|v| v.get("update_mode").and_then(|x| x.as_str())) {
        if matches!(m, "manual" | "download" | "full") { return m.to_string(); }
    }
    if cfg.as_ref().and_then(|v| v.get("auto_update").and_then(|x| x.as_bool())).unwrap_or(false) {
        "download".into()
    } else {
        "manual".into()
    }
}

/// r0.41/r0.49：非手动模式才后台检查（与 Python v1.04 的 auto_update 开关兼容）。
pub fn auto_update_enabled() -> bool {
    update_mode() != "manual"
}

/// r0.41：自动下载判定（纯函数，单测用）：开关开 + 状态 available + 当前不忙。
pub fn should_auto_download(auto_on: bool, available: bool, busy_now: bool) -> bool {
    auto_on && available && !busy_now
}

/// r0.49：自动更新线程每 60 秒看一次状态：非手动模式每小时最多联网检查一次；
/// 有新版就后台下载；download 模式停在「已下载」等用户确认；full 模式下载完自动静默安装。
/// 不发托盘气泡——状态只在用户打开看板时可见（用户 2026-12-23 要求）。
pub fn start_auto_update() {
    if config::is_addon() { return; } // 加载项由 RustyFiles 负责更新，绝不开自动更新线程
    let _ = std::thread::Builder::new().name("auto-update".into()).spawn(|| {
        loop {
            auto_update_tick();
            std::thread::sleep(std::time::Duration::from_secs(60));
        }
    });
}

/// 单次自动更新检查（线程与单测复用）。
fn auto_update_tick() {
    let mode = update_mode();
    if mode == "manual" { return; }
    let st = load_state();
    let status = st.get("status").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let busy_now = busy().lock().map(|g| *g).unwrap_or(false);
    if status == "downloaded" {
        if mode == "full" && !busy_now {
            let _ = install_json();
        }
        return;
    }
    if busy_now || matches!(status.as_str(), "downloading" | "installing") { return; }
    let checked_at = st.get("checked_at").and_then(|v| v.as_f64()).unwrap_or(0.0) as u64;
    if checked_at != 0 && now().saturating_sub(checked_at) < 3600 { return; }
    let _ = check_json();
    let st2 = load_state();
    let status2 = st2.get("status").and_then(|v| v.as_str()).unwrap_or("");
    if status2 == "available" {
        let _ = start_download();
    }
}

/// POST /api/update/download：用户确认后才启动；返回是否真的开始了。
pub fn start_download() -> (bool, String) {
    if config::is_addon() {
        return (false, "{\"ok\":false,\"error\":\"store_managed_updates_only\"}".into());
    }
    let s = load_state();
    let status = s.get("status").and_then(|v| v.as_str()).unwrap_or("");
    let m = s.get("manifest").cloned().unwrap_or(JVal::Null);
    // r0.56：只有「状态属于当前版本且 manifest 比当前新」才允许下载/重装，
    // 杜绝升级后拿旧包降级。
    if *busy().lock().unwrap() || !matches!(status, "available" | "downloaded" | "error")
        || !manifest_valid(&m) || !state_is_fresh_and_newer(&s) {
        return (false, format!("{{\"ok\":false,\"state\":{}}}", state_json()));
    }
    *busy().lock().unwrap() = true;
    patch_state(vec![
        ("status", JVal::Str("downloading".into())),
        ("percent", JVal::Num(0.0)),
        ("error", JVal::Str("".into())),
    ]);
    let _ = std::thread::Builder::new().name("rust-updater".into()).spawn(move || download_worker(m));
    (true, format!("{{\"ok\":true,\"state\":{}}}", state_json()))
}

fn staged_path() -> Option<PathBuf> {
    let s = load_state();
    if s.get("status").and_then(|v| v.as_str()) != Some("downloaded") { return None; }
    // r0.56：安装前同样校验版本新鲜度，旧包绝不能落地覆盖。
    if !state_is_fresh_and_newer(&s) { return None; }
    let m = s.get("manifest")?;
    if !manifest_valid(m) { return None; }
    let p = update_dir().join(m.get("filename")?.as_str()?);
    if !p.is_file() { return None; }
    if fs::metadata(&p).ok()?.len() != m.get("size")?.as_f64()? as u64 { return None; }
    if sha256_file(&p) != m.get("sha256")?.as_str()?.to_ascii_lowercase() { return None; }
    Some(p)
}

#[cfg(windows)]
fn shell_open(cmd: &str) -> bool {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let mut c = Command::new("cmd.exe");
    c.args(["/c", "start", "", "/min", cmd]).creation_flags(CREATE_NO_WINDOW);
    c.spawn().is_ok()
}

#[cfg(not(windows))]
fn shell_open(_cmd: &str) -> bool { false }

/// r0.42：生成「就地更新」安装脚本：解压到临时 stage 目录 → 逐文件覆盖旧安装目录
/// （保留 apps.json / license_state.json / window-keeper.json 等运行态文件）→
/// 补端口放行规则 → 钩子 → 从旧目录重启。安装路径不变，Windows 防火墙按 exe 路径
/// 绑定的放行规则、快捷方式、开机启动全部沿用（r0.41 装到新版本目录触发防火墙阻止）。
/// r0.58：根治「覆盖撞上被占用文件就中断、留下半新半旧且服务被杀」的通用缺陷——
/// ① 按安装目录路径通用清理所有子进程（adb / zoomcam 的 python / WebView2 等，
///    不靠进程名白名单）；② 单文件覆盖失败只记日志不中断；③ 末尾无论如何兜底重启。
fn build_install_ps1(zip: &std::path::Path, old_root: &std::path::Path,
                     stage: &std::path::Path, version: &str) -> String {
    // PowerShell 单引号字符串里单引号要写两遍，防止路径带 ' 时语法坏掉。
    let q = |s: &str| s.replace('\'', "''");
    r#"$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$zip = '__ZIP__'
$stage = '__STAGE__'
$oldRoot = '__OLD__'
$ver = '__VER__'
$test = $env:AGENTDASH_RUST_UPDATE_TEST -eq '1'

# r0.58：主进程被 taskkill 后，它派生的子进程（platform-tools\adb.exe、
# runtime\python\python.exe 跑 zoomcam.py、WebView2 等）仍留在安装目录里，
# 独占锁定 exe/dll，导致 Copy-Item 覆盖失败 → 整段中断、服务没拉起。
# 按「可执行文件位于旧安装目录」通用清理，不猜进程名；任何用户电脑都适用。
if (-not $test) {
    # 统一斜杠并去尾分隔符，避免路径里 / 与 \ 混用导致前缀匹配失败。
    $rootPrefix = ($oldRoot.TrimEnd('\', '/') + '\').Replace('/', '\')
    for ($round = 0; $round -lt 3; $round++) {
        $busy = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            if (-not $_.ExecutablePath) { return $false }
            $exePath = $_.ExecutablePath.Replace('/', '\')
            $exePath.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)
        })
        if ($busy.Count -eq 0) { break }
        foreach ($p in $busy) {
            try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop } catch { }
        }
        Start-Sleep -Milliseconds 500
    }
}

$script:failed = @()
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
New-Item -ItemType Directory -Path $stage -Force | Out-Null
try {
Expand-Archive -LiteralPath $zip -DestinationPath $stage -Force
$srcRoot = Join-Path $stage ('AgentDash-Rust-' + $ver)
if (-not (Test-Path -LiteralPath $srcRoot)) {
    $found = Get-ChildItem -LiteralPath $stage -Recurse -Filter 'agentdash-rust.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $found) { throw ('package payload missing under ' + $stage) }
    $srcRoot = $found.Directory.FullName
}
if (-not $test) { Start-Sleep -Milliseconds 600 }
$preserve = @('dashboard\apps.json', 'dashboard\license_state.json', 'dashboard\license_state.json.bak', 'dashboard\device_id.json', 'dashboard\usage.jsonl', 'dashboard\usage.state.json', 'window-keeper.json')
$srcFull = (Resolve-Path -LiteralPath $srcRoot).Path.TrimEnd('\')
Get-ChildItem -LiteralPath $srcFull -Recurse -Force | ForEach-Object {
    $rel = $_.FullName.Substring($srcFull.Length + 1)
    if ($preserve -contains $rel) { return }
    $dst = Join-Path $oldRoot $rel
    if ($_.PSIsContainer) {
        if (-not (Test-Path -LiteralPath $dst)) { New-Item -ItemType Directory -Path $dst -Force | Out-Null }
    } else {
        $dir = Split-Path -Parent $dst
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
        $copied = $false
        for ($i = 0; $i -lt 20; $i++) {
            try { Copy-Item -LiteralPath $_.FullName -Destination $dst -Force -ErrorAction Stop; $copied = $true; break }
            catch { Start-Sleep -Milliseconds 250 }
        }
        # 单个文件仍被外部进程锁住时只记录，不中断整体更新与重启。
        if (-not $copied) { $script:failed += $rel }
    }
}
} catch {
    $script:failed += ('FATAL: ' + $_.Exception.Message)
}
if ($script:failed.Count -gt 0) {
    $logDir = Join-Path (Split-Path -Parent $oldRoot) 'AgentDash-Updates'
    try {
        if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
        ($script:failed | Out-String) | Set-Content -LiteralPath (Join-Path $logDir 'install-failed.log') -Encoding UTF8
    } catch { }
}
if (-not $test) {
    try {
        $fw = Join-Path $oldRoot 'tools\ensure_firewall.ps1'
        if (Test-Path -LiteralPath $fw) { & $fw }
    } catch { }
    try { & (Join-Path $oldRoot 'agentdash-rust.exe') --hook-install --port 18865 | Out-Null } catch { }
}
# 兜底重启：即便覆盖有残留失败，也绝不让服务停摆。
if ($test) {
    $launcher = Join-Path $oldRoot ([char]0x542F + [char]0x52A8 + 'AgentDash.bat')
    if (Test-Path -LiteralPath $launcher) { Start-Process -FilePath $launcher -WorkingDirectory $oldRoot }
} else {
    $hidden = Join-Path $oldRoot 'start-hidden.vbs'
    if (Test-Path -LiteralPath $hidden) {
        Start-Process -FilePath (Join-Path $env:SystemRoot ('System32' + [char]92 + 'wscript.exe')) -ArgumentList @('"' + $hidden + '"')
    } else {
        $launcher = Join-Path $oldRoot ([char]0x542F + [char]0x52A8 + 'AgentDash.bat')
        Start-Process -FilePath $launcher -WorkingDirectory $oldRoot
    }
}
try { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue } catch { }
"#
    .replace("__ZIP__", &q(&zip.to_string_lossy()))
    .replace("__STAGE__", &q(&stage.to_string_lossy()))
    .replace("__OLD__", &q(&old_root.to_string_lossy()))
    .replace("__VER__", &q(version))
}

/// POST /api/update/install：只切换已校验包，worker 独立于当前进程。
pub fn install_json() -> (bool, String) {
    if config::is_addon() {
        return (false, "{\"ok\":false,\"error\":\"store_managed_updates_only\"}".into());
    }
    let Some(zip) = staged_path() else {
        return (false, "{\"ok\":false,\"error\":\"no_staged_package\"}".into());
    };
    let s = load_state();
    let version = s.get("manifest").and_then(|m| m.get("version"))
        .and_then(|v| v.as_str()).unwrap_or("").to_string();
    if vtuple(&version).is_none() {
        return (false, "{\"ok\":false,\"error\":\"no_version\"}".into());
    }
    let real_old = config::repo_root();
    // r0.42：就地更新（覆盖旧安装目录，路径不变→防火墙放行/快捷方式/开机启动全沿用）。
    // 测试模式可用 AGENTDASH_RUST_UPDATE_TEST_ROOT 把「旧安装目录」重定向到临时目录，
    // 并跳过 taskkill / 钩子 / 端口放行（避免闸门动到正在运行的正式环境）。
    let old_root = if test_mode() {
        match std::env::var("AGENTDASH_RUST_UPDATE_TEST_ROOT") {
            Ok(p) if !p.trim().is_empty() => {
                let pb = PathBuf::from(p.trim());
                let _ = fs::create_dir_all(&pb);
                pb
            }
            _ => real_old,
        }
    } else {
        real_old
    };
    let parent = old_root.parent().unwrap_or(&old_root).to_path_buf();
    let stamp = now();
    let stage = parent.join(format!("AgentDash-Rust-stage-{}", stamp));
    let ps1 = parent.join(format!("agentdash-rust-install-{}.ps1", stamp));
    let bat = parent.join(format!("agentdash-rust-install-{}.bat", stamp));
    let script_ps = build_install_ps1(&zip, &old_root, &stage, &version);
    let script_bat = format!(
        "@echo off\r\ntimeout /t 2 >nul\r\nif not \"%AGENTDASH_RUST_UPDATE_TEST%\"==\"1\" taskkill /IM agentdash-rust.exe /F >nul 2>&1\r\npowershell -NoProfile -ExecutionPolicy Bypass -File \"{}\"\r\n",
        ps1.to_string_lossy());
    // PowerShell 5.1 默认按 ANSI 读无 BOM 的 .ps1；脚本里有中文路径，必须写 UTF-8 BOM。
    let mut ps_bytes = vec![0xEF, 0xBB, 0xBF];
    ps_bytes.extend_from_slice(script_ps.as_bytes());
    if fs::write(&ps1, &ps_bytes).is_err()
        || fs::write(&bat, script_bat.as_bytes()).is_err()
        || !shell_open(&bat.to_string_lossy()) {
        return (false, "{\"ok\":false,\"error\":\"shell_execute_failed\"}".into());
    }
    patch_state(vec![("status", JVal::Str("installing".into())), ("error", JVal::Str("".into()))]);
    (true, format!("{{\"ok\":true,\"state\":{}}}", state_json()))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vtuple_accepts_rust_and_python_versions() {
        assert_eq!(vtuple("r0.18"), Some((0, 18, 0)));
        assert_eq!(vtuple("v1.67"), Some((1, 67, 0)));
        assert_eq!(vtuple("bad"), None);
    }

    #[test]
    fn download_url_only_accepts_whitelisted_https() {
        assert!(safe_download("https://aivaultpro.com/downloads/x.zip").is_some());
        assert!(safe_download("http://aivaultpro.com/downloads/x.zip").is_none());
        assert!(safe_download("https://evil.example/x.zip").is_none());
    }

    #[test]
    fn manifest_shape_validation() {
        let m = json::parse(r#"{"download_url":"https://aivaultpro.com/x.zip","sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad","size":3,"filename":"x.zip"}"#).unwrap();
        assert!(manifest_valid(&m));
        let bad = json::parse(r#"{"download_url":"https://evil.example/x.zip","sha256":"x","size":0,"filename":"../x.zip"}"#).unwrap();
        assert!(!manifest_valid(&bad));
    }

    #[test]
    fn check_resets_stale_download_fields() {
        let mut s = JVal::Obj(vec![
            ("status".into(), JVal::Str("downloaded".into())),
            ("percent".into(), JVal::Num(100.0)),
            ("file".into(), JVal::Str("C:/stale/r0.41.zip".into())),
            ("downloaded".into(), JVal::Num(239321771.0)),
            ("size".into(), JVal::Num(239321771.0)),
        ]);
        let mut fields = vec![
            ("status", JVal::Str("available".into())),
            ("latest", JVal::Str("r0.43".into())),
        ];
        reset_download_state_fields(&mut fields);
        for (k, v) in fields { s.set(k, v); }
        assert_eq!(s.get("status").and_then(|v| v.as_str()), Some("available"));
        assert_eq!(s.get("percent").and_then(|v| v.as_f64()), Some(0.0));
        assert_eq!(s.get("file").and_then(|v| v.as_str()), Some(""));
        assert_eq!(s.get("downloaded").and_then(|v| v.as_f64()), Some(0.0));
        assert_eq!(s.get("size").and_then(|v| v.as_f64()), Some(0.0));
    }

    #[test]
    fn update_mode_reads_three_modes() {
        let tmp = std::env::temp_dir().join("agentdash-update-mode-test.json");
        std::env::set_var("AGENTDASH_RUST_CONFIG_PATH", &tmp);
        for (body, want) in [
            (r#"{"update_mode":"manual"}"#, "manual"),
            (r#"{"update_mode":"download"}"#, "download"),
            (r#"{"update_mode":"full"}"#, "full"),
            (r#"{"update_mode":"bogus"}"#, "manual"),
            (r#"{"auto_update":true}"#, "download"),
            (r#"{"auto_update":false}"#, "manual"),
            (r#"{"token":"x"}"#, "manual"),
        ] {
            std::fs::write(&tmp, body).unwrap();
            assert_eq!(update_mode(), want, "body={}", body);
        }
        std::env::remove_var("AGENTDASH_RUST_CONFIG_PATH");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn auto_update_enabled_reads_switch() {
        let tmp = std::env::temp_dir().join("agentdash-auto-update-test.json");
        std::env::set_var("AGENTDASH_RUST_CONFIG_PATH", &tmp);
        std::fs::write(&tmp, r#"{"auto_update":true}"#).unwrap();
        assert!(auto_update_enabled());
        std::fs::write(&tmp, r#"{"auto_update":false}"#).unwrap();
        assert!(!auto_update_enabled());
        std::fs::write(&tmp, r#"{"token":"x"}"#).unwrap();
        assert!(!auto_update_enabled());
        std::env::remove_var("AGENTDASH_RUST_CONFIG_PATH");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn auto_download_truth_table() {
        assert!(should_auto_download(true, true, false));
        assert!(!should_auto_download(false, true, false));
        assert!(!should_auto_download(true, false, false));
        assert!(!should_auto_download(true, true, true));
    }

    #[test]
    fn r056_stale_state_from_old_version_is_discarded() {
        // 模拟升级后 state.json 仍是旧版 current + available/downloaded
        let tmp = std::env::temp_dir().join(format!(
            "agentdash-rust-stale-{}.json", std::process::id()));
        std::env::set_var("AGENTDASH_RUST_UPDATE_STATE", &tmp);
        let cur = config::version();
        let old = format!(r#"{{"status":"downloaded","current":"r0.01","latest":"{}","percent":100,"file":"C:/stale/old.zip","downloaded":100,"size":100,"manifest":{{"version":"r0.01","download_url":"https://aivaultpro.com/x.zip","sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad","size":100,"filename":"x.zip"}}}}"#, cur);
        fs::write(&tmp, old).unwrap();
        let s = load_state();
        assert_eq!(s.get("current").and_then(|v| v.as_str()), Some(cur.as_str()));
        assert_eq!(s.get("status").and_then(|v| v.as_str()), Some("idle"));
        assert_eq!(s.get("latest").and_then(|v| v.as_str()), Some(""));
        assert_eq!(s.get("file").and_then(|v| v.as_str()), Some(""));
        // state_json 也不能冒出旧 available / 旧包
        let js = json::parse(&state_json()).unwrap();
        assert_eq!(js.get("status").and_then(|v| v.as_str()), Some("idle"));
        // 旧包不能进入安装路径
        assert!(staged_path().is_none());
        std::env::remove_var("AGENTDASH_RUST_UPDATE_STATE");
        let _ = fs::remove_file(&tmp);
    }

    #[test]
    fn r056_same_current_but_older_manifest_is_not_fresh() {
        let cur = config::version();
        let older = format!(r#"{{"current":"{}","status":"available","manifest":{{"version":"r0.01"}}}}"#, cur);
        let s = json::parse(&older).unwrap();
        assert!(!state_is_fresh_and_newer(&s));
        let newer = format!(r#"{{"current":"{}","status":"available","manifest":{{"version":"r0.99"}}}}"#, cur);
        let s2 = json::parse(&newer).unwrap();
        assert!(state_is_fresh_and_newer(&s2));
        // Python v* 清单即便版本数字更大，也不算 Rust 更新
        let py = format!(r#"{{"current":"{}","status":"available","manifest":{{"version":"v9.99"}}}}"#, cur);
        assert!(!state_is_fresh_and_newer(&json::parse(&py).unwrap()));
    }

    #[test]
    fn install_script_is_in_place_and_preserves_state() {
        let s = build_install_ps1(
            std::path::Path::new("C:/x/AgentDash-Rust-r0.42.zip"),
            std::path::Path::new("C:/x/AgentDash-Rust"),
            std::path::Path::new("C:/x/AgentDash-Rust-stage-1"),
            "r0.42");
        assert!(s.contains("$oldRoot = 'C:/x/AgentDash-Rust'"));
        assert!(s.contains("$stage = 'C:/x/AgentDash-Rust-stage-1'"));
        assert!(s.contains("Expand-Archive -LiteralPath $zip -DestinationPath $stage -Force"));
        assert!(s.contains("'window-keeper.json'"));
        assert!(s.contains("'dashboard\\apps.json'"));
        assert!(s.contains("'dashboard\\license_state.json'"));
        assert!(s.contains("ensure_firewall.ps1"));
        assert!(s.contains("--hook-install"));
        // 就地更新：不再建新版本目录、不再改快捷方式/Run 键（路径不变）
        assert!(!s.contains("$newRoot"));
        assert!(!s.contains("CreateShortcut"));
        assert!(!s.contains("Set-ItemProperty"));
        // r0.58：按安装目录通用清理子进程 + 单文件失败不中断 + 兜底重启
        assert!(s.contains("Get-CimInstance Win32_Process"));
        assert!(s.contains("StartsWith($rootPrefix"));
        assert!(s.contains("Replace('/', '\\')"));
        assert!(s.contains("if (-not $copied) { $script:failed += $rel }"));
        assert!(s.contains("install-failed.log"));
        assert!(s.contains("兜底重启"));
    }
}
