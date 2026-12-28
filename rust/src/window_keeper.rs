//! r0.35：记忆窗口位置小工具（Window Keeper）——按不同 APP 固定窗口位置+大小。
//!
//! 规格来源：Morty 独立版 window-keeper v0.1.5（exe 逆向出的公开行为），
//! 中文名「记忆窗口位置小工具」，英文 Window Keeper。配置格式与独立版
//! window-keeper.json 完全兼容：`{"apps":[{"process":"patina","x":968,"y":0,"w":2472,"h":1394}]}`。
//!
//! 核心规则（单据验收判据）：
//!  1. 先点目标软件窗口（前台），再「记忆当前窗口位置」记该窗口位置+大小；
//!  2. 按不同 APP 分别记忆（pinned default，非记上次状态）；
//!  3. 全屏/拖动/缩放不覆盖默认：只在「首次看到该进程的新窗口」时恢复一次，
//!     之后用户自己摆的位置/大小一律不动；
//!  4. 多显示器记绝对坐标，第二显示器记忆回第二显示器同一位置；
//!  5. 坐标不在任何显示器上（拔屏/分辨率变）拉回主屏；
//!  6. 系统进程黑名单（explorer / powershell / 本程序等）一律不记不恢复。
//!
//! 单实例整合：本模块作为 AgentDash 的一个线程跑，不再单独起 window-keeper.exe，
//! 与托盘/HTTP 共用进程，不双跑、不抢自启项。互斥量 Global\AgentDashWindowKeeper
//! 只在同一进程内防重入（独立版用的 Global\PatinaWindowKeeper 不冲突，允许并存）。
//!
//! 闸门隔离：AGENTDASH_RUST_WK_CONFIG 可指到测试配置；AGENTDASH_RUST_WK=off 关自动恢复线程。
//!
//! r0.39：修「点记忆没反应、不保存」。点托盘菜单那一刻前台已经变成 shell/托盘菜单
//! （explorer 在黑名单），旧实现直接读 GetForegroundWindow() 只能拿到 explorer → 返回 None。
//! 现在后台线程持续记录「最近一个可记忆的前台窗口」快照（进程名+矩形，300 秒内有效），
//! 点「记忆当前窗口位置 / 不再记忆这个窗口位置」时用这份快照；保存失败要明确返回失败并回滚内存表。
use std::collections::HashMap;
use std::env;
use std::fs;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, OnceLock};
use std::thread;
use std::time::{Duration, Instant};

#[cfg(windows)]
use windows_sys::Win32::Foundation::{HWND, LPARAM, RECT};
#[cfg(windows)]
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetForegroundWindow, GetWindowRect, GetWindowThreadProcessId,
    GetSystemMetrics, IsIconic, IsWindow, IsWindowVisible, SetWindowPos, ShowWindow,
    SW_RESTORE, SWP_NOACTIVATE, SWP_NOZORDER,
};

/// 一个 APP 的固定窗口位置+大小（绝对坐标，多显示器可直接用）。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

/// 内存里的配置表：process(小写) → 固定矩形。
static STORE: OnceLock<Mutex<HashMap<String, Rect>>> = OnceLock::new();

fn store() -> &'static Mutex<HashMap<String, Rect>> {
    STORE.get_or_init(|| Mutex::new(HashMap::new()))
}

/// 配置文件路径（r0.37：迁到用户数据目录，保证更新/重装不丢）。
///
/// 之前存在 exe 同目录，换安装位置就读不到旧记忆（用户反馈「更新后忘了」）。
/// 现在主路径 = 用户数据目录（dashboard_dir 的父级 = LOCALAPPDATA\AgentDashRust\AgentDash-Rust，
/// 与 apps.json/logs 同一层），Setup 覆盖装明确不碰这里。
/// 兼容：若用户数据目录还没有记忆文件、但 exe 同目录有旧文件，则读旧文件（迁移兼容）；
/// 首次「记忆当前窗口」save() 会写到用户数据目录的新路径。
/// 闸门可用 AGENTDASH_RUST_WK_CONFIG 指向临时文件。
pub fn config_path() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_RUST_WK_CONFIG") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    let user_dir = if crate::config::is_addon() {
        crate::config::addon_data_dir() // 加载项：放版本目录之外，更新不丢
    } else {
        crate::config::repo_root() // = dashboard_dir().parent() = 用户数据目录
    };
    let primary = user_dir.join("window-keeper.json");
    // 新路径已有文件 → 用它；否则看 exe 同目录旧文件（迁移兼容）。
    if primary.is_file() {
        return primary;
    }
    let exe = env::current_exe().unwrap_or_default();
    if let Some(parent) = exe.parent() {
        let legacy = parent.join("window-keeper.json");
        if legacy.is_file() {
            return legacy;
        }
    }
    primary
}

