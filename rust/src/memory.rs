//! r0.43：内存清理工具（对齐 Wise Memory Optimizer 的最安全子集）。
//!
//! 红线（长生天尊 2026-12-20 定）：只做最安全的；主程序永远普通权限；
//! 深度清理才临时提权；跳过前台程序 / 关键系统进程；不写玄学营销词；
//! 数字只报真实变化（系统可用内存差值 + 实际修剪的工作集之和）。
//!
//! 自动清理默认关，用户设阈值才开；每 5 分钟检查一次；可选「仅 CPU 空闲（<5% 持续 5 分钟）」。
use std::collections::HashSet;
use std::ffi::{c_void, CString};
use std::fs;
use std::path::PathBuf;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::{CloseHandle, HWND, LPARAM};
use windows_sys::Win32::System::DataExchange::{CloseClipboard, EmptyClipboard, OpenClipboard};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
};
use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};
use windows_sys::Win32::System::ProcessStatus::{
    EmptyWorkingSet, GetPerformanceInfo, GetProcessMemoryInfo, PERFORMANCE_INFORMATION,
    PROCESS_MEMORY_COUNTERS,
};
use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};
use windows_sys::Win32::System::Threading::{GetCurrentProcessId, OpenProcess};
use windows_sys::Win32::UI::Shell::{IsUserAnAdmin, ShellExecuteW};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    EnumWindows, GetForegroundWindow, GetWindowThreadProcessId, IsWindowVisible, SW_HIDE,
};

use crate::config;

const GB: f64 = 1_073_741_824.0;
const MB: f64 = 1_048_576.0;
const MIN_WS: usize = 8 * 1_048_576; // 小于 8MB 的进程不值得动（低资源占用）

/// 真实系统内存快照：available 对齐任务管理器（Free + Cached），cached 用 GetPerformanceInfo 的 SystemCache。
#[derive(Clone, Copy, Debug, Default)]
pub struct Snapshot {
    pub total_gb: f64,
    pub avail_gb: f64,
    pub in_use_gb: f64,
    pub cached_gb: f64,
    pub avail_pct: f64,
}

fn round1(v: f64) -> f64 { (v * 10.0).round() / 10.0 }

pub fn snapshot() -> Snapshot {
    let mut m: MEMORYSTATUSEX = unsafe { std::mem::zeroed() };
    m.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
    if unsafe { GlobalMemoryStatusEx(&mut m) } == 0 {
        return Snapshot::default();
    }
    let total = m.ullTotalPhys as f64 / GB;
    let avail = m.ullAvailPhys as f64 / GB;
    let mut cached = 0.0;
    let mut p: PERFORMANCE_INFORMATION = unsafe { std::mem::zeroed() };
    p.cb = std::mem::size_of::<PERFORMANCE_INFORMATION>() as u32;
    if unsafe { GetPerformanceInfo(&mut p, p.cb) } != 0 {
        cached = p.SystemCache.saturating_mul(p.PageSize) as f64 / GB;
    }
    Snapshot {
        total_gb: round1(total),
        avail_gb: round1(avail),
        in_use_gb: round1(total - avail),
        cached_gb: round1(cached),
        avail_pct: if total > 0.0 { (avail / total * 100.0).round() } else { 0.0 },
    }
}

fn avail_bytes() -> u64 {
    let mut m: MEMORYSTATUSEX = unsafe { std::mem::zeroed() };
    m.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
    if unsafe { GlobalMemoryStatusEx(&mut m) } == 0 { 0 } else { m.ullAvailPhys }
}

/// r0.46：可用内存变化必须带符号，负值代表程序重新取回内存，不许 saturating 掉。
fn avail_delta_mb(before: u64, after: u64) -> i64 {
    (after as i64 - before as i64) / MB as i64
}

/// 前台 / 关键系统进程白名单：一律跳过，避免把正在用的程序或系统组件换出后卡顿。
pub fn is_protected(name: &str, pid: u32, fg_pid: u32, self_pid: u32) -> bool {
    if pid == 0 || pid == 4 || pid == fg_pid || pid == self_pid { return true; }
    let n = name.trim_end_matches('\0').to_ascii_lowercase();
    const PROTECTED: &[&str] = &[
        "system", "smss.exe", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe",
        "winlogon.exe", "svchost.exe", "dwm.exe", "explorer.exe", "fontdrvhost.exe",
        "audiodg.exe", "conhost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
        "textinputhost.exe", "shellexperiencehost.exe", "applicationframehost.exe",
        "runtimebroker.exe", "securityhealthservice.exe", "msmpeng.exe",
        "mpdefendercoreservice.exe", "spoolsv.exe", "logonui.exe", "lockapp.exe",
        "userinit.exe", "agentdash-rust.exe", "taskmgr.exe", "wmiprvse.exe",
    ];
    PROTECTED.contains(&n.as_str())
}

