//! RustyFiles 加载项（`--features addon`，独立版本线 0.1.0）专属入口与接口。
//!
//! 与日常 `main`（r0.xx 版本线）隔离：
//! - 二进制名 `agentdash.exe`（zip 顶层），只含免费核心；不含摄像头/麦克风桥代码与资源。
//! - 设置、token、授权状态、WebView2 缓存、日志全部放 `%APPDATA%\AgentDashAddon`
//!   （可用 `AGENTDASH_ADDON_DATA_DIR` 重定向），绝不放会被更新覆盖的版本目录。
//! - 自动更新关闭（交给 RustyFiles 商店管理）；开机自启默认关（运行值名独立，
//!   `--uninstall` 只清理自己的痕迹，绝不碰日常版 `AgentDash` / `AgentDashRust`）。
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::{OnceLock, RwLock};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use crate::config;

pub const RUN_VALUE_NAME: &str = "AgentDashRustyFilesAddon";
pub const OFFICIAL_PAGE_URL: &str = "https://aivaultpro.com/agentdash-download";
pub const OFFICIAL_APK_URL: &str = "https://aivaultpro.com/downloads/AgentDash.apk";
pub const SCHEDULED_TASK_NAME: &str = "AgentDashRustyFilesAddon";

fn now_ts() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

#[derive(Debug, Default, Clone)]
pub struct CliOptions {
    pub theme: Option<String>,
    pub lang: Option<String>,
    pub server: bool,
    pub onboarding: bool,
}

/// 解析参数：支持 `--theme dark` / `--theme=dark` 两种写法；未知参数一律静默忽略。
pub fn parse_cli(args: &[String]) -> CliOptions {
    let mut out = CliOptions::default();
    let mut i = 0usize;
    while i < args.len() {
        let a = args[i].as_str();
        let take_val = |i: &mut usize, key: &str| -> Option<String> {
            let arg = &args[*i];
            if arg == key {
                if *i + 1 < args.len() && !args[*i + 1].starts_with("--") {
                    *i += 1;
                    return Some(args[*i].clone());
                }
                None
            } else {
                arg.strip_prefix(&format!("{}=", key)).map(|s| s.to_string())
            }
        };
        if let Some(v) = take_val(&mut i, "--theme") {
            if matches!(v.as_str(), "light" | "dark" | "black" | "system") {
                out.theme = Some(v);
            }
        } else if let Some(v) = take_val(&mut i, "--lang") {
            let t = v.trim().to_ascii_lowercase();
            if t.starts_with("zh") || t.starts_with("en") {
                out.lang = Some(if t.starts_with("zh") { "zh-Hans".into() } else { "en".into() });
            }
        } else if a == "--server" {
            out.server = true;
        } else if a == "--onboarding" {
            out.onboarding = true;
        }
        // 未识别参数（含 --desktop-app 等日常版参数）静默忽略。
        i += 1;
    }
    out
}

// ---------- 引导完成标记（放在版本目录之外） ----------

fn onboarding_flag_path() -> PathBuf {
    config::addon_data_dir().join("onboarding_done.json")
}

pub fn onboarding_done() -> bool {
    fs::read_to_string(onboarding_flag_path()).ok()
        .and_then(|s| crate::json::parse(&s))
        .and_then(|v| v.get("done").and_then(|x| x.as_bool()))
        .unwrap_or(false)
}

pub fn set_onboarding_done(done: bool) {
    let dir = config::addon_data_dir();
    let _ = fs::create_dir_all(&dir);
    let body = format!("{{\"done\":{},\"at\":{}}}", done, now_ts());
    let tmp = dir.join("onboarding_done.tmp");
    if fs::write(&tmp, body).is_ok() {
        let _ = fs::rename(&tmp, onboarding_flag_path());
    }
}

// ---------- DWM 材质（glass → acrylic 回退；失败回退 solid） ----------

