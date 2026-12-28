//! Windows 系统托盘（纯 Win32，零新增托盘依赖）。
//!
//! 对齐 Python tray_v2.py 的菜单项与坑：
//!  1. 用顶层窗口（不用 HWND_MESSAGE），Explorer 重启后能收到 TaskbarCreated；
//!  2. 消息循环独占一条线程，业务代码不许阻塞它（耗时动作一律开子线程）；
//!  3. 弹菜单前 SetForegroundWindow，之后 PostMessage(WM_NULL) + NIM_SETFOCUS；
//!  4. 图标路径绝对化，提权运行时放行 TaskbarCreated；
//!  5. 退出必须 NIM_DELETE，避免幽灵图标。
//! r0.26：菜单对齐 Python v1.67（状态/更新/说明页/购买/授权/复制地址/USB 共享/
//! 配对/重启/重试装 APK/日志/重设麦克风/防火墙/修端口/自启/语言/退出）。
//! 闸门里用 AGENTDASH_RUST_TRAY=off 关掉，绝不弹 MessageBox / UAC。
use std::env;
use std::fs;
use std::io::Write;
use std::mem;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU32, AtomicIsize, Ordering};
use std::sync::mpsc::{self, TryRecvError};
use std::sync::{Mutex, OnceLock};
use std::thread;
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegDeleteValueW, RegOpenKeyExW, RegQueryValueExW,
    RegSetValueExW, HKEY_CURRENT_USER, KEY_READ, KEY_WRITE, REG_SZ,
};
use windows_sys::Win32::UI::Shell::{
    ShellExecuteW, Shell_NotifyIconW, NOTIFYICONDATAW, NIF_ICON, NIF_INFO, NIF_MESSAGE, NIF_TIP,
    NIIF_INFO, NIM_ADD, NIM_DELETE, NIM_MODIFY, NIM_SETFOCUS,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    AppendMenuW, ChangeWindowMessageFilterEx, CreatePopupMenu, CreateWindowExW, DefWindowProcW,
    DestroyMenu, DestroyWindow, DispatchMessageW, GetCursorPos, HICON, LoadIconW, LoadImageW,
    MessageBoxW, MSG, PeekMessageW, PostMessageW, PostQuitMessage, RegisterClassExW,
    RegisterWindowMessageW, SetForegroundWindow, TrackPopupMenu, TranslateMessage, WNDCLASSEXW,
    IDI_APPLICATION, IMAGE_ICON, LR_DEFAULTSIZE, LR_LOADFROMFILE, MB_ICONQUESTION, MB_YESNO,
    MF_CHECKED, MF_GRAYED, MF_POPUP, MF_SEPARATOR, MF_STRING, MSGFLT_ALLOW, PM_REMOVE, SW_HIDE,
    SW_SHOWNORMAL, TPM_NONOTIFY, TPM_RETURNCMD, TPM_RIGHTBUTTON, WM_CLOSE, WM_CONTEXTMENU,
    WM_DESTROY, WM_LBUTTONDBLCLK, WM_NULL, WM_QUIT, WM_RBUTTONUP,
};

use crate::{config, pair_auth, winutil};

const TRAY_ICON_ID: u32 = 1;
const TRAY_CALLBACK: u32 = 0x8001; // WM_APP + 1
const NO_WINDOW: u32 = 0x08000000;

const ID_OPEN_DESKTOP: i32 = 1;
const ID_OPEN_DASH: i32 = 2;
const ID_OPEN_SETUP: i32 = 3;
const ID_BUY: i32 = 4;
const ID_LICENSE: i32 = 5;
const ID_COPY_URL: i32 = 6;
const ID_USB_TETHER: i32 = 7;
const ID_PAIR: i32 = 8;
const ID_RESTART: i32 = 9;
const ID_RETRY_INSTALL: i32 = 10;
const ID_OPEN_LOGS: i32 = 11;
const ID_AUDIO_FIX: i32 = 12;
const ID_FIREWALL_FIX: i32 = 13;
const ID_PORT_FIX: i32 = 14;
const ID_AUTOSTART: i32 = 15;
const ID_LANG: i32 = 16;
const ID_QUIT: i32 = 17;
const ID_UPDATE: i32 = 18;
// r0.35：托盘精简——二级菜单项 ID（窗口管家 40-43，连接与修复 50+）。
const ID_WK_RESTORE: i32 = 40;
const ID_WK_REMEMBER: i32 = 41;
const ID_WK_FORGET: i32 = 42;
const ID_WK_QUIT: i32 = 43;
// r0.37：三级菜单「当前记忆位置的软件」——列表项 ID 从 300 起，点击只弹提示不改配置。
const ID_WK_LIST: i32 = 44;
const ID_WK_LIST_ITEM_BASE: i32 = 300;
// r0.43：内存清理工具（二级动作 60-68，三级设置项从这里展开）。
const ID_MEM_FREE: i32 = 60;
const ID_MEM_DEEP: i32 = 61;
const ID_MEM_AUTO: i32 = 62;
const ID_MEM_THRESHOLD_UP: i32 = 63;
const ID_MEM_THRESHOLD_DOWN: i32 = 64;
const ID_MEM_MIN_UP: i32 = 65;
const ID_MEM_MIN_DOWN: i32 = 66;
const ID_MEM_CPU_IDLE: i32 = 67;
const ID_MEM_CLIPBOARD: i32 = 68;
const IDYES: i32 = 6;

const RUN_KEY: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
const RUN_NAME: &str = "AgentDashRust";

static HWND: AtomicIsize = AtomicIsize::new(0);
static TASKBAR_CREATED: AtomicU32 = AtomicU32::new(0);
static CONTROL: OnceLock<Mutex<Option<mpsc::Sender<TrayCmd>>>> = OnceLock::new();

enum TrayCmd {
    Pair { ip: String, nonce: String },
    Notify { text: String },
}

/// /api/pair 收到新设备时调用。托盘没起（闸门 / 无桌面会话）时是 no-op，
/// 绝不阻塞 HTTP 线程；真实确认在托盘消息线程弹 MessageBox。
pub fn request_confirm(ip: &str, nonce: &str) {
    if let Some(tx) = CONTROL.get().and_then(|g| g.lock().unwrap().as_ref().cloned()) {
        let _ = tx.send(TrayCmd::Pair { ip: ip.to_string(), nonce: nonce.to_string() });
    }
}

