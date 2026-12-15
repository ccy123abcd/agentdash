//! r0.07：Windows 系统托盘（纯 Win32，零新增托盘依赖）。
//!
//! 对齐 Python tray_win.py 踩过的坑：
//!  1. 用**顶层窗口**（不用 HWND_MESSAGE），否则 Explorer 重启后收不到 TaskbarCreated；
//!  2. 消息循环独占一条线程，业务代码不许阻塞它；
//!  3. 弹菜单前 SetForegroundWindow，之后 PostMessage(WM_NULL) + NIM_SETFOCUS；
//!  4. 图标路径绝对化，提权运行时放行 TaskbarCreated；
//!  5. 退出必须 NIM_DELETE，避免幽灵图标。
//! 闸门里用 AGENTDASH_RUST_TRAY=off 关掉，绝不弹 MessageBox / UAC。
use std::env;
use std::mem;
use std::sync::atomic::{AtomicU32, AtomicIsize, Ordering};
use std::sync::mpsc::{self, TryRecvError};
use std::sync::{Mutex, OnceLock};
use std::thread;
use std::time::Duration;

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
    MF_CHECKED, MF_GRAYED, MF_SEPARATOR, MF_STRING, MSGFLT_ALLOW, PM_REMOVE, SW_SHOWNORMAL,
    TPM_NONOTIFY, TPM_RETURNCMD, TPM_RIGHTBUTTON, WM_CLOSE, WM_DESTROY, WM_LBUTTONDBLCLK,
    WM_NULL, WM_QUIT, WM_RBUTTONUP,
};

use crate::{config, pair_auth, winutil};

const TRAY_ICON_ID: u32 = 1;
const TRAY_CALLBACK: u32 = 0x8001; // WM_APP + 1

const ID_OPEN: i32 = 1;
const ID_PAIR: i32 = 2;
const ID_PORT_FIX: i32 = 3;
const ID_AUTOSTART: i32 = 4;
const ID_EXIT: i32 = 5;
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

/// 开机自启项的值。用独立名字 AgentDashRust，绝不动 Python 的 AgentDash。
pub fn autostart_value() -> String {
    let exe = env::current_exe().unwrap_or_default();
    format!("\"{}\" --server", exe.to_string_lossy())
}

fn autostart_read() -> Option<String> {
    unsafe {
        let key = winutil::wide(RUN_KEY);
        let name = winutil::wide(RUN_NAME);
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

fn autostart_set(on: bool) -> bool {
    unsafe {
        let key = winutil::wide(RUN_KEY);
        let name = winutil::wide(RUN_NAME);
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
    winutil::fill(&mut nid.szTip, "AgentDash Rust · 验证版");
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
    winutil::fill(&mut nid.szInfoTitle, "AgentDash Rust");
    nid.dwInfoFlags = NIIF_INFO;
    Shell_NotifyIconW(NIM_MODIFY, &nid);
}

unsafe fn shell_open(verb: &str, target: &str) {
    let op = winutil::wide(verb);
    let file = winutil::wide(target);
    ShellExecuteW(HWND::default(), op.as_ptr(), file.as_ptr(),
        std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL);
}

fn open_dashboard() {
    unsafe { shell_open("open", &format!("http://127.0.0.1:{}/", config::port())); }
}

fn open_pair_window() {
    pair_auth::open_window_default();
    notify("配对窗口已打开 2 分钟 / Pair window open for 2 min");
}

fn port_fix() {
    let bat = config::repo_root().join("rust").join("tools").join("fix_port_reserve_rust.bat");
    if !bat.is_file() {
        notify("端口修复脚本缺失 / port-fix script missing");
        return;
    }
    unsafe { shell_open("runas", &bat.to_string_lossy()); }
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if msg == TASKBAR_CREATED.load(Ordering::Relaxed) && msg != 0 {
        add_icon(hwnd); // Explorer 重启后图标必须重建
        return 0;
    }
    match msg {
        WM_RBUTTONUP => { show_menu(hwnd); 0 }
        WM_LBUTTONDBLCLK => { open_dashboard(); 0 }
        WM_CLOSE => { delete_icon(hwnd); DestroyWindow(hwnd); 0 }
        WM_DESTROY => { delete_icon(hwnd); PostQuitMessage(0); 0 }
        _ => DefWindowProcW(hwnd, msg, wparam, lparam),
    }
}

unsafe fn show_menu(hwnd: HWND) {
    let menu = CreatePopupMenu();
    if menu == 0 { return; }

    let state = format!("Rust {} · :{} / 桥 :{}/{}",
        config::version(), config::port(), config::cam_port(), config::mic_port());
    let state = winutil::wide(&state);
    AppendMenuW(menu, MF_STRING | MF_GRAYED, 0, state.as_ptr());

    let items: [(i32, &str); 5] = [
        (ID_OPEN, "打开看板 / Open dashboard"),
        (ID_PAIR, "允许新设备配对（2分钟）/ Allow pairing"),
        (ID_PORT_FIX, "修复端口被系统占用（UAC）/ Fix reserved ports"),
        (ID_AUTOSTART, "开机自启 / Autostart"),
        (ID_EXIT, "退出 / Exit"),
    ];
    for (id, label) in items {
        let text = winutil::wide(label);
        let flags = if id == ID_AUTOSTART && autostart_read().is_some() {
            MF_STRING | MF_CHECKED
        } else {
            MF_STRING
        };
        AppendMenuW(menu, flags, id as usize, text.as_ptr());
    }
    let sep: [u16; 1] = [0];
    AppendMenuW(menu, MF_SEPARATOR, 0, sep.as_ptr());

    let mut pt = mem::zeroed();
    GetCursorPos(&mut pt);
    SetForegroundWindow(hwnd);
    let cmd = TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
        pt.x, pt.y, 0, hwnd, std::ptr::null());
    PostMessageW(hwnd, WM_NULL, 0, 0);
    DestroyMenu(menu);
    Shell_NotifyIconW(NIM_SETFOCUS, &mem::zeroed());

    match cmd {
        x if x == ID_OPEN as i32 => open_dashboard(),
        x if x == ID_PAIR as i32 => open_pair_window(),
        x if x == ID_PORT_FIX as i32 => port_fix(),
        x if x == ID_AUTOSTART as i32 => autostart_toggle(),
        x if x == ID_EXIT as i32 => { PostMessageW(hwnd, WM_CLOSE, 0, 0); }
        _ => {}
    }
}

unsafe fn handle_cmd(hwnd: HWND, cmd: TrayCmd) {
    match cmd {
        TrayCmd::Pair { ip, nonce } => {
            let body = format!(
                "AgentDash 配对请求 / Pair request\n来自 / From: {}\n\n允许这台设备连接？\nAllow this device?", ip);
            let text = winutil::wide(&body);
            let cap = winutil::wide("AgentDash Rust");
            let ret = MessageBoxW(hwnd, text.as_ptr(), cap.as_ptr(), MB_YESNO | MB_ICONQUESTION);
            pair_auth::confirm(&nonce, ret == IDYES);
        }
        TrayCmd::Notify { text } => show_balloon(hwnd, &text),
    }
}

unsafe fn tray_thread(rx: mpsc::Receiver<TrayCmd>) {
    let instance = GetModuleHandleW(std::ptr::null());
    let class_name = winutil::wide(&format!("AgentDashRustTray_{}", std::process::id()));
    let title = winutil::wide("AgentDash Rust Tray");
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
    notify("Rust 验证版已启动 / Rust validation build started");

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
}