static APPLIED_MATERIAL: OnceLock<RwLock<String>> = OnceLock::new();

pub fn applied_material() -> String {
    APPLIED_MATERIAL.get_or_init(|| RwLock::new("solid".into()))
        .read().unwrap_or_else(|e| e.into_inner()).clone()
}

fn set_applied_material(m: &str) {
    *APPLIED_MATERIAL.get_or_init(|| RwLock::new("solid".into()))
        .write().unwrap_or_else(|e| e.into_inner()) = m.to_string();
}

/// 纯映射：请求材质 → (DWM backdrop 枚举值, 对外标识)。glass 明确回退 acrylic。
pub fn backdrop_value(effective_material: &str) -> (u32, &'static str) {
    match effective_material {
        "mica" => (2, "mica"),
        "acrylic" => (3, "acrylic"),
        "mica_alt" => (4, "mica_alt"),
        _ => (1, "solid"), // solid 与未知值一律 solid
    }
}

#[cfg(windows)]
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

/// 在窗口句柄上应用材质；返回实际生效的材质标识。
#[cfg(windows)]
pub fn apply_material(hwnd: isize, look: &crate::addon_look::LookState) -> String {
    use windows_sys::Win32::Foundation::{BOOL, HWND};
    #[link(name = "dwmapi")]
    extern "system" {
        fn DwmSetWindowAttribute(hwnd: HWND, dwAttribute: u32, pvAttribute: *const std::ffi::c_void, cbAttribute: u32) -> i32;
    }
    const DWMWA_USE_IMMERSIVE_DARK_MODE: u32 = 20;
    const DWMWA_SYSTEMBACKDROP_TYPE: u32 = 38;
    let eff = look.effective_material();
    let (code, label) = backdrop_value(&eff);
    unsafe {
        let h = hwnd as HWND;
        let dark: BOOL = if look.theme == "light" { 0 } else { 1 };
        let _ = DwmSetWindowAttribute(h, DWMWA_USE_IMMERSIVE_DARK_MODE,
            &dark as *const BOOL as *const std::ffi::c_void, std::mem::size_of::<BOOL>() as u32);
        let v: i32 = code as i32;
        let hr = DwmSetWindowAttribute(h, DWMWA_SYSTEMBACKDROP_TYPE,
            &v as *const i32 as *const std::ffi::c_void, std::mem::size_of::<i32>() as u32);
        if hr == 0 {
            set_applied_material(label);
            return label.to_string();
        }
        // 系统不支持该 backdrop（如旧版 Win10）：回退纯色 solid。
        let v_solid: i32 = 1;
        let _ = DwmSetWindowAttribute(h, DWMWA_SYSTEMBACKDROP_TYPE,
            &v_solid as *const i32 as *const std::ffi::c_void, std::mem::size_of::<i32>() as u32);
    }
    set_applied_material("solid");
    "solid".to_string()
}

#[cfg(not(windows))]
pub fn apply_material(_hwnd: isize, look: &crate::addon_look::LookState) -> String {
    let (_, label) = backdrop_value(&look.effective_material());
    set_applied_material(label);
    label.to_string()
}

/// 非窗口环境（单测 / HTTP 状态）下的期望生效材质名。
pub fn expected_material_label() -> String {
    let look = crate::addon_look::active();
    let (_, label) = backdrop_value(&look.effective_material());
    label.to_string()
}

// ---------- `--uninstall`：只做自清理并在 RustyFiles 超时前退出 ----------

#[cfg(windows)]
fn run_quiet(cmd: &str, args: &[&str]) -> (bool, String) {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    match std::process::Command::new(cmd)
        .args(args)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(std::process::Stdio::null())
        .output()
    {
        Ok(o) => {
            let s = String::from_utf8_lossy(&o.stdout).to_string()
                + &String::from_utf8_lossy(&o.stderr);
            (o.status.success(), s.chars().take(300).collect())
        }
        Err(e) => (false, e.to_string()),
    }
}