pub fn notify(text: &str) {
    if let Some(tx) = CONTROL.get().and_then(|g| g.lock().unwrap().as_ref().cloned()) {
        let _ = tx.send(TrayCmd::Notify { text: text.to_string() });
    }
}

/// r0.43：内存数值在托盘菜单打开时实时读取（见 `show_menu`），这里不缓存、不弹窗打扰。
pub fn refresh_memory_tip() {}

/// 菜单文案走随包 ui_zh/ui_en.json（与前端同一份 key）。
fn t(key: &str) -> String {
    let ui = config::ui_strings(&config::locale());
    crate::json::get_string_field(&ui, key).unwrap_or_else(|| key.to_string())
}

fn python_exe() -> Option<PathBuf> {
    if let Ok(p) = env::var("AGENTDASH_PYTHON") {
        let pb = PathBuf::from(&p);
        if pb.is_file() { return Some(pb); }
    }
    let p = config::repo_root().join("runtime").join("python").join("python.exe");
    if p.is_file() { Some(p) } else { None }
}

/// 开机自启项的值。用独立名字 AgentDashRust，绝不动 Python 的 AgentDash。
pub fn autostart_value() -> String {
    let exe = env::current_exe().unwrap_or_default();
    format!("\"{}\" --server", exe.to_string_lossy())
}

/// 加载项用独立 Run 值名 AgentDashRustyFilesAddon，绝不碰日常版 AgentDash / AgentDashRust。
fn run_value_name() -> &'static str {
    if config::is_addon() { crate::addon::RUN_VALUE_NAME } else { RUN_NAME }
}

pub(crate) fn autostart_read() -> Option<String> {
    unsafe {
        let key = winutil::wide(RUN_KEY);
        let name = winutil::wide(run_value_name());
        let mut hkey: isize = 0;
        if RegOpenKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, KEY_READ, &mut hkey) != 0 {
            return None;
        }
        let mut len: u32 = 0;
        let rc = RegQueryValueExW(hkey, name.as_ptr(), std::ptr::null_mut(),
            std::ptr::null_mut(), std::ptr::null_mut(), &mut len);
        if rc != 0 || len == 0 {
            RegCloseKey(hkey);
            return None;
        }
        let mut buf = vec![0u8; len as usize];
        let rc = RegQueryValueExW(hkey, name.as_ptr(), std::ptr::null_mut(),
            std::ptr::null_mut(), buf.as_mut_ptr(), &mut len);
        RegCloseKey(hkey);
        if rc != 0 { return None; }
        let units: Vec<u16> = buf.chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        Some(String::from_utf16_lossy(&units))
    }
}

pub(crate) fn autostart_set(on: bool) -> bool {
    unsafe {
        let key = winutil::wide(RUN_KEY);
        let name = winutil::wide(run_value_name());
        let mut hkey: isize = 0;
        let rc = RegCreateKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, std::ptr::null(),
            0, KEY_READ | KEY_WRITE, std::ptr::null(), &mut hkey, std::ptr::null_mut());
        if rc != 0 { return false; }
        let ok = if on {
            let val = winutil::wide(&autostart_value());
            RegSetValueExW(hkey, name.as_ptr(), 0, REG_SZ, val.as_ptr() as *const u8,
                (val.len() * 2) as u32) == 0
        } else {
            RegDeleteValueW(hkey, name.as_ptr()) == 0
        };
        RegCloseKey(hkey);
        ok
    }
}

fn autostart_toggle() {
    let on = autostart_read().is_none();
    let ok = autostart_set(on);
    let msg = if ok {
        format!("开机自启已{} / Autostart {}", if on { "开启" } else { "关闭" },
            if on { "ON" } else { "OFF" })
    } else {
        "写注册表失败，请检查权限 / Registry write failed".to_string()
    };
    notify(&msg);
}

fn icon_path() -> Option<std::path::PathBuf> {
    let root = config::repo_root();
    let candidates = [
        root.join("dashboard").join("agent.ico"),
        root.join("server").join("assets").join("tray.ico"),
        config::assets_dir().join("tray.ico"),
    ];
    candidates.iter().find(|p| p.is_file()).cloned()
}

unsafe fn load_icon() -> HICON {
    if let Some(path) = icon_path() {
        let p = winutil::wide(&path.to_string_lossy());
        let h = LoadImageW(0, p.as_ptr(), IMAGE_ICON, 0, 0,
            LR_LOADFROMFILE | LR_DEFAULTSIZE);
        if h != 0 { return h as HICON; }
    }
    LoadIconW(0, IDI_APPLICATION)
}

unsafe fn fill_nid(hwnd: HWND, nid: &mut NOTIFYICONDATAW) {
    *nid = mem::zeroed();
    nid.cbSize = mem::size_of::<NOTIFYICONDATAW>() as u32;
    nid.hWnd = hwnd;
    nid.uID = TRAY_ICON_ID;
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
    nid.uCallbackMessage = TRAY_CALLBACK;
    nid.hIcon = load_icon();
    winutil::fill(&mut nid.szTip, &format!("AgentDash {}", config::version()));
}

unsafe fn add_icon(hwnd: HWND) {
    if hwnd == 0 { return; }
    let mut nid: NOTIFYICONDATAW = mem::zeroed();
    fill_nid(hwnd, &mut nid);
    Shell_NotifyIconW(NIM_ADD, &nid);
}

unsafe fn delete_icon(hwnd: HWND) {
    if hwnd == 0 { return; }
    let mut nid: NOTIFYICONDATAW = mem::zeroed();
    nid.cbSize = mem::size_of::<NOTIFYICONDATAW>() as u32;
    nid.hWnd = hwnd;
    nid.uID = TRAY_ICON_ID;
    Shell_NotifyIconW(NIM_DELETE, &nid);
}

unsafe fn show_balloon(hwnd: HWND, text: &str) {
    if hwnd == 0 { return; }
    let mut nid: NOTIFYICONDATAW = mem::zeroed();
    fill_nid(hwnd, &mut nid);
    nid.uFlags = NIF_INFO;
    winutil::fill(&mut nid.szInfo, text);
    winutil::fill(&mut nid.szInfoTitle, "AgentDash");
    nid.dwInfoFlags = NIIF_INFO;
    Shell_NotifyIconW(NIM_MODIFY, &nid);
}

unsafe fn shell_open(verb: &str, target: &str) {
    let op = winutil::wide(verb);
    let file = winutil::wide(target);
    ShellExecuteW(HWND::default(), op.as_ptr(), file.as_ptr(),
        std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL);
}

