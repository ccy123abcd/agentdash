//! r0.50：桌面端 APP 窗口（tao 事件循环 + wry / WebView2 承载看板页面）。
//!
//! 背景（用户 2026-12-23）：电脑端不能再用浏览器凑合——托盘左键双击要打开一个
//! 正式的桌面窗口，把看板卡片、设置、窗口管家、一键整理内存、版本更新合在同一个
//! 窗口里；托盘右键「打开看板」仍保留走浏览器（手机风格看板）。
//!
//! 形态：
//!  - 独立子进程入口 `agentdash-rust.exe --desktop-app`，由托盘 `open_desktop()` 拉起；
//!    只开窗口，不起 HTTP 服务 / 托盘 / 看门狗，关闭窗口即退出本进程，主进程服务不受影响。
//!  - 页面加载 `http://127.0.0.1:<port>/?app=1&k=<token>`，服务端注入 `__AGENT_APP__=true`，
//!    前端切到桌面 APP 外壳（宽侧栏 + 顶部快捷条 + 窗口管家页）。
//!  - 单实例：命名事件 `Local\AgentDashDesktopFocus`；已有窗口时再次双击托盘只把现有
//!    窗口提到前台并退出本次启动，不重复开窗。
//!  - 站外链接（购买页 / VB-CABLE 官网等）交给系统默认浏览器，不在 WebView 里跳走。
//!  - WebView2 运行时不可用时退回系统默认浏览器打开同一个 `?app=1` 地址，保证还能用。
use std::sync::atomic::{AtomicIsize, Ordering};

use tao::dpi::{LogicalSize, PhysicalPosition};
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoop};
use tao::platform::windows::WindowExtWindows;
use tao::window::{Icon, WindowBuilder};
use wry::{NewWindowResponse, WebContext, WebViewBuilder, WebViewBuilderExtWindows};

#[cfg(windows)]
use windows_sys::Win32::Foundation::{CloseHandle, GetLastError, SetLastError, HANDLE};
#[cfg(windows)]
use windows_sys::Win32::System::Threading::{
    CreateEventW, SetEvent, WaitForSingleObject,
};
#[cfg(windows)]
use windows_sys::Win32::UI::WindowsAndMessaging::{
    IsIconic, SetForegroundWindow, ShowWindow, SW_RESTORE, SW_SHOW,
};
#[cfg(windows)]
use windows_sys::Win32::UI::Shell::ShellExecuteW;

const FOCUS_EVENT: &str = "Local\\AgentDashDesktopFocus";
const EVENT_MODIFY_STATE: u32 = 0x0002;
const ERROR_ALREADY_EXISTS: u32 = 183;

/// 当前窗口 HWND（给「再次双击托盘 → 提到前台」线程用；0 = 还没建好/已销毁）。
static WINDOW_HWND: AtomicIsize = AtomicIsize::new(0);

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