#[cfg(windows)]
fn signal_running_window_exit() {
    use windows_sys::Win32::System::Threading::{OpenEventW, SetEvent};
    const EVENT_MODIFY_STATE: u32 = 0x0002;
    unsafe {
        let name = wide("Local\\AgentDashAddonDesktopQuit");
        let h = OpenEventW(EVENT_MODIFY_STATE, 0, name.as_ptr());
        if h != 0 {
            SetEvent(h);
            windows_sys::Win32::Foundation::CloseHandle(h);
        }
    }
}

#[cfg(not(windows))]
fn signal_running_window_exit() {}

/// 直接走 Win32 注册表 API 删除本加载项自己的 HKCU Run 值（不依赖 reg.exe）。
/// 返回 (是否已不存在/删除成功, 备注)。只碰 `RUN_VALUE_NAME`，绝不碰日常版 `AgentDash`/`AgentDashRust`。
#[cfg(windows)]
fn remove_own_run_value() -> (bool, String) {
    use windows_sys::Win32::System::Registry::{
        RegCloseKey, RegOpenKeyExW, RegQueryValueExW, RegDeleteValueW, HKEY, HKEY_CURRENT_USER,
        KEY_READ, KEY_SET_VALUE, REG_SZ,
    };
    const SUBKEY: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
    let sub = wide(SUBKEY);
    let val = wide(RUN_VALUE_NAME);
    unsafe {
        let mut probe: HKEY = 0;
        if RegOpenKeyExW(HKEY_CURRENT_USER, sub.as_ptr(), 0, KEY_READ, &mut probe) != 0 {
            return (true, "run_key_absent".into());
        }
        let mut ty: u32 = 0;
        let mut size: u32 = 0;
        let q = RegQueryValueExW(probe, val.as_ptr(), std::ptr::null(), &mut ty, std::ptr::null_mut(), &mut size);
        RegCloseKey(probe);
        if q != 0 {
            return (true, "run_value_absent".into());
        }
        let mut key: HKEY = 0;
        if RegOpenKeyExW(HKEY_CURRENT_USER, sub.as_ptr(), 0, KEY_SET_VALUE, &mut key) != 0 {
            return (false, "run_key_open_denied".into());
        }
        let rc = RegDeleteValueW(key, val.as_ptr());
        RegCloseKey(key);
        if rc == 0 {
            let _ = (REG_SZ, size, ty);
            (true, "run_value_deleted".into())
        } else {
            (false, format!("reg_delete_failed({})", rc))
        }
    }
}

/// 同名计划任务是否存在：读 HKLM TaskCache\\Tree 下精确同名子键（只读查询，不执行任何程序）。
#[cfg(windows)]
fn own_scheduled_task_exists() -> bool {
    use windows_sys::Win32::System::Registry::{
        RegCloseKey, RegOpenKeyExW, HKEY, HKEY_LOCAL_MACHINE, KEY_READ,
    };
    let path = wide(&format!(
        "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Schedule\\TaskCache\\Tree\\{}",
        SCHEDULED_TASK_NAME));
    unsafe {
        let mut k: HKEY = 0;
        if RegOpenKeyExW(HKEY_LOCAL_MACHINE, path.as_ptr(), 0, KEY_READ, &mut k) == 0 {
            RegCloseKey(k);
            true
        } else {
            false
        }
    }
}