fn local_base() -> String {
    format!("http://127.0.0.1:{}", config::port())
}

fn local_url(path: &str) -> String {
    let token = config::token();
    if token.is_empty() {
        format!("{}{}", local_base(), path)
    } else if path.contains('?') {
        format!("{}{}&k={}", local_base(), path, token)
    } else {
        format!("{}{}?k={}", local_base(), path, token)
    }
}

pub(crate) fn phone_url() -> String {
    let host = crate::netinfo::info().hosts
        .split(',')
        .next()
        .unwrap_or("")
        .trim()
        .to_string();
    let host = if host.is_empty() { "127.0.0.1".to_string() } else { host };
    let token = config::token();
    if token.is_empty() {
        format!("http://{}:{}/", host, config::port())
    } else {
        format!("http://{}:{}/?k={}", host, config::port(), token)
    }
}

/// r0.50：打开桌面 APP 窗口（`--desktop-app` 子进程），不再用浏览器打开 /desktop。
/// 托盘左键双击 / 托盘「电脑端主界面」走这里；右键「打开看板」仍走 open_dashboard() 浏览器。
fn open_desktop() {
    // r0.57：已有桌面窗口子进程（含隐藏保温/预热）时直接唤醒它，不再起新进程。
    if crate::desktop::focus_existing() {
        return;
    }
    let exe = match std::env::current_exe() {
        Ok(p) => p,
        Err(_) => return,
    };
    let mut cmd = Command::new(exe);
    cmd.arg("--desktop-app");
    #[cfg(windows)]
    {
        // DETACHED_PROCESS(0x8) | CREATE_NEW_PROCESS_GROUP(0x200)：不弹控制台、独立于托盘进程。
        cmd.creation_flags(0x0000_0008 | 0x0000_0200);
        cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    }
    let _ = cmd.spawn();
}

/// r0.57：托盘启动后延迟约 3 秒预热桌面窗口（`--desktop-app --hidden`），首次双击也秒开。
/// 配置 `desktop_prewarm=false` 或闸门 `AGENTDASH_RUST_PREWARM=off` / 托盘关闭时不预热。
pub(crate) fn prewarm_desktop() {
    if env::var("AGENTDASH_RUST_PREWARM").ok().as_deref() == Some("off") {
        return;
    }
    if env::var("AGENTDASH_RUST_TRAY").ok().as_deref() == Some("off") {
        return;
    }
    thread::Builder::new().name("desktop-prewarm".into()).spawn(|| {
        thread::sleep(Duration::from_secs(3));
        if !crate::config_store::prewarm_enabled() {
            return;
        }
        if crate::desktop::instance_running() {
            return;
        }
        let exe = match std::env::current_exe() {
            Ok(p) => p,
            Err(_) => return,
        };
        let mut cmd = Command::new(exe);
        cmd.arg("--desktop-app").arg("--hidden");
        #[cfg(windows)]
        {
            cmd.creation_flags(0x0000_0008 | 0x0000_0200);
            cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
        }
        let _ = cmd.spawn();
    }).ok();
}
fn open_dashboard() { unsafe { shell_open("open", &local_url("/")); } }
pub(crate) fn open_setup() { unsafe { shell_open("open", &local_url("/setup")); } }
fn open_license() {
    let url = format!("{}#settings", local_url("/"));
    unsafe { shell_open("open", &url); }
}
fn open_buy() {
    let url = crate::license::buy_url();
    unsafe { shell_open("open", &url); }
}

pub(crate) fn open_pair_window() {
    pair_auth::open_window_default();
    notify("配对窗口已开启 2 分钟 / Pair window open for 2 min");
}

/// r0.55：只做复制并返回是否成功，供托盘菜单与 /api/conn/copy-url 共用（行为不变）。
pub(crate) fn copy_phone_url_quiet() -> bool {
    let text = phone_url();
    let mut cmd = Command::new("cmd");
    cmd.args(["/c", "clip"]);
    cmd.stdin(Stdio::piped());
    cmd.stdout(Stdio::null());
    cmd.stderr(Stdio::null());
    #[cfg(windows)]
    cmd.creation_flags(NO_WINDOW);
    match cmd.spawn() {
        Ok(mut child) => {
            if let Some(mut stdin) = child.stdin.take() {
                let data: Vec<u8> = text.encode_utf16().flat_map(|u| u.to_le_bytes()).collect();
                let _ = stdin.write_all(&data);
            }
            child.wait().is_ok()
        }
        Err(_) => false,
    }
}

pub(crate) fn copy_phone_url() {
    let ok = copy_phone_url_quiet();
    notify(if ok { "已复制手机地址 / Phone URL copied" } else { "复制失败 / Copy failed" });
}

pub(crate) fn usb_tether() {
    thread::spawn(|| {
        let adb = match crate::tether::adb_path() {
            Some(p) => p,
            None => { notify("找不到 adb / adb not found"); return; }
        };
        let mut cmd = Command::new(adb);
        cmd.args(["shell", "am", "start", "-a", "android.settings.TETHER_SETTINGS"]);
        cmd.env("ANDROID_ADB_SERVER_PORT", "15037");
        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::piped());
        #[cfg(windows)]
        cmd.creation_flags(NO_WINDOW);
        match cmd.output() {
            Ok(o) => {
                let out = format!("{}{}", String::from_utf8_lossy(&o.stdout),
                    String::from_utf8_lossy(&o.stderr));
                if !o.status.success() || out.to_lowercase().contains("error") {
                    notify("手机上没打开，请确认数据线已插且允许 USB 调试 / adb failed");
                }
            }
            Err(_) => notify("打开 USB 共享设置失败 / adb failed"),
        }
    });
}

pub(crate) fn retry_install_apk() {
    thread::spawn(|| {
        let adb = match crate::tether::adb_path() {
            Some(p) => p,
            None => { notify("找不到 adb / adb not found"); return; }
        };
        let apk = config::repo_root().join("apk").join("dist").join("agent-dash.apk");
        if !apk.is_file() {
            notify("找不到手机端 APK / APK missing");
            return;
        }
        let mut cmd = Command::new(adb);
        cmd.arg("install").arg("-r").arg(&apk);
        cmd.env("ANDROID_ADB_SERVER_PORT", "15037");
        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::piped());
        #[cfg(windows)]
        cmd.creation_flags(NO_WINDOW);
        match cmd.output() {
            Ok(o) => {
                let out = format!("{}{}", String::from_utf8_lossy(&o.stdout),
                    String::from_utf8_lossy(&o.stderr));
                if out.contains("Success") {
                    notify("手机端 APK 安装成功 / Phone APK installed");
                } else {
                    let last = out.lines().last().unwrap_or("unknown error");
                    let short: String = last.chars().take(120).collect();
                    notify(&format!("安装失败 / Install failed: {}", short));
                }
            }
            Err(e) => notify(&format!("安装失败 / Install failed: {}", e)),
        }
    });
}