fn foreground_pid() -> u32 {
    let hwnd = unsafe { GetForegroundWindow() };
    if hwnd == 0 { return 0; }
    let mut pid = 0u32;
    unsafe { GetWindowThreadProcessId(hwnd, &mut pid) };
    pid
}

struct VisibleCtx {
    pids: Vec<u32>,
}

unsafe extern "system" fn visible_enum_cb(hwnd: HWND, lparam: LPARAM) -> i32 {
    let ctx = &mut *(lparam as *mut VisibleCtx);
    if IsWindowVisible(hwnd) != 0 {
        let mut pid = 0u32;
        GetWindowThreadProcessId(hwnd, &mut pid);
        if pid != 0 { ctx.pids.push(pid); }
    }
    1
}

/// r0.48：收集所有有可见顶层窗口的进程（用户正在用的程序）。
fn visible_window_pids() -> Vec<u32> {
    let mut ctx = VisibleCtx { pids: Vec::new() };
    unsafe { EnumWindows(Some(visible_enum_cb), &mut ctx as *mut _ as LPARAM); }
    ctx.pids
}

/// 只修剪后台进程工作集（EmptyWorkingSet），不动前台/系统进程、不碰内存压缩、不杀进程。
/// 返回 (系统可用内存增加 MB, 实际修剪工作集 MB, 跳过数, 处理数, 可用内存带符号变化 MB)。
/// r0.46：不要再 saturating 掉负值——程序重新取回内存时可用内存会回落，必须如实显示。
/// r0.48：只跳过自己拥有可见窗口的进程（用户正在看的界面保持不动）；
/// 同应用的辅助/子进程（无可见窗口）仍可整理。实测该策略修剪后 60 秒不回涨到清理前。
pub fn free_up_safe() -> (f64, f64, u32, u32, i64) {
    let before = avail_bytes();
    let fg = foreground_pid();
    let me = unsafe { GetCurrentProcessId() };
    let snap = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
    if snap as isize == -1 { return (0.0, 0.0, 0, 0, 0); }
    let mut entry: PROCESSENTRY32W = unsafe { std::mem::zeroed() };
    entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
    let mut entries: Vec<(u32, u32, String)> = Vec::new();
    let mut ok = unsafe { Process32FirstW(snap, &mut entry) };
    while ok != 0 {
        let name = String::from_utf16_lossy(&entry.szExeFile)
            .trim_end_matches('\0').to_ascii_lowercase();
        entries.push((entry.th32ProcessID, entry.th32ParentProcessID, name));
        ok = unsafe { Process32NextW(snap, &mut entry) };
    }
    unsafe { CloseHandle(snap) };
    let visible: HashSet<u32> = visible_window_pids().into_iter().collect();
    let mut skipped = 0u32;
    let mut done = 0u32;
    let mut trimmed = 0u64;
    for (pid, _, name) in &entries {
        let pid = *pid;
        if is_protected(name, pid, fg, me) || visible.contains(&pid) {
            skipped += 1;
            continue;
        }
        // PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_SET_QUOTA（EmptyWorkingSet 官方要求）
        let h = unsafe { OpenProcess(0x1000 | 0x0100, 0, pid) };
        if h != 0 {
            let mut mc: PROCESS_MEMORY_COUNTERS = unsafe { std::mem::zeroed() };
            mc.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
            if unsafe { GetProcessMemoryInfo(h, &mut mc, mc.cb) } != 0 && mc.WorkingSetSize >= MIN_WS {
                if unsafe { EmptyWorkingSet(h) } != 0 {
                    trimmed = trimmed.saturating_add(mc.WorkingSetSize as u64);
                    done += 1;
                } else {
                    skipped += 1;
                }
            } else {
                skipped += 1;
            }
            unsafe { CloseHandle(h) };
        } else {
            skipped += 1; // 权限不够 / 已退出，跳过，绝不提权
        }
    }
    let after = avail_bytes();
    let delta = avail_delta_mb(before, after);
    let gained = (delta.max(0) as f64 * 10.0).round() / 10.0;
    (gained, (trimmed as f64 / MB).round(), skipped, done, delta)
}

fn clear_clipboard() -> bool {
    unsafe {
        if OpenClipboard(0) == 0 { return false; }
        let ok = EmptyClipboard() != 0;
        CloseClipboard();
        ok
    }
}