/// 简单百分号编码：token 正常是十六进制，这里只防极端字符破坏 URL。
fn url_encode(s: &str) -> String {
    let mut out = String::new();
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

fn app_url() -> String {
    let token = crate::config::token();
    // 带时间戳防 WebView2 复用旧 index.html 缓存（升级后窗口要拿到新前端）。
    let ts = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    let base = format!("http://127.0.0.1:{}/?app=1&_={}", crate::config::port(), ts);
    if token.is_empty() {
        base
    } else {
        format!("{}&k={}", base, url_encode(&token))
    }
}

/// WebView2 用户数据目录：不能放安装目录（装到 Program Files 时不可写，WebView2 会起不来）。
/// 默认 `%LOCALAPPDATA%\AgentDashRust\WebView2`；闸门可用 AGENTDASH_RUST_WEBVIEW_DIR 指到临时目录。
fn webview_data_dir() -> std::path::PathBuf {
    if let Ok(p) = std::env::var("AGENTDASH_RUST_WEBVIEW_DIR") {
        if !p.trim().is_empty() {
            return std::path::PathBuf::from(p);
        }
    }
    if let Ok(la) = std::env::var("LOCALAPPDATA") {
        if !la.trim().is_empty() {
            return std::path::PathBuf::from(la).join("AgentDashRust").join("WebView2");
        }
    }
    crate::config::repo_root().join("webview2")
}

fn window_title() -> String {
    let ver = crate::config::version();
    if crate::config::locale().starts_with("en") {
        format!("AgentDash {}", ver)
    } else {
        format!("AgentDash 灵枢 {}", ver)
    }
}

#[cfg(windows)]
fn open_external(url: &str) {
    if !(url.starts_with("http://") || url.starts_with("https://") || url.starts_with("mailto:")) {
        return;
    }
    let op = wide("open");
    let target = wide(url);
    unsafe {
        ShellExecuteW(0, op.as_ptr(), target.as_ptr(), std::ptr::null(), std::ptr::null(), SW_SHOW);
    }
}

#[cfg(windows)]
fn message_box(text: &str) {
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};
    let t = wide(text);
    let cap = wide("AgentDash");
    unsafe {
        MessageBoxW(0, t.as_ptr(), cap.as_ptr(), MB_OK | MB_ICONERROR);
    }
}

/// 单实例：首个实例创建命名事件并返回句柄；已有实例时 SetEvent 唤醒它把窗口提到前台，
/// 然后本进程直接退出（返回 None 表示已有实例，调用方应 exit(0)）。
#[cfg(windows)]
unsafe fn acquire_single_instance() -> Option<HANDLE> {
    let name = wide(FOCUS_EVENT);
    SetLastError(0);
    let h = CreateEventW(std::ptr::null(), 0, 0, name.as_ptr());
    if h == 0 {
        // 创建失败（极端权限问题）不阻塞开窗：退化成允许多开。
        return Some(0);
    }
    if GetLastError() == ERROR_ALREADY_EXISTS {
        // 唤醒已有窗口的等待线程（自动复位事件），再关掉本进程句柄。
        SetEvent(h);
        CloseHandle(h);
        return None;
    }
    Some(h)
}