/// 卸载自清理：只撤销自己的 Run 启动项 / 同名计划任务并通知窗口退出。
/// 不删除 `%APPDATA%\AgentDashAddon` 数据目录（遵循 RustyFiles 卸载约定：文件夹外数据保留），
/// 把本次处理记录写进数据目录 `uninstall-last.json` 供核验。
pub fn run_uninstall() -> i32 {
    signal_running_window_exit();
    #[cfg(windows)]
    let (run_removed, task_removed, run_note, task_note) = {
        let (run_ok, run_msg) = remove_own_run_value();
        let (task_ok, task_msg) = if own_scheduled_task_exists() {
            let (ok, msg) = run_quiet("schtasks.exe", &["/Delete", "/TN", SCHEDULED_TASK_NAME, "/F"]);
            (ok, msg)
        } else {
            (true, "task_not_present".into())
        };
        (run_ok, task_ok, run_msg, task_msg)
    };
    #[cfg(not(windows))]
    let (run_removed, task_removed, run_note, task_note) = (true, true, String::new(), String::new());

    let dir = config::addon_data_dir();
    let _ = fs::create_dir_all(&dir);
    let ok = run_removed && task_removed;
    let rec = format!(
        "{{\"ok\":{},\"uninstall\":true,\"run_value\":{},\"run_removed\":{},\"run_note\":{},\"task_name\":{},\"task_removed\":{},\"task_note\":{},\"data_dir_kept\":true,\"data_dir\":{},\"ts\":{}}}",
        ok, crate::json::escape(RUN_VALUE_NAME), run_removed,
        crate::json::escape(&run_note), crate::json::escape(SCHEDULED_TASK_NAME), task_removed,
        crate::json::escape(&task_note), crate::json::escape(&dir.to_string_lossy()), now_ts());
    let path = dir.join("uninstall-last.json");
    let _ = fs::write(&path, &rec);
    println!("{}", rec);
    if ok { 0 } else { 1 }
}

// ---------- USB 安装手机 App ----------

fn find_adb() -> Option<PathBuf> {
    if let Ok(p) = std::env::var("AGENTDASH_ADDON_ADB") {
        if !p.trim().is_empty() && Path::new(&p).is_file() { return Some(PathBuf::from(p)); }
    }
    let exe_dir = std::env::current_exe().ok()
        .and_then(|p| p.parent().map(|x| x.to_path_buf())).unwrap_or_default();
    let bundled = exe_dir.join("platform-tools").join("adb.exe");
    if bundled.is_file() { return Some(bundled); }
    if let Some(paths) = std::env::var_os("PATH") {
        for d in std::env::split_paths(&paths) {
            let c = d.join("adb.exe");
            if c.is_file() { return Some(c); }
        }
    }
    None
}

#[cfg(windows)]
fn new_adb_cmd(adb: &Path) -> std::process::Command {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let mut c = std::process::Command::new(adb);
    c.creation_flags(CREATE_NO_WINDOW);
    if let Ok(p) = std::env::var("AGENTDASH_ADDON_ADB_PORT") {
        if !p.trim().is_empty() { c.env("ANDROID_ADB_SERVER_PORT", p.trim()); }
    }
    c
}

fn run_adb(adb: &Path, args: &[&str], timeout_secs: u64) -> (bool, String) {
    let dir = config::addon_data_dir().join("logs");
    let _ = fs::create_dir_all(&dir);
    let out_path = dir.join("adb-last.log");
    let f = match fs::File::create(&out_path) {
        Ok(f) => f,
        Err(e) => return (false, format!("log_open_failed: {}", e)),
    };
    let f2 = match f.try_clone() {
        Ok(f) => f,
        Err(e) => return (false, e.to_string()),
    };
    #[cfg(windows)]
    let mut cmd = new_adb_cmd(adb);
    #[cfg(not(windows))]
    let mut cmd = std::process::Command::new(adb);
    cmd.args(args).stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::from(f)).stderr(std::process::Stdio::from(f2));
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return (false, format!("spawn_failed: {}", e)),
    };
    let deadline = Instant::now() + Duration::from_secs(timeout_secs);
    loop {
        match child.try_wait() {
            Ok(Some(st)) => {
                let raw = fs::read_to_string(&out_path).unwrap_or_default();
                let tail: String = raw.chars().skip(raw.chars().count().saturating_sub(800)).collect();
                let _ = fs::remove_file(&out_path);
                return (st.success(), tail.trim().to_string());
            }
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    let _ = fs::remove_file(&out_path);
                    return (false, "adb_timeout".into());
                }
                std::thread::sleep(Duration::from_millis(200));
            }
            Err(e) => return (false, e.to_string()),
        }
    }
}