/// 深度释放：清 Standby 列表（提权子进程）+ 再修剪后台工作集；仅在管理员子进程里调用。
fn purge_standby() -> bool {
    type NtSet = unsafe extern "system" fn(u32, *const c_void, u32) -> i32;
    let ntdll = crate::winutil::wide("ntdll.dll");
    let module = unsafe { LoadLibraryW(ntdll.as_ptr()) };
    if module == 0 { return false; }
    let name = CString::new("NtSetSystemInformation").unwrap();
    let addr = unsafe { GetProcAddress(module, name.as_ptr() as *const u8) };
    if addr.is_none() { return false; }
    let f: NtSet = unsafe { std::mem::transmute(addr.unwrap()) };
    // SystemMemoryListInformation=80；MemoryPurgeStandbyList=3（0 表示成功）。
    let mut command: i32 = 3;
    let rc = unsafe { f(80, &mut command as *const i32 as *const c_void, 4) };
    rc == 0
}

// ---------------------------------------------------------------- 配置

fn config_num(key: &str, default: u32, min: u32, max: u32) -> u32 {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    let v = crate::json::parse(&raw)
        .and_then(|j| j.get(key).and_then(|x| x.as_f64()))
        .unwrap_or(default as f64) as u32;
    v.clamp(min, max)
}

fn config_bool(key: &str, default: bool) -> bool {
    let raw = fs::read_to_string(config::apps_path()).unwrap_or_default();
    crate::json::parse(&raw)
        .and_then(|j| j.get(key).and_then(|x| x.as_bool()))
        .unwrap_or(default)
}

pub fn auto_enabled() -> bool { config_bool("mem_auto", false) }
pub fn threshold_pct() -> u32 { config_num("mem_threshold", 20, 5, 80) }
pub fn min_release_mb() -> u32 { config_num("mem_min_release_mb", 100, 0, 4096) }
pub fn cpu_idle_enabled() -> bool { config_bool("mem_cpu_idle", true) }
pub fn clipboard_enabled() -> bool { config_bool("mem_clear_clipboard", false) }

fn result_path() -> PathBuf {
    let mut p = std::env::temp_dir();
    p.push(format!("agentdash-memory-deep-{}.json", std::process::id()));
    p
}

/// 子进程入口（提权后）：只做深度释放，写结果文件后退出，绝不启动服务/托盘。
pub fn cli_deep_free(args: &[String]) -> Option<i32> {
    if !args.iter().any(|a| a == "--memory-deep-free") { return None; }
    let out = args.iter().position(|a| a == "--result")
        .and_then(|i| args.get(i + 1)).cloned().unwrap_or_default();
    let before = snapshot();
    let admin = unsafe { IsUserAnAdmin() } != 0;
    let purged = admin && purge_standby();
    let (gained, trimmed, skipped, done, delta) = free_up_safe();
    let clip = if clipboard_enabled() { clear_clipboard() } else { false };
    let after = snapshot();
    let body = format!(
        "{{\"ok\":true,\"admin\":{},\"standby_purged\":{},\"before\":{},\"after\":{},\"before_avail_pct\":{},\"after_avail_pct\":{},\"released_mb\":{},\"delta_mb\":{},\"trimmed_mb\":{},\"skipped\":{},\"processed\":{},\"clipboard_cleared\":{}}}",
        admin, purged, snap_json(before), snap_json(after), before.avail_pct, after.avail_pct,
        gained, delta, trimmed, skipped, done, clip);
    if !out.is_empty() { let _ = fs::write(&out, body.as_bytes()); }
    println!("{}", body);
    Some(if admin && purged { 0 } else { 1 })
}