/// 系统/本程序进程黑名单：这些窗口一律不记忆、不恢复（对齐独立版）。
pub fn is_blacklisted(process: &str) -> bool {
    let p = process.to_ascii_lowercase();
    const BLACK: &[&str] = &[
        "explorer", "powershell", "pwsh", "window-keeper", "agentdash-rust",
        "patina-keeper", "searchhost", "startmenuexperiencehost",
        "shellexperiencehost", "textinputhost", "searchapp", "sihost",
        "ctfmon", "applicationframehost", "systemsettings",
    ];
    BLACK.iter().any(|b| p == *b || p.starts_with(&format!("{}.exe", b)))
}

/// 解析独立版 window-keeper.json。缺字段/坏 JSON 一律当空表，绝不 panic。
pub fn parse_config(text: &str) -> HashMap<String, Rect> {
    let mut out = HashMap::new();
    let Some(root) = crate::json::parse(text) else { return out };
    let Some(crate::json::JVal::Arr(apps)) = root.get("apps") else { return out };
    for app in apps {
        let Some(proc) = app.get("process").and_then(|v| v.as_str()) else { continue };
        let val = |k: &str| app.get(k).and_then(|v| v.as_f64()).unwrap_or(0.0) as i32;
        let r = Rect { x: val("x"), y: val("y"), w: val("w"), h: val("h") };
        if r.w > 0 && r.h > 0 && !proc.is_empty() {
            out.insert(proc.to_ascii_lowercase(), r);
        }
    }
    out
}

/// 生成与独立版兼容的 JSON（只写 apps 数组，字段顺序一致）。
pub fn serialize_config(map: &HashMap<String, Rect>) -> String {
    // 按 process 排序，保证输出稳定、可比对。
    let mut keys: Vec<&String> = map.keys().collect();
    keys.sort();
    let mut lines = Vec::new();
    for k in keys {
        let r = &map[k];
        lines.push(format!(
            "    {{\"process\": {}, \"x\": {}, \"y\": {}, \"w\": {}, \"h\": {}}}",
            crate::json::escape(k), r.x, r.y, r.w, r.h
        ));
    }
    if lines.is_empty() {
        "{\n  \"apps\": []\n}\n".to_string()
    } else {
        format!("{{\n  \"apps\": [\n{}\n  ]\n}}\n", lines.join(",\n"))
    }
}

/// 启动时把配置读进内存。
pub fn load() {
    let text = fs::read_to_string(config_path()).unwrap_or_default();
    let map = parse_config(&text);
    if let Ok(mut s) = store().lock() {
        *s = map;
    }
}

/// r0.37：当前已记忆的软件名（process，小写），按名称排序，供托盘三级菜单列出。
/// 空表返回空 Vec，菜单侧据此显示「暂无」项。
pub fn list_memorized() -> Vec<String> {
    let s = match store().lock() { Ok(s) => s, Err(_) => return Vec::new() };
    let mut names: Vec<String> = s.keys().cloned().collect();
    names.sort();
    names
}

/// r0.50：窗口管家当前是否在自动恢复（没被托盘「退出窗口管家」停掉，也没被闸门关掉）。
pub fn enabled() -> bool {
    env::var("AGENTDASH_RUST_WK").ok().as_deref() != Some("off") && !STOP.load(Ordering::Relaxed)
}