fn apk_valid(p: &Path) -> bool {
    let meta = match fs::metadata(p) { Ok(m) => m, Err(_) => return false };
    if meta.len() < 20_000 { return false; }
    match fs::read(p) {
        Ok(b) => b.len() >= 2 && b[0] == b'P' && b[1] == b'K',
        Err(_) => false,
    }
}

fn ensure_apk() -> Result<PathBuf, String> {
    if let Ok(p) = std::env::var("AGENTDASH_ADDON_APK") {
        if !p.trim().is_empty() {
            let pb = PathBuf::from(p);
            if apk_valid(&pb) { return Ok(pb); }
            return Err("custom_apk_invalid".into());
        }
    }
    let dir = config::addon_data_dir().join("downloads");
    let _ = fs::create_dir_all(&dir);
    let final_p = dir.join("AgentDash.apk");
    if apk_valid(&final_p) { return Ok(final_p); }
    let _ = fs::remove_file(&final_p);
    let tmp = dir.join("AgentDash.apk.part");
    let _ = fs::remove_file(&tmp);
    let url = std::env::var("AGENTDASH_ADDON_APK_URL").ok()
        .filter(|s| s.starts_with("http://") || s.starts_with("https://"))
        .unwrap_or_else(|| OFFICIAL_APK_URL.to_string());
    let (code, err) = crate::http_client::download(&url, &[], &tmp, 45);
    if code != 200 || !apk_valid(&tmp) {
        let _ = fs::remove_file(&tmp);
        return Err(format!("apk_download_failed(http={},err={})", code, err.chars().take(120).collect::<String>()));
    }
    fs::rename(&tmp, &final_p).map_err(|e| format!("apk_save_failed: {}", e))?;
    Ok(final_p)
}

pub fn usb_install_json(body: &str) -> String {
    let action = crate::json::parse(body)
        .and_then(|v| v.get("action").and_then(|x| x.as_str()).map(|s| s.to_string()))
        .unwrap_or_else(|| "check".into());
    let Some(adb) = find_adb() else {
        return "{\"ok\":false,\"error\":\"adb_not_found\",\"hint\":\"Install Android platform-tools or use QR download on the phone\",\"download_url\":\""
            .to_string() + OFFICIAL_APK_URL + "\"}";
    };
    let (dev_ok, _dev_out) = run_adb(&adb, &["devices"], 10);
    if action != "install" {
        let ready = apk_valid(&config::addon_data_dir().join("downloads").join("AgentDash.apk"))
            || std::env::var("AGENTDASH_ADDON_APK").map(|p| apk_valid(&PathBuf::from(p))).unwrap_or(false);
        return format!(
            "{{\"ok\":{},\"adb_found\":true,\"devices_ok\":{},\"apk_cached\":{},\"official_page\":{}}}",
            dev_ok, dev_ok as u8, ready as u8, crate::json::escape(OFFICIAL_PAGE_URL));
    }
    match ensure_apk() {
        Ok(apk) => {
            let s = apk.to_string_lossy().to_string();
            let (ok, out) = run_adb(&adb, &["install", "-r", &s], 60);
            format!("{{\"ok\":{},\"action\":\"install\",\"detail\":{}}}",
                ok, crate::json::escape(&out))
        }
        Err(e) => format!("{{\"ok\":false,\"error\":{}}}", crate::json::escape(&e)),
    }
}

// ---------- 状态与引导 API ----------

