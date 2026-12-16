//! r0.18：应用启动器 / 文件夹扫描（对齐 dashboard/server.py::launch + /api/folder）。
//! 只按 apps.json 白名单启动，不执行任意路径参数；同名进程优先切到已有窗口。
//! r0.19：exe 类型改用 CreateProcessW 并设工作目录为 exe 所在目录——OBS 等程序
//! 依赖相对 exe 的 locale/插件资源，ShellExecute 继承 r0.18 安装目录当 cwd 会报
//! 「Failed to find locale/en-US.ini」（进程还在但弹 Error 框，用户看到"打开了又报错"）。
use std::fs;
use std::path::{Path, PathBuf};

use windows_sys::Win32::Foundation::{CloseHandle, HWND, INVALID_HANDLE_VALUE, LPARAM};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
};
use windows_sys::Win32::System::Threading::{
    CreateProcessW, PROCESS_INFORMATION, STARTUPINFOW,
};
use windows_sys::Win32::UI::Shell::ShellExecuteW;
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetWindowThreadProcessId, IsWindowVisible, SetForegroundWindow, ShowWindow,
    SW_RESTORE, SW_SHOWNORMAL,
};

use crate::config;
use crate::json::{self, JVal};

#[derive(Clone, Debug)]
struct App {
    id: String,
    typ: String,
    target: String,
    proc: String,
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn str_field(v: &JVal, key: &str) -> String {
    v.get(key).and_then(|x| x.as_str()).unwrap_or("").to_string()
}

fn apps_from_config() -> Vec<App> {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    let cfg = json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()));
    match cfg.get("apps") {
        Some(JVal::Arr(xs)) => xs.iter().map(|a| App {
            id: str_field(a, "id"),
            typ: str_field(a, "type"),
            target: str_field(a, "target"),
            proc: str_field(a, "proc"),
        }).collect(),
        _ => Vec::new(),
    }
}

fn find_app(id: &str) -> Option<App> {
    apps_from_config().into_iter().find(|a| a.id == id)
}

/// 真正打开一个目标（ShellExecuteW "open"，等价 Python os.startfile）。
fn open_target(target: &str) -> bool {
    let file = wide(target);
    let op = wide("open");
    let rc = unsafe {
        ShellExecuteW(0, op.as_ptr(), file.as_ptr(),
                      std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL)
    };
    rc as isize > 32
}

/// r0.19：exe 类型专属启动——设工作目录为 exe 所在目录。
/// OBS 这类程序按相对 exe 的路径找 locale/插件；ShellExecute 不设 cwd，
/// 子进程继承 r0.18 安装目录当 cwd，就找不到 locale/en-US.ini 而弹 Error。
/// CreateProcessW + cwd=exe 目录后，OBS 正常启动无错误框（真机+本机双向验证）。
fn open_exe_with_cwd(target: &str) -> bool {
    let mut cmd = wide(target); // lpCommandLine 需可写 buffer
    let mut si: STARTUPINFOW = unsafe { std::mem::zeroed() };
    si.cb = std::mem::size_of::<STARTUPINFOW>() as u32;
    let mut pi: PROCESS_INFORMATION = unsafe { std::mem::zeroed() };
    let cwd = Path::new(target)
        .parent()
        .map(|p| wide(&p.to_string_lossy()))
        .unwrap_or_default();
    let cwd_ptr = if cwd.is_empty() { std::ptr::null() } else { cwd.as_ptr() };
    let ok = unsafe {
        CreateProcessW(
            std::ptr::null(),   // lpApplicationName: 用 lpCommandLine 解析
            cmd.as_mut_ptr(),
            std::ptr::null(),   // lpProcessAttributes
            std::ptr::null(),   // lpThreadAttributes
            0,                  // bInheritHandles
            0,                  // dwCreationFlags
            std::ptr::null(),   // lpEnvironment: 继承
            cwd_ptr,            // lpCurrentDirectory
            &si,
            &mut pi,
        )
    };
    if ok != 0 {
        // 句柄用不上，立刻关闭避免泄漏；进程独立继续运行。
        unsafe {
            if pi.hThread != 0 { CloseHandle(pi.hThread); }
            if pi.hProcess != 0 { CloseHandle(pi.hProcess); }
        }
        true
    } else {
        false
    }
}

/// 供「在电脑上开通 Pro」按钮调用：只打开白名单常量 URL，不接任意请求参数。
pub fn open_url(url: &str) -> bool {
    open_target(url)
}