/// r0.50：窗口管家状态 JSON（桌面窗口「窗口管家」页用）：
/// `{"enabled":true,"last":{"process":"patina","x":..,"y":..,"w":..,"h":..}|null,"items":[...]}`。
/// 只暴露进程名与矩形，不暴露配置文件路径等本机绝对路径。
pub fn status_json() -> String {
    // 闸门隔离实例没跑 start() 时内存表是空的：这里按需从配置读一次。
    let empty = store().lock().map(|s| s.is_empty()).unwrap_or(true);
    if empty {
        load();
    }
    let mut items: Vec<(String, Rect)> = match store().lock() {
        Ok(s) => s.iter().map(|(k, v)| (k.clone(), *v)).collect(),
        Err(_) => Vec::new(),
    };
    items.sort_by(|a, b| a.0.cmp(&b.0));
    let arr = items
        .iter()
        .map(|(p, r)| format!(
            "{{\"process\":{},\"x\":{},\"y\":{},\"w\":{},\"h\":{}}}",
            crate::json::escape(p), r.x, r.y, r.w, r.h))
        .collect::<Vec<_>>()
        .join(",");
    let last = match last_target() {
        Some((p, r)) => format!(
            "{{\"process\":{},\"x\":{},\"y\":{},\"w\":{},\"h\":{}}}",
            crate::json::escape(&p), r.x, r.y, r.w, r.h),
        None => "null".to_string(),
    };
    format!("{{\"enabled\":{},\"last\":{},\"items\":[{}]}}", enabled(), last, arr)
}

/// 写回配置文件（原子替换，避免半截 JSON）。
pub fn save() -> bool {
    let snapshot = {
        let s = match store().lock() { Ok(s) => s, Err(_) => return false };
        serialize_config(&s)
    };
    let path = config_path();
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp = path.with_extension("json.tmp");
    if fs::write(&tmp, snapshot.as_bytes()).is_err() {
        return false;
    }
    fs::rename(&tmp, &path).is_ok()
}

/// 判断矩形是否至少部分落在某个显示器上（多显示器绝对坐标）。
/// 用虚拟桌面范围近似「任一显示器」：落在虚拟桌面内即认为有效，否则拉回主屏。
pub fn clamp_to_primary(r: Rect) -> Rect {
    #[cfg(windows)]
    unsafe {
        // SM_XVIRTUALSCREEN=76, SM_YVIRTUALSCREEN=77, SM_CXVIRTUALSCREEN=78, SM_CYVIRTUALSCREEN=79
        let vx = GetSystemMetrics(76);
        let vy = GetSystemMetrics(77);
        let vw = GetSystemMetrics(78);
        let vh = GetSystemMetrics(79);
        let pw = GetSystemMetrics(0); // 主屏宽
        let ph = GetSystemMetrics(1); // 主屏高
        if vw <= 0 || vh <= 0 {
            return r; // 拿不到显示器信息就不动
        }
        // 矩形左上角必须落在虚拟桌面内，且尺寸不超过虚拟桌面太多（拔屏后坐标失效）。
        let inside = r.x >= vx && r.x < vx + vw && r.y >= vy && r.y < vy + vh
            && r.w <= vw && r.h <= vh;
        if inside {
            return r;
        }
        // 拉回主屏，并夹在主屏尺寸内。
        let w = r.w.min(pw);
        let h = r.h.min(ph);
        return Rect { x: 0, y: 0, w, h };
    }
    #[cfg(not(windows))]
    { r }
}

/// r0.39：最近一次「可记忆的前台窗口」快照（进程名小写 + 矩形）。
///
/// 为什么不能点菜单时再读 GetForegroundWindow()：点托盘菜单那一刻前台已经变成
/// shell/托盘菜单（explorer 在黑名单）→ 旧实现返回 None，用户点了「记忆」没反应。
/// 后台线程每 150ms 记录一次；超过 FOCUS_TTL 没更新视为没有目标（防误记很久以前的窗口）。
#[derive(Clone)]
struct FocusSnap {
    proc: String,
    rect: Rect,
    at: Instant,
}

const FOCUS_TTL: Duration = Duration::from_secs(300);