pub fn status_json() -> String {
    let auto = crate::tray::autostart_read();
    let mut urls: Vec<String> = Vec::new();
    for ip in crate::netinfo::info().hosts.split(',') {
        let t = ip.trim();
        if !t.is_empty() {
            urls.push(format!("http://{}:{}", t, config::port()));
        }
        if urls.len() >= 4 { break; }
    }
    let auto_on = auto.map(|v| !v.is_empty()).unwrap_or(false);
    format!(
        "{{\"ok\":true,\"addon\":true,\"version\":{},\"port\":{},\"onboarding_done\":{},\"autostart\":{},\"auto_update\":false,\"telemetry\":false,\"pro_camera_included\":false,\"pro_microphone_included\":false,\"urls\":[{}],\"official_page\":{},\"official_apk\":{}}}",
        crate::json::escape(&config::version()), config::port(), onboarding_done(),
        auto_on,
        urls.iter().map(|u| crate::json::escape(u)).collect::<Vec<_>>().join(","),
        crate::json::escape(OFFICIAL_PAGE_URL), crate::json::escape(OFFICIAL_APK_URL))
}

pub fn look_json() -> String {
    let look = crate::addon_look::active();
    look.summary_json(&applied_material())
}

pub fn onboarding_post(body: &str) -> String {
    let action = crate::json::parse(body)
        .and_then(|v| v.get("action").and_then(|x| x.as_str()).map(|s| s.to_string()))
        .unwrap_or_else(|| "complete".into());
    match action.as_str() {
        "complete" => { set_onboarding_done(true); "{\"ok\":true,\"onboarding_done\":true}".into() }
        "reset" => { set_onboarding_done(false); "{\"ok\":true,\"onboarding_done\":false}".into() }
        _ => "{\"ok\":false,\"error\":\"unknown_action\"}".into(),
    }
}

// ---------- 启动模式（加载项主进程） ----------

fn persist_initial_ui(look: &crate::addon_look::LookState, cli: &CliOptions) {
    let lang = cli.lang.as_deref().map(|l| if l.starts_with("zh") { "zh" } else { "en" })
        .unwrap_or_else(|| look.ui_lang());
    let theme = match cli.theme.as_deref().unwrap_or(&look.theme) {
        "light" => "light", _ => "dark",
    };
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).unwrap_or_else(|_| "{}".into());
    let patched = crate::json::set_string_field(&raw, "lang", lang);
    let patched = crate::json::set_string_field(&patched, "theme", theme);
    if let Some(p) = path.parent() { let _ = fs::create_dir_all(p); }
    let _ = fs::write(path, patched);
}

fn pick_free_port() -> u16 {
    if let Ok(v) = std::env::var("AGENTDASH_RUST_PORT") {
        if let Ok(p) = v.trim().parse::<u16>() { if p > 0 { return p; } }
    }
    for p in [config::ADDON_PORT, 18965, 28965, 38965, 15001] {
        if std::net::TcpListener::bind(("127.0.0.1", p)).is_ok() { return p; }
    }
    config::ADDON_PORT
}

#[cfg(windows)]
fn acquire_addon_mutex(name: &str) -> bool {
    use windows_sys::Win32::System::Threading::CreateMutexW;
    use windows_sys::Win32::Foundation::{GetLastError, ERROR_ALREADY_EXISTS, CloseHandle};
    unsafe {
        let h = CreateMutexW(std::ptr::null(), 1, wide(name).as_ptr());
        if h == 0 { return true; }
        if GetLastError() == ERROR_ALREADY_EXISTS {
            CloseHandle(h);
            return false;
        }
        // 句柄故意持有到进程退出（OS 回收）；这里存静态避免提前 CloseHandle。
        static KEEP: OnceLock<isize> = OnceLock::new();
        let _ = KEEP.set(h as isize);
        true
    }
}

#[cfg(not(windows))]
fn acquire_addon_mutex(_name: &str) -> bool { true }