fn find_pid(proc_name: &str) -> Option<u32> {
    let name = proc_name.to_ascii_lowercase();
    let snap = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
    if snap == INVALID_HANDLE_VALUE {
        return None;
    }
    let mut entry: PROCESSENTRY32W = unsafe { std::mem::zeroed() };
    entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
    let mut found = None;
    unsafe {
        if Process32FirstW(snap, &mut entry) != 0 {
            loop {
                let words: Vec<u16> = entry.szExeFile.iter().take_while(|&&u| u != 0).copied().collect();
                let file = String::from_utf16_lossy(&words).to_ascii_lowercase();
                if file == name {
                    found = Some(entry.th32ProcessID);
                    break;
                }
                if Process32NextW(snap, &mut entry) == 0 {
                    break;
                }
            }
        }
        CloseHandle(snap);
    }
    found
}

struct FindCtx {
    pid: u32,
    hwnd: HWND,
}

unsafe extern "system" fn enum_cb(hwnd: HWND, lparam: LPARAM) -> i32 {
    let ctx = &mut *(lparam as *mut FindCtx);
    let mut pid = 0u32;
    GetWindowThreadProcessId(hwnd, &mut pid);
    if pid == ctx.pid && IsWindowVisible(hwnd) != 0 {
        ctx.hwnd = hwnd;
        return 0;
    }
    1
}

fn activate_pid(pid: u32) -> bool {
    let mut ctx = FindCtx { pid, hwnd: 0 };
    unsafe {
        EnumWindows(Some(enum_cb), &mut ctx as *mut _ as LPARAM);
        if ctx.hwnd == 0 {
            return false;
        }
        ShowWindow(ctx.hwnd, SW_RESTORE);
        SetForegroundWindow(ctx.hwnd) != 0
    }
}

/// 纯逻辑版：exec / running / activate 可注入，单测不真开程序、不抢用户窗口。
fn launch_with(
    app: &App,
    exec: &dyn Fn(&str) -> bool,
    running: &dyn Fn(&str) -> Option<u32>,
    activate: &dyn Fn(u32) -> bool,
) -> (bool, String) {
    match app.typ.as_str() {
        "url" => {
            if exec(&app.target) {
                (true, "已在浏览器打开".into())
            } else {
                (false, "启动失败".into())
            }
        }
        "lnk" => {
            if !Path::new(&app.target).is_file() {
                return (false, "快捷方式不存在".into());
            }
            if exec(&app.target) {
                (true, "已启动".into())
            } else {
                (false, "启动失败".into())
            }
        }
        "exe" => {
            if !app.proc.is_empty() {
                if let Some(pid) = running(&app.proc) {
                    if activate(pid) {
                        return (true, "已切换到前台".into());
                    }
                    return (true, "已在运行".into());
                }
            }
            if !Path::new(&app.target).is_file() {
                return (false, "文件不存在".into());
            }
            if exec(&app.target) {
                (true, "已启动".into())
            } else {
                (false, "启动失败".into())
            }
        }
        _ => (false, "类型不对".into()),
    }
}

/// POST /api/launch：返回 (http code, JSON body)。
pub fn launch_by_id(id: &str) -> (u16, String) {
    let app = match find_app(id) {
        Some(a) => a,
        None => return (404, "{\"error\":\"unknown app\"}".into()),
    };
    // r0.19：exe 走 CreateProcessW+cwd，url/lnk 仍走 ShellExecute（快捷方式自带工作目录）。
    let typ = app.typ.clone();
    let dispatch_exec = move |target: &str| -> bool {
        if typ == "exe" { open_exe_with_cwd(target) } else { open_target(target) }
    };
    let (ok, msg) = launch_with(
        &app,
        &dispatch_exec,
        &find_pid,
        &activate_pid,
    );
    (if ok { 200 } else { 500 }, format!(
        "{{\"ok\":{},\"msg\":{}}}", ok, json::escape(&msg)))
}

// ---------------------------------------------------------------- /api/folder

fn norm_path(p: &str) -> String {
    let s = p.replace('/', "\\");
    let mut prefix = String::new();
    let mut parts: Vec<&str> = Vec::new();
    for comp in s.split('\\') {
        if comp.is_empty() || comp == "." {
            continue;
        }
        if comp == ".." {
            if parts.last().map(|x| *x != "..").unwrap_or(false) {
                parts.pop();
            } else if prefix.is_empty() {
                parts.push("..");
            }
            continue;
        }
        if prefix.is_empty() && comp.len() == 2 && comp.as_bytes()[1] == b':' {
            prefix = comp.to_ascii_uppercase();
            continue;
        }
        parts.push(comp);
    }
    let mut out = prefix;
    for part in parts {
        if !out.is_empty() {
            out.push('\\');
        }
        out.push_str(part);
    }
    out
}

fn inside(path: &str, root: &str) -> bool {
    let p = norm_path(path).trim_end_matches('\\').to_ascii_lowercase();
    let r = norm_path(root).trim_end_matches('\\').to_ascii_lowercase();
    !r.is_empty() && (p == r || p.starts_with(&(r + "\\")))
}