/// 父进程：ShellExecuteW runas 起一次性提权子进程，等结果文件（不常驻管理员）。
pub fn deep_free_json() -> String {
    let exe = match std::env::current_exe() { Ok(p) => p, Err(_) => return "{\"ok\":false,\"error\":\"no_exe\"}".into() };
    let out = result_path();
    let _ = fs::remove_file(&out);
    let params = format!("--memory-deep-free --result \"{}\"", out.to_string_lossy());
    let file = crate::winutil::wide(exe.to_string_lossy().as_ref());
    let arg = crate::winutil::wide(&params);
    let rc = unsafe { ShellExecuteW(0, crate::winutil::wide("runas").as_ptr(), file.as_ptr(),
        arg.as_ptr(), std::ptr::null(), SW_HIDE) };
    if (rc as isize) <= 32 {
        return "{\"ok\":false,\"error\":\"uac_cancelled_or_failed\"}".into();
    }
    for _ in 0..120 {
        if let Ok(raw) = fs::read_to_string(&out) {
            if crate::json::parse(&raw).is_some() {
                let _ = fs::remove_file(&out);
                return raw;
            }
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    "{\"ok\":false,\"error\":\"deep_free_timeout\"}".into()
}

fn snap_json(s: Snapshot) -> String {
    format!("{{\"total_gb\":{},\"avail_gb\":{},\"in_use_gb\":{},\"cached_gb\":{},\"avail_pct\":{}}}",
        s.total_gb, s.avail_gb, s.in_use_gb, s.cached_gb, s.avail_pct)
}

pub fn status_json() -> String {
    let s = snapshot();
    format!("{{\"ok\":true,\"memory\":{},\"config\":{{\"mem_auto\":{},\"mem_threshold\":{},\"mem_min_release_mb\":{},\"mem_cpu_idle\":{},\"mem_clear_clipboard\":{}}}}}",
        snap_json(s), auto_enabled(), threshold_pct(), min_release_mb(),
        cpu_idle_enabled(), clipboard_enabled())
}

/// 一键释放（不提权，跳过前台/系统进程）；返回真实前后数字。
pub fn free_json() -> String {
    let before = snapshot();
    let (gained, trimmed, skipped, done, delta) = free_up_safe();
    let clip = if clipboard_enabled() { clear_clipboard() } else { false };
    let after = snapshot();
    let body = format!(
        "{{\"ok\":true,\"before\":{},\"after\":{},\"released_mb\":{},\"delta_mb\":{},\"trimmed_mb\":{},\"skipped\":{},\"processed\":{},\"clipboard_cleared\":{}}}",
        snap_json(before), snap_json(after), gained, delta, trimmed, skipped, done, clip);
    crate::tray::notify(&format!(
        "AgentDash 内存整理 / Memory tidy\n已修剪后台工作集 Trimmed: {} MB（处理 {}，跳过 {}）\n已用内存 In use: {} → {} GB / 全部 total {} GB\n可用内存 Available: {} → {} GB ({}{} MB，短时 brief)\n只整理无可见窗口后台进程；程序取回后会回涨属正常",
        trimmed, done, skipped,
        before.in_use_gb, after.in_use_gb, before.total_gb,
        before.avail_gb, after.avail_gb, if delta > 0 { "+" } else { "" }, delta));
    body
}

// ---------------------------------------------------------------- 自动优化

static LAST_RUN: Mutex<Option<Instant>> = Mutex::new(None);

/// 每 5 分钟检查：可用低于阈值 + 可选 CPU 空闲（<5% 持续 5 分钟）才释放；
/// 默认关，未设阈值不动作；释放量不足 min_release 不打扰用户。
pub fn auto_tick() {
    if !auto_enabled() { return; }
    let s = snapshot();
    if s.avail_pct >= threshold_pct() as f64 { return; }
    if cpu_idle_enabled() {
        let cpu = crate::sysinfo::cpu_snapshot().0;
        if cpu >= 5.0 { return; }
    }
    if let Ok(mut last) = LAST_RUN.lock() {
        if let Some(at) = *last {
            if at.elapsed() < Duration::from_secs(300) { return; }
        }
        *last = Some(Instant::now());
    }
    let before = snapshot();
    let (gained, _trimmed, skipped, done, _delta) = free_up_safe();
    if clipboard_enabled() { let _ = clear_clipboard(); }
    let after = snapshot();
    if gained >= min_release_mb() as f64 {
        crate::tray::notify(&format!(
            "AgentDash 自动整理 / Auto memory tidy\n可用内存短时 Available briefly: {} → {} GB (+{} MB)\n只整理无可见窗口后台进程；程序取回后会回涨属正常 skipped {}",
            before.avail_gb, after.avail_gb, gained, skipped + done));
    }
}

pub fn start() {
    let _ = std::thread::Builder::new().name("memory-auto".into()).spawn(|| loop {
        auto_tick();
        crate::tray::refresh_memory_tip();
        std::thread::sleep(Duration::from_secs(300));
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn protect_foreground_and_system_processes() {
        assert!(is_protected("chrome.exe", 123, 123, 999));   // 前台
        assert!(is_protected("SVCHOST.EXE", 456, 123, 999));  // 关键系统进程
        assert!(is_protected("agentdash-rust.exe", 789, 123, 999)); // 自己
        assert!(!is_protected("chrome.exe", 456, 123, 999));  // 后台普通程序可修剪
    }

    #[test]
    fn snapshot_is_sane_on_windows() {
        let s = snapshot();
        assert!(s.total_gb > 0.0, "total memory must be reported");
        assert!(s.avail_gb <= s.total_gb && s.avail_pct <= 100.0);
        assert!(s.cached_gb <= s.total_gb);
    }

    #[test]
    fn deep_free_cli_is_opt_in() {
        let args = vec!["agentdash-rust".to_string(), "--watchdog-check".to_string()];
        assert!(cli_deep_free(&args).is_none());
    }

    #[test]
    fn avail_delta_keeps_negative_when_apps_reclaim_memory() {
        let mb = MB as u64;
        assert_eq!(avail_delta_mb(10 * mb, 13 * mb), 3);
        assert_eq!(avail_delta_mb(13 * mb, 10 * mb), -3);
        assert_eq!(avail_delta_mb(10 * mb, 10 * mb), 0);
    }

    #[test]
    fn visible_window_pids_callable() {
        let _ = visible_window_pids();
    }
}
