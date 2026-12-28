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
use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};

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
    CreateEventW, OpenEventW, SetEvent, WaitForMultipleObjects,
};
#[cfg(windows)]
use windows_sys::Win32::Graphics::Gdi::{CreateSolidBrush, HBRUSH};
#[cfg(windows)]
use windows_sys::Win32::UI::WindowsAndMessaging::{
    IsIconic, SetClassLongPtrW, SetForegroundWindow, ShowWindow, SW_HIDE, SW_RESTORE, SW_SHOW,
};
#[cfg(windows)]
use windows_sys::Win32::UI::Shell::ShellExecuteW;

const FOCUS_EVENT: &str = "Local\\AgentDashDesktopFocus";
const QUIT_EVENT: &str = "Local\\AgentDashDesktopQuit";
/// 加载项模式使用独立事件名，绝不和日常版桌面窗口互相唤醒/关闭。
const ADDON_FOCUS_EVENT: &str = "Local\\AgentDashAddonDesktopFocus";
const ADDON_QUIT_EVENT: &str = "Local\\AgentDashAddonDesktopQuit";

fn focus_event_name() -> &'static str {
    if crate::config::is_addon() { ADDON_FOCUS_EVENT } else { FOCUS_EVENT }
}

fn quit_event_name() -> &'static str {
    if crate::config::is_addon() { ADDON_QUIT_EVENT } else { QUIT_EVENT }
}

const EVENT_MODIFY_STATE: u32 = 0x0002;
const SYNCHRONIZE: u32 = 0x0010_0000;
const ERROR_ALREADY_EXISTS: u32 = 183;
const FIRST_FRAME_MSG: &str = "__agentdash_first_frame__";

/// 当前窗口 HWND（给「再次双击托盘 → 提到前台」线程用；0 = 还没建好/已销毁）。
static WINDOW_HWND: AtomicIsize = AtomicIsize::new(0);
/// 窗口当前是否已显示（隐藏保温期间为 false；用于首帧/兜底只显示一次）。
static WINDOW_SHOWN: AtomicBool = AtomicBool::new(false);

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