fn configured_folder() -> String {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    let cfg = json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()));
    let saved = cfg.get("folder").and_then(|v| v.as_str()).unwrap_or("").trim();
    if saved.is_empty() { crate::config_store::default_folder() } else { saved.to_string() }
}

/// GET /api/folder：列出扫描文件夹里的 .lnk / .exe / .url（带图标地址）。
pub fn folder_json(path_param: Option<&str>) -> (u16, String) {
    let folder = configured_folder();
    let path = match path_param {
        Some(p) if !p.trim().is_empty() => norm_path(p.trim()),
        _ => norm_path(&folder),
    };
    if !inside(&path, &folder) {
        return (403, "{\"error\":\"out of folder\"}".into());
    }
    let dir = PathBuf::from(&path);
    if !dir.is_dir() {
        return (404, "{\"error\":\"no such folder\"}".into());
    }
    let mut names: Vec<String> = match fs::read_dir(&dir) {
        Ok(rd) => rd.filter_map(|e| e.ok())
            .filter(|e| e.file_type().map(|t| t.is_file()).unwrap_or(false))
            .filter_map(|e| e.file_name().to_str().map(|s| s.to_string()))
            .collect(),
        Err(_) => Vec::new(),
    };
    names.sort_by_key(|n| n.to_ascii_lowercase());
    let token = config::token();
    let mut entries: Vec<JVal> = Vec::new();
    for name in names {
        let ext = Path::new(&name).extension().and_then(|e| e.to_str())
            .map(|e| e.to_ascii_lowercase()).unwrap_or_default();
        if !matches!(ext.as_str(), "lnk" | "exe" | "url") {
            continue;
        }
        let mut disp = Path::new(&name).file_stem().and_then(|s| s.to_str())
            .unwrap_or(&name).to_string();
        if disp.to_ascii_lowercase().ends_with(".exe") {
            disp.truncate(disp.len() - 4);
        }
        let full = dir.join(&name);
        let win = full.to_string_lossy().replace('/', "\\");
        let q = crate::hardware::quote_url(&win);
        entries.push(JVal::Obj(vec![
            ("name".into(), JVal::Str(disp)),
            ("file".into(), JVal::Str(name)),
            ("ext".into(), JVal::Str(format!(".{}", ext))),
            ("path".into(), JVal::Str(win.replace('\\', "/"))),
            ("icon".into(), JVal::Str(format!("/api/icon?p={}&k={}", q,
                crate::hardware::quote_url(&token)))),
        ]));
    }
    let body = JVal::Obj(vec![
        ("path".into(), JVal::Str(path.replace('/', "\\"))),
        ("entries".into(), JVal::Arr(entries)),
    ]).to_compact();
    (200, body)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn app(typ: &str, target: &str, proc: &str) -> App {
        App { id: "x".into(), typ: typ.into(), target: target.into(), proc: proc.into() }
    }

    #[test]
    fn url_launch_uses_browser_message() {
        let (ok, msg) = launch_with(&app("url", "https://x", ""),
            &|_| true, &|_| None, &|_| false);
        assert!(ok && msg == "已在浏览器打开");
        let (ok, _) = launch_with(&app("url", "https://x", ""),
            &|_| false, &|_| None, &|_| false);
        assert!(!ok);
    }

    #[test]
    fn missing_target_reports_python_message() {
        let (ok, msg) = launch_with(&app("lnk", "Z:/no/such.lnk", ""),
            &|_| true, &|_| None, &|_| false);
        assert!(!ok && msg == "快捷方式不存在");
        let (ok, msg) = launch_with(&app("exe", "Z:/no/such.exe", ""),
            &|_| true, &|_| None, &|_| false);
        assert!(!ok && msg == "文件不存在");
    }

    #[test]
    fn running_proc_prefers_window_activation() {
        let (ok, msg) = launch_with(&app("exe", "Z:/no/such.exe", "obs64.exe"),
            &|_| true, &|_| Some(42), &|p| p == 42);
        assert!(ok && msg == "已切换到前台");
        let (ok, msg) = launch_with(&app("exe", "Z:/no/such.exe", "obs64.exe"),
            &|_| true, &|_| Some(42), &|_| false);
        assert!(ok && msg == "已在运行");
    }

    #[test]
    fn folder_inside_checks_parent_escape() {
        assert!(inside("C:\\A\\B\\c.exe", "C:\\A\\B"));
        assert!(inside("C:/A/B/./c.exe", "C:\\A\\B"));
        assert!(!inside("C:\\A\\B2\\c.exe", "C:\\A\\B"));
        assert!(!inside("C:\\A\\..\\secret", "C:\\A\\B"));
    }

    #[test]
    fn norm_path_collapses_dots() {
        assert_eq!(norm_path("C:/A/B/../C"), "C:\\A\\C");
        assert_eq!(norm_path("C:\\A\\\\B"), "C:\\A\\B");
    }
}