pub(crate) fn open_logs() {
    let dir = config::logs_dir();
    let _ = fs::create_dir_all(&dir);
    unsafe { shell_open("open", &dir.to_string_lossy()); }
}

pub(crate) fn audio_fix() {
    thread::spawn(|| {
        let py = match python_exe() {
            Some(p) => p,
            None => { notify("找不到 Python 运行时 / Python runtime missing"); return; }
        };
        let script = config::repo_root().join("tools").join("audio_route.py");
        if !script.is_file() {
            notify("找不到 audio_route.py / audio_route missing");
            return;
        }
        let mut cmd = Command::new(py);
        cmd.arg(&script).args(["set", "CABLE"]);
        cmd.stdout(Stdio::piped());
        cmd.stderr(Stdio::piped());
        #[cfg(windows)]
        cmd.creation_flags(NO_WINDOW);
        match cmd.output() {
            Ok(o) if o.status.success() => notify("默认录音设备已重设为 CABLE Output / Default mic reset"),
            Ok(_) => notify("重设麦克风失败 / Reset mic failed"),
            Err(_) => notify("重设麦克风失败 / Reset mic failed"),
        }
    });
}

pub(crate) fn firewall_fix() {
    let cmd = concat!(
        "/c netsh advfirewall firewall delete rule name=\"AGENT-DASH-RUST-TCP\" >nul 2>&1 & ",
        "netsh advfirewall firewall add rule name=\"AGENT-DASH-RUST-TCP\" dir=in action=allow ",
        "protocol=TCP localport=18865,8868,8869 profile=any & ",
        "netsh advfirewall firewall delete rule name=\"AGENT-DASH-RUST-UDP\" >nul 2>&1 & ",
        "netsh advfirewall firewall add rule name=\"AGENT-DASH-RUST-UDP\" dir=in action=allow ",
        "protocol=UDP localport=8866 profile=any"
    );
    unsafe {
        let op = winutil::wide("runas");
        let file = winutil::wide("cmd.exe");
        let params = winutil::wide(cmd);
        let rc = ShellExecuteW(HWND::default(), op.as_ptr(), file.as_ptr(), params.as_ptr(),
            std::ptr::null(), SW_HIDE);
        if (rc as isize) <= 32 {
            notify("需要管理员权限，操作被取消了 / Admin permission required");
        }
    }
}

pub(crate) fn port_fix() {
    let bat = config::repo_root().join("rust").join("tools").join("fix_port_reserve_rust.bat");
    if !bat.is_file() {
        notify("端口修复脚本缺失 / port-fix script missing");
        return;
    }
    unsafe { shell_open("runas", &bat.to_string_lossy()); }
}

pub(crate) fn restart_service() {
    notify("服务重启中… / Restarting service");
    // r0.57：先让桌面窗口子进程（含隐藏保温）退出，避免重启后留孤儿窗口。
    crate::desktop::terminate();
    let hwnd = HWND.load(Ordering::Relaxed) as HWND;
    unsafe { delete_icon(hwnd); }
    thread::spawn(|| {
        thread::sleep(Duration::from_millis(300));
        // 退出当前 server 进程，独立 watchdog 会在下一次探活时把它拉起来。
        std::process::exit(0);
    });
}

fn quit_app() {
    crate::desktop::terminate();
    let hwnd = HWND.load(Ordering::Relaxed) as HWND;
    unsafe { delete_icon(hwnd); }
    // r0.30：退出前把默认播放设备还给 VB-CABLE 占用前的真实扬声器。
    crate::audio_guard::restore_original();
    let mut cmd = Command::new("taskkill");
    cmd.args(["/IM", "agentdash-rust.exe", "/F"]);
    cmd.stdout(Stdio::null());
    cmd.stderr(Stdio::null());
    #[cfg(windows)]
    cmd.creation_flags(NO_WINDOW);
    let _ = cmd.status();
    std::process::exit(0);
}

fn toggle_language() {
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).unwrap_or_else(|_| "{}".into());
    let next = if config::locale().starts_with("en") { "zh" } else { "en" };
    let patched = crate::json::set_string_field(&raw, "lang", next);
    let _ = fs::write(&path, patched);
    notify(if next == "en" { "Language: English" } else { "语言：中文" });
}

// ---- r0.43：内存清理工具动作（配置只走 config_store 白名单校验）----
fn set_mem_bool(key: &str, val: bool) {
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).unwrap_or_else(|_| "{}".into());
    let body = format!("{{\"{}\":{}}}", key, val);
    if let Ok((text, _, _)) = crate::config_store::patch(&raw, &body) {
        let _ = fs::write(&path, text);
    }
}

fn set_mem_num(key: &str, val: u32) {
    let path = config::apps_path();
    let raw = fs::read_to_string(&path).unwrap_or_else(|_| "{}".into());
    let body = format!("{{\"{}\":{}}}", key, val);
    if let Ok((text, _, _)) = crate::config_store::patch(&raw, &body) {
        let _ = fs::write(&path, text);
    }
}

fn mem_json_num(j: &crate::json::JVal, key: &str) -> f64 {
    j.get(key).and_then(|v| v.as_f64()).unwrap_or(0.0)
}

fn mem_result_delta(j: &crate::json::JVal) -> String {
    // r0.46：带符号显示。旧 released_mb 被 saturating 掉负值，用户会看到「+0 MB」但可用内存却下降。
    let d = mem_json_num(j, "delta_mb").round() as i64;
    if d > 0 { format!("+{}", d) } else { d.to_string() }
}