static FOCUS: OnceLock<Mutex<Option<FocusSnap>>> = OnceLock::new();

fn focus_slot() -> &'static Mutex<Option<FocusSnap>> {
    FOCUS.get_or_init(|| Mutex::new(None))
}

fn store_snapshot_at(proc: String, rect: Rect, at: Instant) {
    if let Ok(mut g) = focus_slot().lock() {
        *g = Some(FocusSnap { proc, rect, at });
    }
}

fn store_snapshot(proc: String, rect: Rect) {
    store_snapshot_at(proc, rect, Instant::now());
}

/// 当前可用的目标窗口快照（未过期才算）。没有就返回 None。
pub fn last_target() -> Option<(String, Rect)> {
    let g = focus_slot().lock().ok()?;
    let s = g.as_ref()?;
    if s.at.elapsed() > FOCUS_TTL {
        return None;
    }
    Some((s.proc.clone(), s.rect))
}

/// 读当前前台窗口：必须是可见、未最小化、非黑名单、尺寸达标（w>=300 h>=200）的普通窗口。
#[cfg(windows)]
unsafe fn capture_foreground() -> Option<(String, Rect)> {
    let hwnd = GetForegroundWindow();
    if hwnd == 0 || IsWindow(hwnd) == 0 || IsWindowVisible(hwnd) == 0 { return None; }
    if IsIconic(hwnd) != 0 { return None; }
    let mut pid: u32 = 0;
    GetWindowThreadProcessId(hwnd, &mut pid);
    let proc = process_name(pid)?;
    if proc.is_empty() || is_blacklisted(&proc) { return None; }
    let mut rc: RECT = std::mem::zeroed();
    if GetWindowRect(hwnd, &mut rc) == 0 { return None; }
    let w = rc.right - rc.left;
    let h = rc.bottom - rc.top;
    if w < 300 || h < 200 { return None; } // 窗口太小/最小化，不记
    Some((proc, Rect { x: rc.left, y: rc.top, w, h }))
}

/// 记忆结果：成功带进程名；没目标（没点过目标窗口/太小/最小化）；写盘失败。
#[derive(Debug, PartialEq, Eq)]
pub enum RememberErr {
    NoTarget,
    SaveFailed,
}

/// r0.39：记忆「最近一个前台窗口」的位置+大小（用快照，不再点菜单时读 GetForegroundWindow）。
/// 写盘失败时回滚内存表并返回 SaveFailed，绝不把没落盘的项留在三级菜单里。
pub fn remember_current() -> Result<String, RememberErr> {
    let (proc, rect) = last_target().ok_or(RememberErr::NoTarget)?;
    let prev = {
        let mut s = store().lock().map_err(|_| RememberErr::SaveFailed)?;
        s.insert(proc.clone(), rect)
    };
    if save() {
        Ok(proc)
    } else {
        if let Ok(mut s) = store().lock() {
            match prev {
                Some(old) => { s.insert(proc.clone(), old); }
                None => { s.remove(&proc); }
            }
        }
        Err(RememberErr::SaveFailed)
    }
}

/// 不再记忆结果：没目标 / 这个窗口本来就没记忆过 / 写盘失败。
#[derive(Debug, PartialEq, Eq)]
pub enum ForgetErr {
    NoTarget,
    NotMemorized,
    SaveFailed,
}

/// r0.39：「不再记忆这个窗口位置」同样用最近前台窗口快照，保存失败回滚并明确返回。
pub fn forget_current() -> Result<String, ForgetErr> {
    let (proc, _) = last_target().ok_or(ForgetErr::NoTarget)?;
    let prev = {
        let mut s = store().lock().map_err(|_| ForgetErr::SaveFailed)?;
        s.remove(&proc)
    };
    let Some(old) = prev else { return Err(ForgetErr::NotMemorized) };
    if save() {
        Ok(proc)
    } else {
        if let Ok(mut s) = store().lock() {
            s.insert(proc.clone(), old);
        }
        Err(ForgetErr::SaveFailed)
    }
}