/// 桌面窗口启动阶段日志（首帧/兜底/预热排查用，写入 stderr）。
fn dlog(msg: &str) {
    static START: std::sync::OnceLock<std::time::Instant> = std::sync::OnceLock::new();
    let st = START.get_or_init(std::time::Instant::now);
    eprintln!("[rust/desktop] +{}ms {}", st.elapsed().as_millis(), msg);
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
    let base = if crate::config::is_addon() {
        // 加载项：首次启动（或显式 --onboarding）先进入引导页第 1 步（手机 App 安装优先）。
        let force = std::env::args().any(|a| a == "--onboarding");
        if force || !crate::addon::onboarding_done() {
            format!("http://127.0.0.1:{}/onboarding?app=1&_={}", crate::config::port(), ts)
        } else {
            format!("http://127.0.0.1:{}/?app=1&_={}", crate::config::port(), ts)
        }
    } else {
        format!("http://127.0.0.1:{}/?app=1&_={}", crate::config::port(), ts)
    };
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
    if crate::config::is_addon() {
        // 加载项：WebView2 缓存放版本目录之外（更新/移除版本目录不丢登录态与缓存）。
        return crate::config::addon_data_dir().join("webview2");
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
    if crate::config::is_addon() {
        return format!("AgentDash {} — RustyFiles Add-on", ver);
    }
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

/// 单实例：首个实例创建命名事件并返回句柄；已有实例时（非 --hidden 预热）SetEvent 唤醒它把窗口
/// 提到前台，然后本进程直接退出（返回 None 表示已有实例，调用方应 exit(0)）。
/// r0.57：--hidden 预热进程发现已有实例时不发事件，避免把隐藏/已有窗口误弹出来。
#[cfg(windows)]
unsafe fn acquire_single_instance(start_hidden: bool) -> Option<HANDLE> {
    let name = wide(focus_event_name());
    SetLastError(0);
    let h = CreateEventW(std::ptr::null(), 0, 0, name.as_ptr());
    if h == 0 {
        // 创建失败（极端权限问题）不阻塞开窗：退化成允许多开。
        return Some(0);
    }
    if GetLastError() == ERROR_ALREADY_EXISTS {
        if !start_hidden {
            // 唤醒已有窗口的等待线程（自动复位事件），再关掉本进程句柄。
            SetEvent(h);
        }
        CloseHandle(h);
        return None;
    }
    Some(h)
}

/// r0.57：桌面子进程是否已在运行（不触发聚焦）。供托盘预热判断是否还需要拉起。
pub fn instance_running() -> bool {
    #[cfg(windows)]
    unsafe {
        let name = wide(focus_event_name());
        let h = OpenEventW(SYNCHRONIZE | EVENT_MODIFY_STATE, 0, name.as_ptr());
        if h != 0 {
            CloseHandle(h);
            true
        } else {
            false
        }
    }
    #[cfg(not(windows))]
    false
}

/// r0.57：若桌面窗口子进程已在运行（含隐藏保温/预热），直接发聚焦事件把它显示出来，
/// 不必再起一个新进程。返回 true 表示已通知。
pub fn focus_existing() -> bool {
    #[cfg(windows)]
    unsafe {
        let name = wide(focus_event_name());
        let h = OpenEventW(EVENT_MODIFY_STATE, 0, name.as_ptr());
        if h != 0 {
            SetEvent(h);
            CloseHandle(h);
            true
        } else {
            false
        }
    }
    #[cfg(not(windows))]
    false
}

/// r0.57：让正在运行的桌面子进程真正退出（主进程重启/退出时调用；隐藏保温的窗口也会退出）。
pub fn terminate() {
    #[cfg(windows)]
    unsafe {
        let name = wide(quit_event_name());
        let h = OpenEventW(EVENT_MODIFY_STATE, 0, name.as_ptr());
        if h != 0 {
            SetEvent(h);
            CloseHandle(h);
        }
    }
}

#[cfg(windows)]
fn show_desktop_window(hwnd: isize, activate: bool) {
    if hwnd == 0 {
        return;
    }
    unsafe {
        let hw = hwnd as HANDLE;
        if IsIconic(hw) != 0 {
            ShowWindow(hw, SW_RESTORE);
        } else {
            ShowWindow(hw, SW_SHOW);
        }
        if activate {
            SetForegroundWindow(hw);
        }
    }
    WINDOW_SHOWN.store(true, Ordering::Relaxed);
    dlog("window shown");
}

/// 关窗保温：隐藏窗口但不销毁进程。
/// 注意不能用 `window.set_visible(false)`：窗口是 `with_visible(false)` 创建的，后来由
/// 原生 ShowWindow 显示，tao 内部 WindowState 仍记着 VISIBLE=false，再 set_visible(false)
/// 会被当成无变化直接跳过，窗口不会隐藏（r0.57 实测踩坑）。这里直接走 Win32 ShowWindow。
#[cfg(windows)]
fn hide_desktop_window(hwnd: isize) {
    if hwnd != 0 {
        unsafe { ShowWindow(hwnd as HANDLE, SW_HIDE); }
    }
    WINDOW_SHOWN.store(false, Ordering::Relaxed);
}

/// 首帧兜底显示：只在非 --hidden 且还没显示过时执行一次。
fn show_if_pending() {
    if WINDOW_SHOWN.load(Ordering::Relaxed) {
        return;
    }
    let hwnd = WINDOW_HWND.load(Ordering::Relaxed);
    if hwnd == 0 {
        return;
    }
    #[cfg(windows)]
    {
        show_desktop_window(hwnd, true);
    }
}

/// 启动桌面窗口子进程。成功进入事件循环后不会返回；出错返回非 0。
pub fn run() -> i32 {
    let args: Vec<String> = std::env::args().collect();
    let start_hidden = args.iter().any(|a| a == "--hidden");
    WINDOW_SHOWN.store(false, Ordering::Relaxed);
    #[cfg(windows)]
    let ev_handle = unsafe { acquire_single_instance(start_hidden) };
    #[cfg(windows)]
    let ev_handle = match ev_handle {
        Some(h) => h,
        None => return 0, // 已有窗口：已通知它提到前台（或 --hidden 直接退出）
    };

    let url = app_url();
    let event_loop = EventLoop::new();
    let mut builder = WindowBuilder::new()
        .with_title(window_title())
        .with_inner_size(LogicalSize::new(1280.0, 820.0))
        .with_min_inner_size(LogicalSize::new(980.0, 640.0))
        // r0.57：先隐藏创建，首帧绘制后再显示，消除 WebView2 初始化期间的白屏。
        .with_visible(false);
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
    // r0.57：把窗口类背景刷成黑色，消除 WebView2 首帧绘制前露出的系统默认白底。
    // 窗口创建时隐藏，这里在显示之前改类背景，随后首次 WM_ERASEBKGND 就用黑刷子。
    #[cfg(windows)]
    {
        let brush = unsafe { CreateSolidBrush(0) };
        if brush != 0 {
            unsafe {
                // GCLP_HBRUSH = -10（windows-sys 未导出该常量）
                SetClassLongPtrW(window.hwnd(), -10, brush as HBRUSH as isize);
            }
            // 刷子挂在窗口类上，进程退出由系统回收，不能现在 DeleteObject。
        }
    }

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
        // 退出事件：主进程重启/退出时让本子进程真正退出（含隐藏保温状态）。
        let quit_name = wide(quit_event_name());
        let quit_h = unsafe { CreateEventW(std::ptr::null(), 0, 0, quit_name.as_ptr()) };
        // 再次双击托盘时：等待命名事件，把已有窗口还原/提到前台（隐藏保温时重新显示）。
        let ev_ptr = ev_handle as isize;
        let quit_ptr = quit_h as isize;
        std::thread::Builder::new().name("desktop-focus".into()).spawn(move || unsafe {
            let handles = [ev_ptr as HANDLE, quit_ptr as HANDLE];
            loop {
                let n = if quit_ptr != 0 { 2 } else { 1 };
                let r = WaitForMultipleObjects(n, handles.as_ptr(), 0, u32::MAX);
                if quit_ptr != 0 && r == 1 {
                    // 主进程要求退出
                    std::process::exit(0);
                }
                if r != 0 {
                    break;
                }
                let hwnd = WINDOW_HWND.load(Ordering::Relaxed);
                show_desktop_window(hwnd, true);
            }
        }).ok();
        // r0.57：主服务退出后自动退出（连续 3 次探活失败），防隐藏保温窗口变成孤儿进程。
        let port = crate::config::port();
        std::thread::Builder::new().name("desktop-ping".into()).spawn(move || {
            let mut fails = 0u32;
            loop {
                std::thread::sleep(std::time::Duration::from_secs(5));
                let addr = format!("127.0.0.1:{}", port);
                let ok = addr.parse().ok().map(|sa| {
                    std::net::TcpStream::connect_timeout(&sa, std::time::Duration::from_millis(800)).is_ok()
                }).unwrap_or(false);
                if ok {
                    fails = 0;
                } else {
                    fails += 1;
                    if fails >= 3 {
                        std::process::exit(0);
                    }
                }
            }
        }).ok();
        // r0.57：首帧总超时兜底（2.5 秒后无论如何显示一次，绝不永久隐藏）。
        if !start_hidden {
            std::thread::Builder::new().name("desktop-fallback".into()).spawn(|| {
                std::thread::sleep(std::time::Duration::from_millis(2500));
                dlog("total timeout 2500ms");
                show_if_pending();
            }).ok();
        }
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
    // 加载项：页面每次加载完成后强制重新应用 look.json（主题/字体/字号/语言/材质）。
    let page_loaded = std::sync::Arc::new(AtomicBool::new(false));
    let page_loaded_cb = page_loaded.clone();
    let builder = WebViewBuilder::new_with_web_context(&mut web_ctx)
        .with_url(&url)
        .with_background_color((0, 0, 0, 255))
        .with_devtools(false)
        .with_browser_accelerator_keys(false)
        .with_default_context_menus(false)
        // r0.57：前端首帧绘制完成后通过 IPC 通知，此时再显示窗口（消除白屏）。
        .with_ipc_handler(move |req| {
            let body = req.body().as_str().to_string();
            dlog(&format!("ipc body={:?} start_hidden={}", body.chars().take(40).collect::<String>(), start_hidden));
            if body == FIRST_FRAME_MSG && !start_hidden {
                show_if_pending();
            }
        })
        .with_on_page_load_handler(move |ev, _url| {
            let finished = matches!(ev, wry::PageLoadEvent::Finished);
            dlog(if finished { "page-load finished" } else { "page-load started" });
            if finished && crate::config::is_addon() {
                page_loaded_cb.store(true, Ordering::Relaxed);
            }
            // 页面加载完成兜底：稍等一拍让首帧画出来再显示。
            if matches!(ev, wry::PageLoadEvent::Finished) && !start_hidden {
                std::thread::spawn(|| {
                    std::thread::sleep(std::time::Duration::from_millis(300));
                    dlog("page-load fallback +300ms");
                    show_if_pending();
                });
            }
        })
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

    if crate::config::is_addon() {
        #[cfg(windows)]
        { crate::addon::apply_material(window.hwnd(), &crate::addon_look::active()); }
    }

    // 加载项：事件循环每 250ms 轮询 look.json 变化（文件监视线程已更新 active()），
    // 变化时热应用 CSS 变量 / 缩放 / DWM 材质；页面每次加载完成后再强制应用一次。
    let mut last_look: Option<crate::addon_look::LookState> = None;
    event_loop.run(move |event, _, control_flow| {
        if crate::config::is_addon() {
            *control_flow = ControlFlow::WaitUntil(std::time::Instant::now() + std::time::Duration::from_millis(250));
            let cur = crate::addon_look::active();
            if last_look.as_ref() != Some(&cur) || page_loaded.swap(false, Ordering::Relaxed) {
                last_look = Some(cur.clone());
                let _ = webview.evaluate_script(&cur.apply_js());
                let _ = webview.zoom((cur.text_percent as f64) / 100.0);
                #[cfg(windows)]
                { crate::addon::apply_material(window.hwnd(), &cur); }
            }
        } else {
            *control_flow = ControlFlow::Wait;
        }
        match event {
            // 日常版：关窗改为隐藏保温（不退出进程），下次双击托盘秒开；真正退出走托盘退出/主服务退出。
            // 加载项：单进程窗口，关窗即退出整个进程（RustyFiles 的 Remove 也会发退出事件）。
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => {
                if crate::config::is_addon() {
                    std::process::exit(0);
                }
                #[cfg(windows)]
                hide_desktop_window(WINDOW_HWND.load(Ordering::Relaxed));
                #[cfg(not(windows))]
                window.set_visible(false);
            }
            Event::WindowEvent { event: WindowEvent::Destroyed, .. } => {
                WINDOW_HWND.store(0, Ordering::Relaxed);
                WINDOW_SHOWN.store(false, Ordering::Relaxed);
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
        assert!(u.contains("app=1&_="), "{}", u);
        // 每次调用时间戳不同（至少格式是数字），避免 WebView2 复用旧 index.html 缓存。
        let tail = u.split("&_=").nth(1).unwrap_or("");
        let ts: String = tail.chars().take_while(|c| c.is_ascii_digit()).collect();
        assert!(ts.len() >= 10, "{}", u);
    }
}