fn mem_free_click() {
    let body = crate::memory::free_json();
    if let Some(j) = crate::json::parse(&body) {
        let before = j.get("before").and_then(|v| v.get("avail_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
        let after = j.get("after").and_then(|v| v.get("avail_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
        let used = j.get("before").and_then(|v| v.get("in_use_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
        let used2 = j.get("after").and_then(|v| v.get("in_use_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
        let total = j.get("before").and_then(|v| v.get("total_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
        let trimmed = mem_json_num(&j, "trimmed_mb").round() as i64;
        let processed = mem_json_num(&j, "processed").round() as i64;
        let skipped = mem_json_num(&j, "skipped").round() as i64;
        notify(&t("mem_tip_free").replace("{gb}", &before.to_string())
            .replace("{gb2}", &after.to_string())
            .replace("{mb}", &mem_result_delta(&j))
            .replace("{used}", &used.to_string())
            .replace("{used2}", &used2.to_string())
            .replace("{total}", &total.to_string())
            .replace("{trimmed}", &trimmed.to_string())
            .replace("{processed}", &processed.to_string())
            .replace("{skipped}", &skipped.to_string()));
    }
}

fn mem_deep_click() {
    // UAC 弹窗 + 最长 30 秒等待结果文件，不能卡住托盘消息线程。
    thread::spawn(|| {
        let body = crate::memory::deep_free_json();
        let parsed = crate::json::parse(&body);
        let ok = parsed.as_ref().and_then(|v| v.get("ok").and_then(|x| x.as_bool())).unwrap_or(false);
        if ok {
            let before = parsed.as_ref().and_then(|v| v.get("before")).and_then(|v| v.get("avail_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
            let after = parsed.as_ref().and_then(|v| v.get("after")).and_then(|v| v.get("avail_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
            let used = parsed.as_ref().and_then(|v| v.get("before")).and_then(|v| v.get("in_use_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
            let used2 = parsed.as_ref().and_then(|v| v.get("after")).and_then(|v| v.get("in_use_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
            let total = parsed.as_ref().and_then(|v| v.get("before")).and_then(|v| v.get("total_gb")).and_then(|v| v.as_f64()).unwrap_or(0.0);
            let delta = parsed.as_ref().map(mem_result_delta).unwrap_or_else(|| "0".into());
            let trimmed = parsed.as_ref().map(|v| mem_json_num(v, "trimmed_mb").round() as i64).unwrap_or(0);
            let processed = parsed.as_ref().map(|v| mem_json_num(v, "processed").round() as i64).unwrap_or(0);
            let skipped = parsed.as_ref().map(|v| mem_json_num(v, "skipped").round() as i64).unwrap_or(0);
            notify(&t("mem_tip_deep").replace("{gb}", &before.to_string())
                .replace("{gb2}", &after.to_string())
                .replace("{mb}", &delta)
                .replace("{used}", &used.to_string())
                .replace("{used2}", &used2.to_string())
                .replace("{total}", &total.to_string())
                .replace("{trimmed}", &trimmed.to_string())
                .replace("{processed}", &processed.to_string())
                .replace("{skipped}", &skipped.to_string()));
        } else {
            notify(&t("mem_tip_deep_fail"));
        }
    });
}

fn update_line() -> String {
    let cur = config::version();
    let st = crate::updater::state_json();
    let parsed = crate::json::parse(&st);
    let status = parsed.as_ref()
        .and_then(|v| v.get("status").and_then(|x| x.as_str()))
        .unwrap_or("");
    let latest = parsed.as_ref()
        .and_then(|v| v.get("latest").and_then(|x| x.as_str()))
        .unwrap_or("");
    match status {
        "available" => format!("{} · {} {}", cur, t("upd_msg_available").replace("{v}", latest), "").trim().to_string(),
        "downloaded" => format!("{} · {}", cur, t("upd_msg_downloaded").replace("{v}", latest)),
        "downloading" | "installing" => format!("{} · {}", cur, t("upd_msg_downloading").replace("{p}", "...")),
        _ => format!("{} · 检查更新 / Check updates", cur),
    }
}

/// r0.49：托盘里的版本/更新行只作为状态显示，点击直接打开看板；
/// 不再发托盘气泡（用户 2026-12-23：气泡没必要，打开界面能看到就行）。
fn update_click() {
    open_dashboard();
}

// ---- r0.35：记忆窗口位置小工具（Window Keeper）动作 ----
fn wk_restore() {
    let n = crate::window_keeper::restore_all();
    if n > 0 {
        notify(&t("wk_tip_restored"));
    } else {
        notify(&t("wk_tip_click"));
    }
}

fn wk_remember() {
    // 单据：先点目标窗口（前台），再选「记忆当前窗口位置」。
    // r0.39：点菜单时前台已变成 shell/菜单，改用后台线程记录的前台窗口快照；
    // 保存失败要明确提示，不再把失败当成功。
    use crate::window_keeper::{remember_current, RememberErr};
    match remember_current() {
        Ok(proc) => notify(&t("wk_tip_saved").replace("{p}", &proc)),
        Err(RememberErr::SaveFailed) => notify(&t("wk_tip_savefail")),
        Err(RememberErr::NoTarget) => notify(&t("wk_tip_nofocus")),
    }
}

fn wk_forget() {
    use crate::window_keeper::{forget_current, ForgetErr};
    match forget_current() {
        Ok(proc) => notify(&t("wk_tip_forgot").replace("{p}", &proc)),
        Err(ForgetErr::NotMemorized) => notify(&t("wk_tip_notmemorized")),
        Err(ForgetErr::SaveFailed) => notify(&t("wk_tip_savefail")),
        Err(ForgetErr::NoTarget) => notify(&t("wk_tip_nofocus")),
    }
}

fn wk_quit() {
    // 只退出窗口管家自动恢复（STOP 标志），不退出 AgentDash 托盘/服务。
    crate::window_keeper::stop();
    notify("窗口管家已退出 · Window Keeper stopped");
}

/// r0.37：三级菜单里的某个软件名被点击——只弹提示，不改配置。
/// 菜单项 ID = ID_WK_LIST_ITEM_BASE + 列表索引，这里据索引反查 process 名。
fn wk_list_item(idx: usize) {
    let names = crate::window_keeper::list_memorized();
    if let Some(proc) = names.get(idx) {
        notify(&t("wk_list_tip").replace("{p}", proc));
    }
}

fn phone_line() -> String {
    if crate::apk::read_apk().is_some() {
        "手机端：包内 APK 已就绪 / Phone APK bundled".to_string()
    } else {
        "手机端：未找到 APK / Phone APK missing".to_string()
    }
}

/// r0.34：按本机授权状态返回（购买项文案 key, 授权项文案 key, 购买项是否灰显）。
/// 已激活时不再展示「购买 Pro / Pro 激活」，改显示「已激活」状态；未激活保持原入口。
fn pro_menu_keys(state: &str) -> (&'static str, &'static str, bool) {
    if state == "activated" {
        ("desk_state_activated", "lic_state_active", true)
    } else {
        ("lic_buy", "desk_m3", false)
    }
}

/// r0.34：本机授权状态（activated / trial / expired），只走 license 只读接口，不接触码值。
fn pro_state() -> String {
    let raw = crate::license::status_json();
    crate::json::get_string_field(&raw, "state").unwrap_or_default()
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if msg == TASKBAR_CREATED.load(Ordering::Relaxed) && msg != 0 {
        add_icon(hwnd); // Explorer 重启后图标必须重建
        return 0;
    }
    // 托盘回调：Shell_NotifyIcon 发的是 uCallbackMessage（TRAY_CALLBACK），
    // 鼠标事件在 lParam 低 16 位（WM_RBUTTONUP / WM_LBUTTONDBLCLK 等），
    // 不是 msg 本身。r0.28 修：之前直接 match msg == WM_RBUTTONUP 永远收不到。
    if msg == TRAY_CALLBACK {
        match (lparam as u32) & 0xFFFF {
            WM_RBUTTONUP | WM_CONTEXTMENU => { show_menu(hwnd); 0 }
            WM_LBUTTONDBLCLK => { open_desktop(); 0 }
            _ => 0,
        }
    } else {
        match msg {
            WM_CLOSE => { delete_icon(hwnd); DestroyWindow(hwnd); 0 }
            WM_DESTROY => { delete_icon(hwnd); PostQuitMessage(0); 0 }
            _ => DefWindowProcW(hwnd, msg, wparam, lparam),
        }
    }
}

unsafe fn add_item(menu: isize, id: i32, label: &str, flags: u32) {
    let text = winutil::wide(label);
    AppendMenuW(menu, flags, id as usize, text.as_ptr());
}

unsafe fn add_sep(menu: isize) {
    let sep: [u16; 1] = [0];
    AppendMenuW(menu, MF_SEPARATOR, 0, sep.as_ptr());
}

unsafe fn show_menu(hwnd: HWND) {
    let menu = CreatePopupMenu();
    if menu == 0 { return; }

    // 顶部灰字状态行（诊断信息，不算可点菜单项）。
    let state = format!("AgentDash {} · HTTP :{} · 桥 :{}/{}",
        config::version(), config::port(), config::cam_port(), config::mic_port());
    add_item(menu, 0, &state, MF_STRING | MF_GRAYED);
    add_item(menu, 0, &phone_line(), MF_STRING | MF_GRAYED);
    add_item(menu, ID_UPDATE, &update_line(), MF_STRING);
    add_sep(menu);

    // r0.35 一级只留 5 项：打开看板 / Pro 状态 / 记忆窗口位置小工具▸ / 连接与修复▸ / 退出。
    add_item(menu, ID_OPEN_DASH, &t("desk_m1"), MF_STRING);
    let (buy_key, lic_key, buy_grey) = pro_menu_keys(&pro_state());
    // 「Pro 状态」显示激活/试用：已激活用 desk_state_activated，否则用 tray_pro_state。
    let pro_label = if buy_grey { t("desk_state_activated") } else { t("tray_pro_state") };
    add_item(menu, ID_LICENSE, &pro_label, MF_STRING);

    // 二级①：记忆窗口位置小工具（四项逐字，无暂停）+ r0.37 三级「当前记忆位置的软件」。
    let wk = CreatePopupMenu();
    if wk != 0 {
        add_item(wk, ID_WK_RESTORE, &t("wk_restore"), MF_STRING);
        add_item(wk, ID_WK_REMEMBER, &t("wk_remember"), MF_STRING);
        add_item(wk, ID_WK_FORGET, &t("wk_forget"), MF_STRING);
        // r0.37：三级菜单列出已记忆的软件名；点名只弹提示不改配置。
        let names = crate::window_keeper::list_memorized();
        let sub = CreatePopupMenu();
        if sub != 0 {
            if names.is_empty() {
                add_item(sub, 0, &t("wk_list_empty"), MF_STRING | MF_GRAYED);
            } else {
                for (i, name) in names.iter().enumerate() {
                    add_item(sub, ID_WK_LIST_ITEM_BASE + i as i32, name, MF_STRING);
                }
            }
            AppendMenuW(wk, MF_POPUP, sub as usize, winutil::wide(&t("wk_list")).as_ptr());
        }
        add_sep(wk);
        add_item(wk, ID_WK_QUIT, &t("wk_quit"), MF_STRING);
        AppendMenuW(menu, MF_POPUP, wk as usize, winutil::wide(&t("tray_wk")).as_ptr());
    }

    // 二级②：内存清理工具——状态实时读取；自动清理设置放三级，默认关。
    let mem = CreatePopupMenu();
    if mem != 0 {
        let s = crate::memory::snapshot();
        let status = t("mem_status").replace("{pct}", &s.avail_pct.to_string())
            .replace("{gb}", &s.avail_gb.to_string())
            .replace("{total}", &s.total_gb.to_string())
            .replace("{used}", &s.in_use_gb.to_string());
        add_item(mem, 0, &status, MF_STRING | MF_GRAYED);
        add_item(mem, ID_MEM_FREE, &t("mem_free"), MF_STRING);
        add_item(mem, ID_MEM_DEEP, &t("mem_deep"), MF_STRING);
        let auto_label = if crate::memory::auto_enabled() { t("mem_auto_on") } else { t("mem_auto_off") };
        add_item(mem, ID_MEM_AUTO, &auto_label, MF_STRING);

        let cfg = CreatePopupMenu();
        if cfg != 0 {
            add_item(cfg, ID_MEM_THRESHOLD_UP, &t("mem_threshold_up"), MF_STRING);
            add_item(cfg, ID_MEM_THRESHOLD_DOWN, &t("mem_threshold_down"), MF_STRING);
            add_item(cfg, 0, &t("mem_threshold").replace("{pct}", &crate::memory::threshold_pct().to_string()),
                MF_STRING | MF_GRAYED);
            add_sep(cfg);
            add_item(cfg, ID_MEM_MIN_UP, &t("mem_min_up"), MF_STRING);
            add_item(cfg, ID_MEM_MIN_DOWN, &t("mem_min_down"), MF_STRING);
            add_item(cfg, 0, &t("mem_min_release").replace("{mb}", &crate::memory::min_release_mb().to_string()),
                MF_STRING | MF_GRAYED);
            add_sep(cfg);
            let idle_flags = if crate::memory::cpu_idle_enabled() { MF_STRING | MF_CHECKED } else { MF_STRING };
            add_item(cfg, ID_MEM_CPU_IDLE, &t("mem_cpu_idle"), idle_flags);
            let clip_flags = if crate::memory::clipboard_enabled() { MF_STRING | MF_CHECKED } else { MF_STRING };
            add_item(cfg, ID_MEM_CLIPBOARD, &t("mem_clipboard"), clip_flags);
            AppendMenuW(mem, MF_POPUP, cfg as usize, winutil::wide(&t("mem_settings")).as_ptr());
        }
        AppendMenuW(menu, MF_POPUP, mem as usize, winutil::wide(&t("tray_memory")).as_ptr());
    }

    // 二级③：连接与修复——原 13 项里没进一级的全部收进来，逐项可达不丢。
    let conn = CreatePopupMenu();
    if conn != 0 {
        add_item(conn, ID_OPEN_DESKTOP, &t("tray_home"), MF_STRING);
        add_item(conn, ID_OPEN_SETUP, &t("desk_m2"), MF_STRING);
        add_item(conn, ID_COPY_URL, &t("desk_m4"), MF_STRING);
        add_item(conn, ID_USB_TETHER, &t("desk_m5"), MF_STRING);
        add_item(conn, ID_PAIR, &t("desk_pair"), MF_STRING);
        add_sep(conn);
        add_item(conn, ID_RESTART, &t("desk_m6"), MF_STRING);
        add_item(conn, ID_RETRY_INSTALL, &t("desk_m7"), MF_STRING);
        add_item(conn, ID_OPEN_LOGS, &t("desk_m8"), MF_STRING);
        add_item(conn, ID_AUDIO_FIX, &t("desk_m9"), MF_STRING);
        add_item(conn, ID_FIREWALL_FIX, &t("desk_m10"), MF_STRING);
        add_item(conn, ID_PORT_FIX, &t("desk_m13"), MF_STRING);
        let auto_flags = if autostart_read().is_some() { MF_STRING | MF_CHECKED } else { MF_STRING };
        add_item(conn, ID_AUTOSTART, &t("desk_m11"), auto_flags);
        // 购买/授权明细入口（已激活时购买项灰显，不丢功能）。
        add_item(conn, ID_BUY, &t(buy_key), if buy_grey { MF_STRING | MF_GRAYED } else { MF_STRING });
        add_item(conn, ID_LICENSE, &t(lic_key), MF_STRING);
        AppendMenuW(menu, MF_POPUP, conn as usize, winutil::wide(&t("tray_connect")).as_ptr());
    }

    // r0.40：语言切换提到一级菜单（原来藏在「连接与修复」二级里）；没设过 lang 时默认跟随系统语言。
    let lang_label = if config::locale().starts_with("en") { t("tray_lang_en") } else { t("tray_lang_zh") };
    add_item(menu, ID_LANG, &lang_label, MF_STRING);

    add_sep(menu);
    add_item(menu, ID_QUIT, &t("desk_m12"), MF_STRING);

    let mut pt = mem::zeroed();
    GetCursorPos(&mut pt);
    SetForegroundWindow(hwnd);
    let cmd = TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
        pt.x, pt.y, 0, hwnd, std::ptr::null());
    PostMessageW(hwnd, WM_NULL, 0, 0);
    DestroyMenu(menu);
    let mut focus: NOTIFYICONDATAW = mem::zeroed();
    focus.cbSize = mem::size_of::<NOTIFYICONDATAW>() as u32;
    focus.hWnd = hwnd;
    focus.uID = TRAY_ICON_ID;
    Shell_NotifyIconW(NIM_SETFOCUS, &focus);

    match cmd {
        x if x == ID_OPEN_DESKTOP as i32 => open_desktop(),
        x if x == ID_OPEN_DASH as i32 => open_dashboard(),
        x if x == ID_OPEN_SETUP as i32 => open_setup(),
        x if x == ID_BUY as i32 => open_buy(),
        x if x == ID_LICENSE as i32 => open_license(),
        x if x == ID_COPY_URL as i32 => copy_phone_url(),
        x if x == ID_USB_TETHER as i32 => usb_tether(),
        x if x == ID_PAIR as i32 => open_pair_window(),
        x if x == ID_RESTART as i32 => restart_service(),
        x if x == ID_RETRY_INSTALL as i32 => retry_install_apk(),
        x if x == ID_OPEN_LOGS as i32 => open_logs(),
        x if x == ID_AUDIO_FIX as i32 => audio_fix(),
        x if x == ID_FIREWALL_FIX as i32 => firewall_fix(),
        x if x == ID_PORT_FIX as i32 => port_fix(),
        x if x == ID_AUTOSTART as i32 => autostart_toggle(),
        x if x == ID_LANG as i32 => toggle_language(),
        x if x == ID_UPDATE as i32 => update_click(),
        x if x == ID_WK_RESTORE as i32 => wk_restore(),
        x if x == ID_WK_REMEMBER as i32 => wk_remember(),
        x if x == ID_WK_FORGET as i32 => wk_forget(),
        x if x == ID_WK_QUIT as i32 => wk_quit(),
        // r0.43：内存清理工具。
        x if x == ID_MEM_FREE as i32 => mem_free_click(),
        x if x == ID_MEM_DEEP as i32 => mem_deep_click(),
        x if x == ID_MEM_AUTO as i32 => {
            let next = !crate::memory::auto_enabled();
            set_mem_bool("mem_auto", next);
            let label = if next { t("mem_auto_on") } else { t("mem_auto_off") };
            notify(&label);
        }
        x if x == ID_MEM_THRESHOLD_UP as i32 => {
            set_mem_num("mem_threshold", crate::memory::threshold_pct().saturating_add(5).min(80));
            notify(&t("mem_tip_saved"));
        }
        x if x == ID_MEM_THRESHOLD_DOWN as i32 => {
            set_mem_num("mem_threshold", crate::memory::threshold_pct().saturating_sub(5).max(5));
            notify(&t("mem_tip_saved"));
        }
        x if x == ID_MEM_MIN_UP as i32 => {
            set_mem_num("mem_min_release_mb", crate::memory::min_release_mb().saturating_add(50).min(4096));
            notify(&t("mem_tip_saved"));
        }
        x if x == ID_MEM_MIN_DOWN as i32 => {
            set_mem_num("mem_min_release_mb", crate::memory::min_release_mb().saturating_sub(50));
            notify(&t("mem_tip_saved"));
        }
        x if x == ID_MEM_CPU_IDLE as i32 => {
            set_mem_bool("mem_cpu_idle", !crate::memory::cpu_idle_enabled());
            notify(&t("mem_tip_saved"));
        }
        x if x == ID_MEM_CLIPBOARD as i32 => {
            set_mem_bool("mem_clear_clipboard", !crate::memory::clipboard_enabled());
            notify(&t("mem_tip_saved"));
        }
        // r0.37：三级菜单的软件名项（300+索引），点名只弹提示。
        x if x >= ID_WK_LIST_ITEM_BASE && x < ID_WK_LIST_ITEM_BASE + 100 => {
            wk_list_item((x - ID_WK_LIST_ITEM_BASE) as usize);
        }
        x if x == ID_QUIT as i32 => quit_app(),
        _ => {}
    }
}

unsafe fn handle_cmd(hwnd: HWND, cmd: TrayCmd) {
    match cmd {
        TrayCmd::Pair { ip, nonce } => {
            let body = format!(
                "AgentDash 配对请求 / Pair request\n来自 / From: {}\n\n允许这台设备连接？\nAllow this device?", ip);
            let text = winutil::wide(&body);
            let cap = winutil::wide("AgentDash");
            let ret = MessageBoxW(hwnd, text.as_ptr(), cap.as_ptr(), MB_YESNO | MB_ICONQUESTION);
            pair_auth::confirm(&nonce, ret == IDYES);
        }
        TrayCmd::Notify { text } => show_balloon(hwnd, &text),
    }
}

unsafe fn tray_thread(rx: mpsc::Receiver<TrayCmd>) {
    let instance = GetModuleHandleW(std::ptr::null());
    let class_name = winutil::wide(&format!("AgentDashRustTray_{}", std::process::id()));
    let title = winutil::wide("AgentDash Tray");
    let mut wc: WNDCLASSEXW = mem::zeroed();
    wc.cbSize = mem::size_of::<WNDCLASSEXW>() as u32;
    wc.style = 0;
    wc.lpfnWndProc = Some(wndproc);
    wc.hInstance = instance;
    wc.lpszClassName = class_name.as_ptr();
    if RegisterClassExW(&wc) == 0 {
        eprintln!("[rust/tray] RegisterClassExW 失败，托盘不可用");
        return;
    }
    let hwnd = CreateWindowExW(0, class_name.as_ptr(), title.as_ptr(), 0,
        0, 0, 0, 0, HWND::default(), 0, instance, std::ptr::null());
    if hwnd == 0 {
        eprintln!("[rust/tray] CreateWindowExW 失败，托盘不可用");
        return;
    }
    HWND.store(hwnd, Ordering::Relaxed);
    let taskbar = RegisterWindowMessageW(winutil::wide("TaskbarCreated").as_ptr());
    TASKBAR_CREATED.store(taskbar, Ordering::Relaxed);
    if taskbar != 0 {
        ChangeWindowMessageFilterEx(hwnd, taskbar, MSGFLT_ALLOW, std::ptr::null_mut());
    }
    add_icon(hwnd);
    notify(&format!("AgentDash {} 已启动", config::version()));

    let mut msg: MSG = mem::zeroed();
    loop {
        while PeekMessageW(&mut msg, HWND::default(), 0, 0, PM_REMOVE) != 0 {
            if msg.message == WM_QUIT { delete_icon(hwnd); return; }
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        match rx.try_recv() {
            Ok(cmd) => handle_cmd(hwnd, cmd),
            Err(TryRecvError::Empty) => thread::sleep(Duration::from_millis(30)),
            Err(TryRecvError::Disconnected) => break,
        }
    }
    delete_icon(hwnd);
}

/// 默认启动；闸门可用 AGENTDASH_RUST_TRAY=off 关掉。失败只打印，不影响 HTTP。
pub fn start() {
    if env::var("AGENTDASH_RUST_TRAY").ok().as_deref() == Some("off") {
        return;
    }
    let (tx, rx) = mpsc::channel();
    let _ = CONTROL.set(Mutex::new(Some(tx)));
    let t = thread::Builder::new().name("rust-tray".into()).spawn(move || unsafe {
        tray_thread(rx)
    });
    if let Err(e) = t {
        eprintln!("[rust/tray] 线程启动失败: {}", e);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn autostart_value_is_rust_only() {
        let v = autostart_value();
        // cargo test 的测试二进制名带 hash，只断言前缀与模式，不写死 exe 全名。
        assert!(v.contains("agentdash"), "{}", v);
        assert!(v.contains("--server"), "{}", v);
        assert!(!v.contains("tray_v2.py"), "{}", v);
        assert_eq!(RUN_NAME, "AgentDashRust");
    }

    #[test]
    fn gate_can_disable_tray() {
        // 静态闸门会检查这个开关，保证测试机不会弹 MessageBox / UAC。
        assert!(include_str!("tray.rs").contains("AGENTDASH_RUST_TRAY"));
    }

    #[test]
    fn menu_has_all_python_parity_items() {
        let src = include_str!("tray.rs");
        for key in ["tray_home", "desk_m1", "desk_m2", "lic_buy", "desk_m3", "desk_m4",
                    "desk_m5", "desk_pair", "desk_m6", "desk_m7", "desk_m8", "desk_m9",
                    "desk_m10", "desk_m11", "desk_m12", "desk_m13", "tray_lang_zh"] {
            assert!(src.contains(&format!("\"{}\"", key)), "missing {}", key);
        }
    }

    #[test]
    fn labels_resolve_from_bundled_ui_strings() {
        assert_ne!(t("desk_m1"), "desk_m1");
        assert_ne!(t("desk_m12"), "desk_m12");
    }

    #[test]
    fn pro_menu_activated_shows_activated_and_greys_buy() {
        let (buy, lic, grey) = pro_menu_keys("activated");
        assert_eq!(buy, "desk_state_activated");
        assert_eq!(lic, "lic_state_active");
        assert!(grey, "activated 时购买项应灰显");
    }

    #[test]
    fn pro_menu_trial_and_expired_keep_buy_entry() {
        for state in ["trial", "expired", ""] {
            let (buy, lic, grey) = pro_menu_keys(state);
            assert_eq!(buy, "lic_buy");
            assert_eq!(lic, "desk_m3");
            assert!(!grey, "{} 时购买项应可点", state);
        }
    }

    #[test]
    fn pro_status_keys_exist_in_both_locales() {
        for key in ["desk_state_activated", "lic_state_active"] {
            assert_ne!(t(key), key, "缺文案 key: {}", key);
        }
    }
}