/// 加载项入口（`#[cfg(feature = "addon")]` 下由 main 调用，不返回）。
pub fn run_addon_mode(args: &[String]) -> ! {
    let cli = parse_cli(args);
    let mutex_name = if cli.server { "Local\\AgentDashRustyFilesAddonServerMutex" } else { "Local\\AgentDashRustyFilesAddonMutex" };
    if !acquire_addon_mutex(mutex_name) {
        if !cli.server { crate::desktop::focus_existing(); }
        std::process::exit(0);
    }

    let data_dir = config::addon_data_dir();
    let _ = fs::create_dir_all(&data_dir);
    let _ = fs::create_dir_all(config::logs_dir());
    let _ = config::ensure_token();

    let mut look = crate::addon_look::load_from(&crate::addon_look::resolve_look_path())
        .unwrap_or_default();
    if let Some(t) = &cli.theme {
        if matches!(t.as_str(), "light" | "dark" | "black") { look.theme = t.clone(); }
    }
    if let Some(l) = &cli.lang { look.language = l.clone(); }
    crate::addon_look::set_active(look);
    // 运行时跟随 look.json（RustyFiles 改主题/语言/材质时原子替换该文件）。
    crate::addon_look::start_watcher(crate::addon_look::resolve_look_path());
    persist_initial_ui(&crate::addon_look::active(), &cli);

    let port = pick_free_port();
    config::set_runtime_port(port);

    // 免费核心后台采集（与 Pro 摄像头/语音、自动更新、诊断、Dock/托盘/看门狗无关的全部不启动）。
    crate::hwdata::start_watcher();
    crate::metrics::start_watchers();
    crate::memory::start();

    std::thread::Builder::new().name("discovery".into()).spawn(|| {
        let _ = crate::discovery::serve_addon();
    }).ok();

    std::thread::Builder::new().name("http-addon".into()).spawn(move || {
        if let Err(e) = crate::http::serve(port) {
            eprintln!("[addon] HTTP server failed: {}", e);
        }
    }).ok();

    // 等服务端口可连（最多 5s），避免窗口首屏连不上。
    let deadline = Instant::now() + Duration::from_secs(5);
    while Instant::now() < deadline {
        if std::net::TcpStream::connect(("127.0.0.1", port)).is_ok() { break; }
        std::thread::sleep(Duration::from_millis(80));
    }

    if cli.server {
        loop { std::thread::sleep(Duration::from_secs(3600)); }
    }
    std::process::exit(crate::desktop::run());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cli_parses_rustyfiles_args_and_ignores_unknown() {
        let args: Vec<String> = ["agentdash.exe", "--theme", "light", "--lang=zh-Hans",
            "--foo", "bar", "--totally-unknown", "--theme", "bad"].into_iter().map(String::from).collect();
        let c = parse_cli(&args);
        assert_eq!(c.theme.as_deref(), Some("light"));
        assert_eq!(c.lang.as_deref(), Some("zh-Hans"));
        assert!(!c.server);
        let b = parse_cli(&["x".into(), "--lang".into(), "en-US".into(), "--theme=system".into(), "--server".into()]);
        assert_eq!(b.lang.as_deref(), Some("en"));
        assert_eq!(b.theme.as_deref(), Some("system"));
        assert!(b.server);
    }

    #[test]
    fn glass_maps_to_acrylic_and_backdrop_codes_match_dwm() {
        assert_eq!(backdrop_value("glass"), (1, "solid")); // 调用方先过 effective_material
        assert_eq!(backdrop_value(&crate::addon_look::LookState { material: "glass".into(), ..Default::default() }.effective_material()), (3, "acrylic"));
        assert_eq!(backdrop_value("mica"), (2, "mica"));
        assert_eq!(backdrop_value("mica_alt"), (4, "mica_alt"));
        assert_eq!(backdrop_value("solid"), (1, "solid"));
    }

    #[test]
    fn official_urls_are_https_and_clean() {
        assert!(OFFICIAL_PAGE_URL.starts_with("https://") && !OFFICIAL_PAGE_URL.contains("127.0.0.1"));
        assert!(OFFICIAL_APK_URL.ends_with(".apk"));
    }
}