/// 恢复某个 APP 到记忆位置。返回是否找到并恢复了窗口。
pub fn restore(process: &str) -> bool {
    let r = {
        let s = match store().lock() { Ok(s) => s, Err(_) => return false };
        match s.get(&process.to_ascii_lowercase()) { Some(r) => *r, None => return false }
    };
    let r = clamp_to_primary(r);
    #[cfg(windows)]
    unsafe {
        let hwnd = match find_window(process) { Some(h) => h, None => return false };
        ShowWindow(hwnd, SW_RESTORE);
        SetWindowPos(hwnd, 0, r.x, r.y, r.w, r.h, SWP_NOZORDER | SWP_NOACTIVATE);
        true
    }
    #[cfg(not(windows))]
    { let _ = r; false }
}

/// 恢复所有已记忆的 APP（启动时/手动「恢复记忆的窗口位置」）。返回恢复个数。
pub fn restore_all() -> usize {
    let keys: Vec<String> = {
        let s = match store().lock() { Ok(s) => s, Err(_) => return 0 };
        s.keys().cloned().collect()
    };
    keys.iter().filter(|k| restore(k)).count()
}

/// 不再记忆某个 APP（从配置和内存里删掉）。保留给内部/测试使用；
/// 托盘「不再记忆这个窗口位置」走 forget_current()（带快照与保存失败回滚）。
#[allow(dead_code)]
pub fn forget(process: &str) -> bool {
    let removed = {
        let mut s = match store().lock() { Ok(s) => s, Err(_) => return false };
        s.remove(&process.to_ascii_lowercase()).is_some()
    };
    removed && save()
}

/// 当前前台窗口进程名（小写入库名，如 patina / weixin）。
#[cfg(windows)]
fn process_name(pid: u32) -> Option<String> {
    if pid == 0 { return None; }
    // OpenProcess + QueryFullProcessImageNameW（PROCESS_QUERY_LIMITED_INFORMATION=0x1000）
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::Threading::{OpenProcess, QueryFullProcessImageNameW};
    unsafe {
        let h = OpenProcess(0x1000, 0, pid);
        if h == 0 { return None; }
        let mut buf = [0u16; 260];
        let mut len = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(h, 0, buf.as_mut_ptr(), &mut len);
        CloseHandle(h);
        if ok == 0 { return None; }
        let full = String::from_utf16_lossy(&buf[..len as usize]);
        let name = full.rsplit('\\').next().unwrap_or(&full).to_ascii_lowercase();
        Some(name.trim_end_matches(".exe").to_string())
    }
}

/// 枚举顶层窗口，找进程名匹配且可见的第一个窗口句柄。
#[cfg(windows)]
fn find_window(process: &str) -> Option<HWND> {
    use std::cell::RefCell;
    use windows_sys::Win32::Foundation::BOOL;
    thread_local! {
        static TARGET: RefCell<String> = const { RefCell::new(String::new()) };
        static FOUND: RefCell<HWND> = const { RefCell::new(0) };
    }
    unsafe extern "system" fn cb(hwnd: HWND, _: LPARAM) -> BOOL {
        if IsWindowVisible(hwnd) == 0 { return 1; }
        let mut pid: u32 = 0;
        GetWindowThreadProcessId(hwnd, &mut pid);
        let matched = match process_name(pid) {
            Some(n) => TARGET.with(|t| n == *t.borrow()),
            None => false,
        };
        if matched {
            FOUND.with(|f| *f.borrow_mut() = hwnd);
            return 0; // 停止枚举
        }
        1
    }
    TARGET.with(|t| *t.borrow_mut() = process.to_ascii_lowercase());
    FOUND.with(|f| *f.borrow_mut() = 0);
    unsafe { EnumWindows(Some(cb), 0); }
    let found = FOUND.with(|f| *f.borrow());
    if found == 0 { None } else { Some(found) }
}

static STOP: AtomicBool = AtomicBool::new(false);

/// 退出窗口管家（托盘「退出」项）：只停自动恢复线程，不退出 AgentDash 本体。
pub fn stop() {
    STOP.store(true, Ordering::Relaxed);
}