/// 启动桌面窗口子进程。成功进入事件循环后不会返回；出错返回非 0。
pub fn run() -> i32 {
    #[cfg(windows)]
    let ev_handle = unsafe { acquire_single_instance() };
    #[cfg(windows)]
    let ev_handle = match ev_handle {
        Some(h) => h,
        None => return 0, // 已有窗口：已通知它提到前台
    };

    let url = app_url();
    let event_loop = EventLoop::new();
    let mut builder = WindowBuilder::new()
        .with_title(window_title())
        .with_inner_size(LogicalSize::new(1280.0, 820.0))
        .with_min_inner_size(LogicalSize::new(980.0, 640.0));
    if let Some((rgba, w, h)) = crate::icon::window_icon_rgba() {
        if let Ok(icon) = Icon::from_rgba(rgba, w, h) {
            builder = builder.with_window_icon(Some(icon));
        }
    }
    let window = match builder.build(&event_loop) {
        Ok(w) => w,
        Err(e) => {
            eprintln!("[rust/desktop] 创建窗口失败: {}", e);
            return 1;
        }
    };
    // 居中到主显示器（拿不到显示器信息就交给系统默认摆放）。
    if let Some(m) = window.primary_monitor() {
        let ms = m.size();
        let mp = m.position();
        let os = window.outer_size();
        let x = mp.x + ((ms.width as i32 - os.width as i32) / 2).max(0);
        let y = mp.y + ((ms.height as i32 - os.height as i32) / 2).max(0);
        window.set_outer_position(PhysicalPosition::new(x, y));
    }

    #[cfg(windows)]
    {
        let hwnd = window.hwnd();
        WINDOW_HWND.store(hwnd, Ordering::Relaxed);
        // 再次双击托盘时：等待命名事件，把已有窗口还原/提到前台。
        let ev_ptr = ev_handle as isize;
        std::thread::Builder::new().name("desktop-focus".into()).spawn(move || unsafe {
            let h = ev_ptr as HANDLE;
            loop {
                if WaitForSingleObject(h, u32::MAX) != 0 {
                    break;
                }
                let hwnd = WINDOW_HWND.load(Ordering::Relaxed);
                if hwnd != 0 {
                    let hw = hwnd as _;
                    if IsIconic(hw) != 0 {
                        ShowWindow(hw, SW_RESTORE);
                    } else {
                        ShowWindow(hw, SW_SHOW);
                    }
                    SetForegroundWindow(hw);
                }
            }
        }).ok();
    }

    // 站内（本机回环）导航放行，站外链接交给系统浏览器。
    let port = crate::config::port();
    let allow_a = format!("http://127.0.0.1:{}/", port);
    let allow_b = format!("http://localhost:{}/", port);
    let nav_a = allow_a.clone();
    let nav_b = allow_b.clone();
    let data_dir = webview_data_dir();
    let _ = std::fs::create_dir_all(&data_dir);
    let mut web_ctx = WebContext::new(Some(data_dir));
    let builder = WebViewBuilder::new_with_web_context(&mut web_ctx)
        .with_url(&url)
        .with_background_color((0, 0, 0, 255))
        .with_devtools(false)
        .with_browser_accelerator_keys(false)
        .with_default_context_menus(false)
        .with_navigation_handler(move |u| {
            if u.starts_with(&nav_a) || u.starts_with(&nav_b) || u.starts_with("about:") {
                true
            } else {
                #[cfg(windows)]
                open_external(&u);
                false
            }
        })
        .with_new_window_req_handler(|u, _| {
            #[cfg(windows)]
            open_external(&u);
            NewWindowResponse::Deny
        });

    let webview = match builder.build(&window) {
        Ok(w) => w,
        Err(e) => {
            // WebView2 不可用（极少见）：退回默认浏览器打开同一个 APP 页面，不让入口失效。
            eprintln!("[rust/desktop] WebView2 初始化失败: {}", e);
            #[cfg(windows)]
            {
                open_external(&url);
                message_box("WebView2 运行时不可用，已改用默认浏览器打开桌面页面。\nWebView2 runtime unavailable; opened in your default browser.");
            }
            return 1;
        }
    };

    event_loop.run(move |event, _, control_flow| {
        *control_flow = ControlFlow::Wait;
        match event {
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => {
                WINDOW_HWND.store(0, Ordering::Relaxed);
                *control_flow = ControlFlow::Exit;
            }
            Event::WindowEvent { event: WindowEvent::Destroyed, .. } => {
                WINDOW_HWND.store(0, Ordering::Relaxed);
                *control_flow = ControlFlow::Exit;
            }
            // webview / web_ctx 被闭包捕获保持存活，窗口关闭/事件循环退出时随闭包一起释放。
            _ => { let _ = (&webview, &web_ctx); }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn url_encode_keeps_hex_and_escapes_others() {
        assert_eq!(url_encode("abc123-_.~"), "abc123-_.~");
        assert_eq!(url_encode("a b&c=d"), "a%20b%26c%3Dd");
    }

    #[test]
    fn app_url_uses_app_flag_and_cache_buster() {
        let u = app_url();
        assert!(u.starts_with("http://127.0.0.1:"), "{}", u);
        assert!(u.contains("/?app=1&_="), "{}", u);
        // 每次调用时间戳不同（至少格式是数字），避免 WebView2 复用旧 index.html 缓存。
        let tail = u.split("&_=").nth(1).unwrap_or("");
        let ts: String = tail.chars().take_while(|c| c.is_ascii_digit()).collect();
        assert!(ts.len() >= 10, "{}", u);
    }
}
