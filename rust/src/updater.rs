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
    if let Ok(raw) = fs::read_to_string(state_path()) {
        if let Some(JVal::Obj(items)) = json::parse(&raw) {
            for (k, v) in items { s.set(&k, v); }
        }
    }
    s.set("current", JVal::Str(config::version()));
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

pub fn state_json() -> String {
    let mut s = load_state();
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
    let cur = config::version();
    let checked = now();
    let m = match fetch_manifest() {
        Ok(v) => v,
        Err(e) => {
            patch_state(vec![
                ("status", JVal::Str("unavailable".into())),
                ("latest", JVal::Str("".into())),
                ("error", JVal::Str(e.chars().take(200).collect())),
                ("checked_at", JVal::Num(checked as f64)),
                ("manifest", JVal::Null),
            ]);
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
    patch_state(vec![
        ("status", JVal::Str(status.into())),
        ("latest", JVal::Str(latest.clone())),
        ("error", JVal::Str(if status == "unavailable" { note.clone() } else { String::new() })),
        ("checked_at", JVal::Num(checked as f64)),
        ("manifest", if valid { m.clone() } else { JVal::Null }),
    ]);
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
}

/// r0.41：读 apps.json 的 auto_update 开关（默认关，与 Python v1.04 一致）。
pub fn auto_update_enabled() -> bool {
    fs::read_to_string(config::apps_path()).ok()
        .and_then(|s| json::parse(&s))
        .and_then(|v| v.get("auto_update").and_then(|x| x.as_bool()))
        .unwrap_or(false)
}

/// r0.41：自动下载判定（纯函数，单测用）：开关开 + 状态 available + 当前不忙。
pub fn should_auto_download(auto_on: bool, available: bool, busy_now: bool) -> bool {
    auto_on && available && !busy_now
}

/// r0.41：对齐 Python v1.04 `_auto_update_loop`——开关打开时每小时检查一次，
/// 有新版就后台自动下载（校验后停在 downloaded），真正切换仍由用户在设置页确认。
/// 开关默认关；每轮现读 apps.json，设置页改了开关下一轮生效。绝不自动 install。
pub fn start_auto_update() {
    let _ = std::thread::Builder::new().name("auto-update".into()).spawn(|| {
        loop {
            auto_update_tick();
            std::thread::sleep(std::time::Duration::from_secs(3600));
        }
    });
}

/// 单次自动更新检查（线程与单测复用）：开关关 → 什么都不做；开 → check_json()，
/// 状态为 available 且不忙 → start_download()。不调用 install_json()。
fn auto_update_tick() {
    if !auto_update_enabled() { return; }
    let _ = check_json();
    let st = load_state();
    let status = st.get("status").and_then(|v| v.as_str()).unwrap_or("");
    let busy_now = busy().lock().map(|g| *g).unwrap_or(false);
    if should_auto_download(true, status == "available", busy_now) {
        let _ = start_download();
    }
}

/// POST /api/update/download：用户确认后才启动；返回是否真的开始了。
pub fn start_download() -> (bool, String) {
    let s = load_state();
    let status = s.get("status").and_then(|v| v.as_str()).unwrap_or("");
    let m = s.get("manifest").cloned().unwrap_or(JVal::Null);
    if *busy().lock().unwrap() || !matches!(status, "available" | "downloaded" | "error")
        || !manifest_valid(&m) {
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

/// POST /api/update/install：只切换已校验包，worker 独立于当前进程。
pub fn install_json() -> (bool, String) {
    let Some(zip) = staged_path() else {
        return (false, "{\"ok\":false,\"error\":\"no_staged_package\"}".into());
    };
    let s = load_state();
    let version = s.get("manifest").and_then(|m| m.get("version"))
        .and_then(|v| v.as_str()).unwrap_or("").to_string();
    if vtuple(&version).is_none() {
        return (false, "{\"ok\":false,\"error\":\"no_version\"}".into());
    }
    let old_root = config::repo_root();
    let parent = old_root.parent().unwrap_or(&old_root).to_path_buf();
    // 测试模式可用 AGENTDASH_RUST_UPDATE_TEST_ROOT 把安装目录重定向到临时目录，
    // 并跳过 taskkill / 注册表 / 快捷方式 / 钩子（避免闸门动到正在运行的正式环境）。
    let parent = if test_mode() {
        match std::env::var("AGENTDASH_RUST_UPDATE_TEST_ROOT") {
            Ok(p) if !p.trim().is_empty() => {
                let pb = PathBuf::from(p.trim());
                let _ = fs::create_dir_all(&pb);
                pb
            }
            _ => parent,
        }
    } else {
        parent
    };
    let dest = parent.join(format!("AgentDash-Rust-{}", version));
    let launcher = dest.join("启动AgentDash.bat");
    let stamp = now();
    let ps1 = parent.join(format!("agentdash-rust-install-{}.ps1", stamp));
    let bat = parent.join(format!("agentdash-rust-install-{}.bat", stamp));
    // PowerShell 单引号字符串里单引号要写两遍，防止路径带 ' 时语法坏掉。
    let q = |s: &str| s.replace('\'', "''");
    let script_ps = r#"$ErrorActionPreference = 'Stop'
$zip = '__ZIP__'
$parent = '__PARENT__'
$newRoot = '__DEST__'
$launcher = '__LAUNCHER__'
$oldRoot = '__OLD__'
$test = $env:AGENTDASH_RUST_UPDATE_TEST -eq '1'
Expand-Archive -LiteralPath $zip -DestinationPath $parent -Force
if (-not (Test-Path -LiteralPath $launcher)) { throw ('launcher missing: ' + $launcher) }
foreach ($n in @('apps.json', 'license_state.json')) {
    $src = Join-Path $oldRoot ('dashboard\' + $n)
    $dst = Join-Path $newRoot ('dashboard\' + $n)
    if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination $dst -Force }
}
if (-not $test) {
    $run = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    $startBat = Join-Path $newRoot 'start-rust-test.bat'
    if (-not (Test-Path -LiteralPath $startBat)) { $startBat = $launcher }
    $hidden = Join-Path $newRoot 'start-hidden.vbs'
    $wscript = Join-Path $env:SystemRoot ('System32' + [char]92 + 'wscript.exe')
    if (Test-Path -LiteralPath $hidden) {
        $cmd = '"' + $wscript + '" "' + $hidden + '"'
        $target = $wscript
        $argStr = '"' + $hidden + '"'
    } else {
        $cmd = '"C:\WINDOWS\System32\cmd.exe" /c start "" "' + $startBat + '"'
        $target = $startBat
        $argStr = ''
    }
    Set-ItemProperty -Path $run -Name 'AgentDashRust' -Value $cmd
    $ws = New-Object -ComObject WScript.Shell
    foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
        $p = Join-Path $dir ('AgentDash ' + [char]0x7075 + [char]0x67A2 + '.lnk')
        $s = $ws.CreateShortcut($p)
        $s.TargetPath = $target
        $s.Arguments = $argStr
        $s.WorkingDirectory = $newRoot
        $s.IconLocation = (Join-Path $newRoot 'dashboard\agent.ico') + ',0'
        $s.Description = 'AgentDash'
        $s.WindowStyle = 1
        $s.Save()
    }
    & (Join-Path $newRoot 'agentdash-rust.exe') --hook-install --port 18865
}
if ($test) {
    Start-Process -FilePath $launcher -WorkingDirectory $newRoot
} else {
    $hidden = Join-Path $newRoot 'start-hidden.vbs'
    if (Test-Path -LiteralPath $hidden) {
        Start-Process -FilePath (Join-Path $env:SystemRoot ('System32' + [char]92 + 'wscript.exe')) -ArgumentList @('"' + $hidden + '"')
    } else {
        Start-Process -FilePath $launcher -WorkingDirectory $newRoot
    }
}
"#
    .replace("__ZIP__", &q(&zip.to_string_lossy()))
    .replace("__PARENT__", &q(&parent.to_string_lossy()))
    .replace("__DEST__", &q(&dest.to_string_lossy()))
    .replace("__LAUNCHER__", &q(&launcher.to_string_lossy()))
    .replace("__OLD__", &q(&old_root.to_string_lossy()));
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
}