/// 后台自动恢复线程：每 2 秒扫一次已记忆的 APP，发现新窗口（上次没见过）就恢复一次。
/// 用户之后自己拖动/全屏/缩放，module 不再干预（pinned default，非记上次）。
pub fn start() {
    if env::var("AGENTDASH_RUST_WK").ok().as_deref() == Some("off") { return; }
    load();
    // r0.39：前台窗口快照线程（150ms 一次）。点托盘菜单时前台已变成 shell/菜单，
    // 必须提前记录「最近一个可记忆窗口」，「记忆 / 不再记忆」才拿得到目标。
    // 不受 STOP 影响：托盘「退出」只停自动恢复，手动记忆仍可用。
    #[cfg(windows)]
    thread::Builder::new().name("wk-focus".into()).spawn(|| loop {
        unsafe {
            if let Some((proc, rect)) = capture_foreground() {
                store_snapshot(proc, rect);
            }
        }
        thread::sleep(Duration::from_millis(150));
    }).ok();
    thread::Builder::new().name("window-keeper".into()).spawn(|| {
        let mut seen: HashMap<String, usize> = HashMap::new();
        loop {
            if STOP.load(Ordering::Relaxed) { return; }
            thread::sleep(Duration::from_millis(2000));
            let keys: Vec<String> = match store().lock() {
                Ok(s) => s.keys().cloned().collect(),
                Err(_) => continue,
            };
            for k in keys {
                #[cfg(windows)]
                unsafe {
                    if let Some(hwnd) = find_window(&k) {
                        let pid_before = seen.get(&k).copied().unwrap_or(0);
                        let mut pid: u32 = 0;
                        GetWindowThreadProcessId(hwnd, &mut pid);
                        if pid as usize != pid_before {
                            // 新出现的窗口实例：恢复一次到固定位置。
                            seen.insert(k.clone(), pid as usize);
                            let _ = restore(&k);
                        }
                    }
                }
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_standalone_config_compatible() {
        let txt = r#"{"apps":[{"process":"patina","x":968,"y":0,"w":2472,"h":1394},{"process":"weixin","x":15,"y":196,"w":1103,"h":986}]}"#;
        let m = parse_config(txt);
        assert_eq!(m.len(), 2);
        assert_eq!(m["patina"], Rect { x: 968, y: 0, w: 2472, h: 1394 });
        assert_eq!(m["weixin"], Rect { x: 15, y: 196, w: 1103, h: 986 });
    }

    #[test]
    fn serialize_roundtrip_with_standalone() {
        let mut m = HashMap::new();
        m.insert("patina".to_string(), Rect { x: 968, y: 0, w: 2472, h: 1394 });
        let s = serialize_config(&m);
        assert!(s.contains("\"process\": \"patina\""));
        assert_eq!(parse_config(&s), m);
    }

    #[test]
    fn blacklist_covers_system_processes() {
        for p in ["explorer", "POWERSHELL", "window-keeper.exe", "agentdash-rust", "searchhost", "textinputhost"] {
            assert!(is_blacklisted(p), "{}", p);
        }
        for p in ["patina", "weixin", "chrome", "code"] {
            assert!(!is_blacklisted(p), "{}", p);
        }
    }

    #[test]
    fn clamp_preserves_valid_rect() {
        let r = Rect { x: 100, y: 100, w: 800, h: 600 };
        // 非 Windows（单测在宿主跑）原样返回；Windows 下落在主屏内也原样。
        let c = clamp_to_primary(r);
        assert_eq!(c.w, 800);
    }

    #[test]
    fn empty_and_bad_json_safe() {
        assert!(parse_config("").is_empty());
        assert!(parse_config("{bad").is_empty());
        assert!(parse_config(r#"{"apps":[]}"#).is_empty());
    }

    #[test]
    fn list_memorized_sorted() {
        // 用环境变量把 STORE 隔离，避免污染其它测试。
        let tmp = std::env::temp_dir().join("wk-list-memorized-test.json");
        std::env::set_var("AGENTDASH_RUST_WK_CONFIG", &tmp);
        let _ = std::fs::remove_file(&tmp);
        load();
        assert!(list_memorized().is_empty());
        let txt = r#"{"apps":[{"process":"weixin","x":1,"y":2,"w":3,"h":4},{"process":"patina","x":5,"y":6,"w":7,"h":8}]}"#;
        {
            let mut s = store().lock().unwrap();
            *s = parse_config(txt);
        }
        assert_eq!(list_memorized(), vec!["patina".to_string(), "weixin".to_string()]);
        std::env::remove_var("AGENTDASH_RUST_WK_CONFIG");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn status_json_lists_items_and_hides_paths() {
        let tmp = std::env::temp_dir().join("wk-status-json-test.json");
        std::env::set_var("AGENTDASH_RUST_WK_CONFIG", &tmp);
        let _ = std::fs::remove_file(&tmp);
        std::fs::write(&tmp, r#"{"apps":[{"process":"weixin","x":15,"y":196,"w":1103,"h":986}]}"#).unwrap();
        load();
        let s = status_json();
        assert!(s.contains("\"process\":\"weixin\""), "{}", s);
        assert!(s.contains("\"enabled\":true"), "{}", s);
        assert!(s.contains("\"items\":["), "{}", s);
        // 不暴露配置文件路径 / 本机绝对路径。
        assert!(!s.contains("wk-status-json-test"), "{}", s);
        assert!(!s.contains(":\\\\"), "{}", s);
        std::env::remove_var("AGENTDASH_RUST_WK_CONFIG");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn snapshot_remember_and_forget_persist() {
        let tmp = std::env::temp_dir().join("wk-snapshot-remember-test.json");
        std::env::set_var("AGENTDASH_RUST_WK_CONFIG", &tmp);
        let _ = std::fs::remove_file(&tmp);
        load();
        if let Ok(mut g) = focus_slot().lock() { *g = None; }
        // 没目标时返回 NoTarget，不写文件。
        assert_eq!(remember_current(), Err(RememberErr::NoTarget));
        assert!(!tmp.exists());
        // 模拟用户先点了目标窗口：快照线程记下 notepad。
        store_snapshot("notepad".to_string(), Rect { x: 100, y: 120, w: 800, h: 600 });
        assert_eq!(remember_current(), Ok("notepad".to_string()));
        let txt = std::fs::read_to_string(&tmp).unwrap();
        assert!(txt.contains("\"process\": \"notepad\""));
        assert!(txt.contains("\"x\": 100"));
        assert_eq!(list_memorized(), vec!["notepad".to_string()]);
        // 「不再记忆这个窗口位置」也走快照。
        assert_eq!(forget_current(), Ok("notepad".to_string()));
        assert!(list_memorized().is_empty());
        assert_eq!(forget_current(), Err(ForgetErr::NotMemorized));
        if let Ok(mut g) = focus_slot().lock() { *g = None; }
        std::env::remove_var("AGENTDASH_RUST_WK_CONFIG");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn stale_snapshot_is_ignored() {
        if let Ok(mut g) = focus_slot().lock() { *g = None; }
        store_snapshot("notepad".to_string(), Rect { x: 0, y: 0, w: 800, h: 600 });
        assert!(last_target().is_some());
        let old = Instant::now() - FOCUS_TTL - Duration::from_secs(1);
        store_snapshot_at("notepad".to_string(), Rect { x: 0, y: 0, w: 800, h: 600 }, old);
        assert!(last_target().is_none());
        assert_eq!(remember_current(), Err(RememberErr::NoTarget));
        if let Ok(mut g) = focus_slot().lock() { *g = None; }
    }

    /// r0.39 真机联调（默认跳过，手动 `AGENTDASH_WK_LIVE=1 cargo test live_capture -- --ignored` 才跑）：
    /// 用真实 Win32 窗口走一遍 capture_foreground → 快照 → remember_current 写盘 → restore 回位。
    #[test]
    #[ignore]
    #[cfg(windows)]
    fn live_capture_remember_restore() {
        use std::process::Command;
        let tmp = std::env::temp_dir().join("wk-live-test.json");
        let _ = std::fs::remove_file(&tmp);
        std::env::set_var("AGENTDASH_RUST_WK_CONFIG", &tmp);
        load();
        if let Ok(mut g) = focus_slot().lock() { *g = None; }

        // 拉起系统自带 charmap.exe（经典 Win32 窗口；Win10 里 notepad.exe 已搬到商店）。
        assert!(find_window("charmap").is_none(), "charmap already open; close it before the live test");
        let sysroot = std::env::var("SystemRoot").unwrap_or_else(|_| "C:\\Windows".into());
        let target = std::path::Path::new(&sysroot).join("System32").join("charmap.exe");
        let mut child = Command::new(&target).spawn().expect("spawn charmap");
        let hwnd = {
            let mut found = 0;
            for _ in 0..40 {
                std::thread::sleep(Duration::from_millis(150));
                if let Some(h) = find_window("charmap") { found = h; break; }
            }
            assert!(found != 0, "target window not found");
            found
        };
        unsafe {
            ShowWindow(hwnd, SW_RESTORE);
            SetWindowPos(hwnd, 0, 180, 200, 760, 520, SWP_NOZORDER | SWP_NOACTIVATE);
            // 置前台；Windows 前台锁可能拒绝，重试几次。
            for _ in 0..20 {
                windows_sys::Win32::UI::WindowsAndMessaging::SetForegroundWindow(hwnd);
                std::thread::sleep(Duration::from_millis(80));
                if windows_sys::Win32::UI::WindowsAndMessaging::GetForegroundWindow() == hwnd { break; }
            }
        }
        // 与线上托盘动作完全一致：读 capture_foreground 的结果存成快照，再调 remember_current。
        let mut cap = None;
        for _ in 0..30 {
            std::thread::sleep(Duration::from_millis(100));
            unsafe {
                if let Some((p, r)) = capture_foreground() {
                    if p == "charmap" { cap = Some((p, r)); break; }
                }
            }
        }
        let (proc, rect) = cap.expect("capture_foreground should see the target window");
        store_snapshot(proc.clone(), rect);
        assert_eq!(remember_current(), Ok("charmap".to_string()));
        let txt = std::fs::read_to_string(&tmp).unwrap();
        assert!(txt.contains("\"process\": \"charmap\""), "{}", txt);

        // 移走窗口，再 restore 应回到记忆位置（绝对坐标 + 大小）。
        unsafe { SetWindowPos(hwnd, 0, 40, 50, 500, 400, SWP_NOZORDER | SWP_NOACTIVATE); }
        assert!(restore("charmap"));
        std::thread::sleep(Duration::from_millis(250));
        let mut rc: RECT = unsafe { std::mem::zeroed() };
        unsafe { GetWindowRect(hwnd, &mut rc); }
        assert_eq!((rc.left, rc.top), (rect.x, rect.y));
        assert_eq!((rc.right - rc.left, rc.bottom - rc.top), (rect.w, rect.h));

        let _ = child.kill();
        let _ = child.wait();
        if let Ok(mut g) = focus_slot().lock() { *g = None; }
        std::env::remove_var("AGENTDASH_RUST_WK_CONFIG");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn save_failure_rolls_back_and_reports() {
        // 用普通文件占住父路径，让配置目录建不出来、写盘必失败。
        let base = std::env::temp_dir().join("wk-savefail-blocker");
        let _ = std::fs::remove_file(&base);
        let _ = std::fs::write(&base, b"x");
        let cfg = base.join("window-keeper.json");
        std::env::set_var("AGENTDASH_RUST_WK_CONFIG", &cfg);
        load();
        store_snapshot("notepad".to_string(), Rect { x: 1, y: 2, w: 800, h: 600 });
        assert_eq!(remember_current(), Err(RememberErr::SaveFailed));
        assert!(list_memorized().is_empty(), "保存失败必须回滚内存表");
        if let Ok(mut g) = focus_slot().lock() { *g = None; }
        std::env::remove_var("AGENTDASH_RUST_WK_CONFIG");
        let _ = std::fs::remove_file(&base);
    }
}
