//! 硬件信息与进程采集（r0.02 起；r0.17 补齐 sysinfo 磁盘/屏幕/GPU/OS、进程磁盘 IO、
//! 内存 TOP 聚合、应用启动器状态）。全部走 Win32 API，失败返回安全默认，绝不让 /api/stats 500。
use std::collections::HashMap;
use std::ffi::OsString;
use std::os::windows::ffi::OsStringExt;
use std::path::Path;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::{CloseHandle, FILETIME, INVALID_HANDLE_VALUE};
use windows_sys::Win32::Storage::FileSystem::{
    GetDiskFreeSpaceExW, GetDriveTypeW, GetLogicalDriveStringsW,
};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
};
use windows_sys::Win32::System::Power::{
    CallNtPowerInformation, ProcessorInformation, PROCESSOR_POWER_INFORMATION,
};
use windows_sys::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS};
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_LOCAL_MACHINE, KEY_READ,
};
use windows_sys::Win32::System::SystemInformation::{
    GetComputerNameExW, GetLogicalProcessorInformationEx, GetSystemInfo,
};
use windows_sys::Win32::System::Threading::{
    GetProcessIoCounters, GetProcessTimes, OpenProcess, IO_COUNTERS,
    PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows_sys::Win32::UI::WindowsAndMessaging::{GetSystemMetrics, SetProcessDPIAware};

/// 读注册表字符串值（HKLM），对齐 Python 的 reg()。
fn reg_str(path: &str, name: &str) -> String {
    let wide_path: Vec<u16> = path.encode_utf16().chain(std::iter::once(0)).collect();
    let wide_name: Vec<u16> = name.encode_utf16().chain(std::iter::once(0)).collect();
    let mut key: HKEY = 0;
    let rc = unsafe {
        RegOpenKeyExW(HKEY_LOCAL_MACHINE, wide_path.as_ptr(), 0, KEY_READ, &mut key)
    };
    if rc != 0 {
        return String::new();
    }
    let mut kind: u32 = 0;
    let mut data: Vec<u8> = vec![0; 2048];
    let mut len = data.len() as u32;
    let rc = unsafe {
        RegQueryValueExW(key, wide_name.as_ptr(), std::ptr::null(), &mut kind,
                         data.as_mut_ptr(), &mut len)
    };
    unsafe { RegCloseKey(key) };
    if rc != 0 {
        return String::new();
    }
    // REG_SZ(1) / REG_EXPAND_SZ(2) 是 UTF-16
    if kind == 1 || kind == 2 {
        let units = (len as usize / 2).min(1024);
        let words: Vec<u16> = data[..units * 2]
            .chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]]))
            .collect();
        let s = OsString::from_wide(&words).to_string_lossy().to_string();
        s.trim_end_matches('\0').trim().to_string()
    } else {
        String::new()
    }
}

/// 读注册表 DWORD 值（HKLM），读不到返回 None。
fn reg_dword(path: &str, name: &str) -> Option<u32> {
    let wide_path: Vec<u16> = path.encode_utf16().chain(std::iter::once(0)).collect();
    let wide_name: Vec<u16> = name.encode_utf16().chain(std::iter::once(0)).collect();
    let mut key: HKEY = 0;
    let rc = unsafe {
        RegOpenKeyExW(HKEY_LOCAL_MACHINE, wide_path.as_ptr(), 0, KEY_READ, &mut key)
    };
    if rc != 0 {
        return None;
    }
    let mut kind: u32 = 0;
    let mut val: u32 = 0;
    let mut len = 4u32;
    let rc = unsafe {
        RegQueryValueExW(key, wide_name.as_ptr(), std::ptr::null(), &mut kind,
                         &mut val as *mut u32 as *mut u8, &mut len)
    };
    unsafe { RegCloseKey(key) };
    if rc != 0 || kind != 4 {
        return None;
    }
    Some(val)
}

fn clean_cpu(s: &str) -> String {
    s.replace("(R)", "").replace("(TM)", "").replace("CPU", "")
        .replace("  ", " ").trim().to_string()
}

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

// ---------------------------------------------------------------- 磁盘 / 屏幕 / 系统

struct DiskInfo {
    mnt: String,
    total_gb: f64,
    free_gb: f64,
    pct: f64,
}

/// 固定/可移动磁盘分区（跳过光驱与网络盘），对齐 psutil.disk_partitions(all=False)。
fn disks() -> Vec<DiskInfo> {
    let mut out = Vec::new();
    let mut buf = vec![0u16; 512];
    let n = unsafe { GetLogicalDriveStringsW(buf.len() as u32, buf.as_mut_ptr()) } as usize;
    if n == 0 || n > buf.len() {
        return out;
    }
    let mut start = 0usize;
    while start < n {
        let end = buf[start..n].iter().position(|&c| c == 0).map(|i| start + i).unwrap_or(n);
        if end == start {
            break;
        }
        let root = &buf[start..=end];
        let seg_len = end - start;
        let kind = unsafe { GetDriveTypeW(root.as_ptr()) };
        start = end + 1;
        // 2=DRIVE_REMOVABLE 3=DRIVE_FIXED；光驱/网络盘/未知盘跳过
        if kind != 2 && kind != 3 {
            continue;
        }
        let mut free_avail: u64 = 0;
        let mut total: u64 = 0;
        let mut free: u64 = 0;
        let ok = unsafe {
            GetDiskFreeSpaceExW(root.as_ptr(), &mut free_avail, &mut total, &mut free)
        };
        if ok == 0 || total == 0 {
            continue;
        }
        let letter = OsString::from_wide(&root[..seg_len]).to_string_lossy().to_string();
        let mnt = letter.trim_end_matches('\\').to_string();
        let total_gb = total as f64 / 1_073_741_824.0;
        let free_gb = free as f64 / 1_073_741_824.0;
        let pct = ((total - free) as f64 / total as f64 * 1000.0).round() / 10.0;
        out.push(DiskInfo { mnt, total_gb: round1(total_gb), free_gb: round1(free_gb), pct });
    }
    out
}

/// 实时磁盘用量（d.disk，取前 3 块）。
pub fn disks_json() -> String {
    let esc = super::json::escape;
    let items: Vec<String> = disks().into_iter().take(3).map(|d| {
        format!("{{\"mnt\":{},\"pct\":{},\"free\":{},\"total\":{}}}",
                esc(&d.mnt), d.pct, d.free_gb, d.total_gb)
    }).collect();
    format!("[{}]", items.join(","))
}

fn screen_size() -> String {
    unsafe {
        SetProcessDPIAware();
        let w = GetSystemMetrics(0);
        let h = GetSystemMetrics(1);
        if w > 0 && h > 0 { format!("{}x{}", w, h) } else { String::new() }
    }
}

fn host_name() -> String {
    let mut buf = [0u16; 256];
    let mut size = buf.len() as u32;
    // 1 = ComputerNameDnsHostname（和 socket.gethostname() 一致）
    let ok = unsafe { GetComputerNameExW(1, buf.as_mut_ptr(), &mut size) };
    if ok == 0 {
        return String::new();
    }
    let units = (size as usize).min(buf.len());
    OsString::from_wide(&buf[..units]).to_string_lossy().trim_end_matches('\0').to_string()
}

fn os_info() -> (String, String) {
    let key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion";
    let major = reg_dword(key, "CurrentMajorVersionNumber").unwrap_or(10);
    let minor = reg_dword(key, "CurrentMinorVersionNumber").unwrap_or(0);
    let build = reg_str(key, "CurrentBuildNumber");
    let os = format!("Windows {}", major);
    let os_ver = if build.is_empty() {
        format!("{}.{}", major, minor)
    } else {
        format!("{}.{}.{}", major, minor, build)
    };
    (os, os_ver)
}

fn arch_name() -> &'static str {
    match std::env::consts::ARCH {
        "x86_64" => "AMD64",
        "aarch64" => "ARM64",
        "x86" => "x86",
        other => other,
    }
}

fn physical_cores() -> usize {
    // RelationProcessorCore = 0；先问长度再分配缓冲
    let mut len: u32 = 0;
    unsafe { GetLogicalProcessorInformationEx(0, std::ptr::null_mut(), &mut len) };
    if len == 0 {
        return logical_cores();
    }
    let mut buf = vec![0u8; len as usize + 16];
    let ok = unsafe {
        GetLogicalProcessorInformationEx(0, buf.as_mut_ptr() as *mut _, &mut len)
    };
    if ok == 0 {
        return logical_cores();
    }
    let mut count = 0usize;
    let mut off = 0usize;
    while off + 8 <= len as usize {
        let rel = u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]]);
        let size = u32::from_le_bytes([buf[off + 4], buf[off + 5], buf[off + 6], buf[off + 7]]) as usize;
        if size < 8 {
            break;
        }
        if rel == 0 {
            count += 1;
        }
        off += size;
    }
    if count > 0 { count } else { logical_cores() }
}

fn logical_cores() -> usize {
    let mut si: windows_sys::Win32::System::SystemInformation::SYSTEM_INFO =
        unsafe { std::mem::zeroed() };
    unsafe { GetSystemInfo(&mut si) };
    (si.dwNumberOfProcessors as usize).max(1)
}

/// CPU 频率（MHz）：(max, current 平均)。走 CallNtPowerInformation(ProcessorInformation)。
pub fn cpu_freq_mhz() -> (u32, u32) {
    let n = logical_cores();
    let bytes = n * std::mem::size_of::<PROCESSOR_POWER_INFORMATION>();
    let mut buf: Vec<PROCESSOR_POWER_INFORMATION> = vec![unsafe { std::mem::zeroed() }; n];
    let status = unsafe {
        CallNtPowerInformation(
            ProcessorInformation,
            std::ptr::null(),
            0,
            buf.as_mut_ptr() as *mut std::ffi::c_void,
            bytes as u32,
        )
    };
    if status != 0 {
        return (0, 0);
    }
    let max = buf.iter().map(|p| p.MaxMhz).max().unwrap_or(0);
    let cur_sum: u64 = buf.iter().map(|p| p.CurrentMhz as u64).sum();
    let cur = (cur_sum / n as u64) as u32;
    (max, cur)
}

/// 静态 GPU 信息（name / driver）：nvidia-smi，60 秒缓存。
static GPU_STATIC: Mutex<Option<(Instant, (String, String))>> = Mutex::new(None);

fn gpu_static() -> (String, String) {
    if let Ok(g) = GPU_STATIC.lock() {
        if let Some((at, v)) = g.as_ref() {
            if at.elapsed() < Duration::from_secs(60) {
                return v.clone();
            }
        }
    }
    let mut out = (String::new(), String::new());
    if let Some(r) = super::tether::run_program(
        Path::new("nvidia-smi"),
        &["--query-gpu=name,driver_version", "--format=csv,noheader"],
        6,
    ) {
        if r.ok {
            if let Some(line) = r.text.lines().next() {
                let p: Vec<&str> = line.split(',').map(|s| s.trim()).collect();
                if !p.is_empty() {
                    out.0 = p[0].to_string();
                }
                if p.len() > 1 {
                    out.1 = p[1].to_string();
                }
            }
        }
    }
    if let Ok(mut g) = GPU_STATIC.lock() {
        *g = Some((Instant::now(), out.clone()));
    }
    out
}

/// 系统信息：CPU 型号 / 核心 / 主板 / BIOS / 内存总量 / 磁盘 / GPU / OS / 主机名 / 屏幕。
/// 对齐 Python collect_sysinfo 的字段。
pub fn sysinfo_json() -> String {
    let cpu = clean_cpu(&reg_str(
        r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString"));
    let board = r"HARDWARE\DESCRIPTION\System\BIOS";
    let manufacturer = reg_str(board, "BaseBoardManufacturer");
    let product = reg_str(board, "BaseBoardProduct");
    let sys_manufacturer = reg_str(board, "SystemManufacturer");
    let sys_product = reg_str(board, "SystemProductName");
    let bios_vendor = reg_str(board, "BIOSVendor");
    let bios_version = reg_str(board, "BIOSVersion");
    let bios_date = reg_str(board, "BIOSReleaseDate");
    let board_s = format!("{} {}", manufacturer, product).trim().to_string();
    let model_s = format!("{} {}", sys_manufacturer, sys_product).trim().to_string();
    let bios_s = format!("{} {}", bios_vendor, bios_version).trim().to_string();
    let bios_date_s: String = bios_date.chars().take(10).collect();

    let (_used, total, _pct) = super::sysinfo::memory();
    let (max_mhz, _cur) = cpu_freq_mhz();
    let freq_max = ((max_mhz as f64 / 1000.0) * 100.0).round() / 100.0;
    let (gpu_name, gpu_driver) = gpu_static();
    let (os, os_ver) = os_info();
    let esc = super::json::escape;

    let disk_items: Vec<String> = disks().into_iter().take(4).map(|d| {
        format!("{{\"mnt\":{},\"total\":{}}}", esc(&d.mnt), d.total_gb)
    }).collect();

    format!(
        concat!(
            "{{\"cpu\":{},\"cores\":{},\"threads\":{},\"freq_max\":{},",
            "\"board\":{},\"model\":{},\"bios\":{},\"bios_date\":{},",
            "\"mem_total\":{},\"disks\":[{}],\"gpu\":{{\"name\":{},\"driver\":{}}},",
            "\"os\":{},\"os_ver\":{},\"host\":{},\"screen\":{},\"arch\":{}}}"
        ),
        esc(&cpu), physical_cores(), logical_cores(), freq_max,
        esc(&board_s), esc(&model_s), esc(&bios_s), esc(&bios_date_s),
        total, disk_items.join(","),
        esc(&gpu_name), esc(&gpu_driver),
        esc(&os), esc(&os_ver), esc(&host_name()), esc(&screen_size()), esc(arch_name())
    )
}

// ---- 进程采集 ----
struct ProcCpu { cpu_time: u64, at: Instant }
struct ProcIo { rb: u64, wb: u64, at: Instant }

static PROC_CPU: Mutex<Option<HashMap<u32, ProcCpu>>> = Mutex::new(None);
static PROC_IO: Mutex<Option<HashMap<u32, ProcIo>>> = Mutex::new(None);

fn ft_to_u64(ft: FILETIME) -> u64 {
    ((ft.dwHighDateTime as u64) << 32) | (ft.dwLowDateTime as u64)
}

#[derive(Clone)]
pub struct ProcRow {
    pub name: String,      // 原始名（可能带 .exe）
    pub cpu: f64,          // 占整机百分比
    pub mem_mb: f64,
    pub rss_bytes: u64,
    pub disk_r: f64,       // KB/s
    pub disk_w: f64,
}

pub struct ProcSnap {
    pub rows: Vec<ProcRow>,
}

pub fn snapshot_procs() -> ProcSnap {
    let snapshot = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
    if snapshot == INVALID_HANDLE_VALUE {
        return ProcSnap { rows: Vec::new() };
    }
    let mut entry: PROCESSENTRY32W = unsafe { std::mem::zeroed() };
    entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
    let mut rows: Vec<ProcRow> = Vec::new();
    let now = Instant::now();
    let logical = logical_cores().max(1) as f64;

    let mut cpu_guard = PROC_CPU.lock().unwrap();
    if cpu_guard.is_none() {
        *cpu_guard = Some(HashMap::new());
    }
    let cpu_cache = cpu_guard.as_mut().unwrap();
    let mut io_guard = PROC_IO.lock().unwrap();
    if io_guard.is_none() {
        *io_guard = Some(HashMap::new());
    }
    let io_cache = io_guard.as_mut().unwrap();

    unsafe {
        if Process32FirstW(snapshot, &mut entry) != 0 {
            loop {
                let pid = entry.th32ProcessID;
                let name_wide: Vec<u16> = entry.szExeFile.iter().take_while(|&&c| c != 0).copied().collect();
                let name = OsString::from_wide(&name_wide).to_string_lossy().to_string();
                if !pid_is_valid(pid) || name.is_empty() {
                    if Process32NextW(snapshot, &mut entry) == 0 { break; }
                    continue;
                }
                let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
                let mut cpu = 0.0f64;
                let mut mem_mb = 0.0f64;
                let mut rss_bytes = 0u64;
                let mut dr = 0.0f64;
                let mut dw = 0.0f64;
                if handle != 0 && handle != INVALID_HANDLE_VALUE {
                    let mut kt = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    let mut ut = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    let mut st = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    let mut et = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    if GetProcessTimes(handle, &mut kt, &mut et, &mut ut, &mut st) != 0 {
                        let cur = ft_to_u64(ut) + ft_to_u64(st);
                        if let Some(prev) = cpu_cache.get(&pid) {
                            let dt = now.duration_since(prev.at).as_secs_f64();
                            if dt > 0.0 {
                                cpu = (cur.saturating_sub(prev.cpu_time) as f64 / 10_000_000.0)
                                    / dt * 100.0 / logical;
                            }
                        }
                        cpu_cache.insert(pid, ProcCpu { cpu_time: cur, at: now });
                    }
                    // 内存 RSS：GetProcessMemoryInfo 的 WorkingSetSize（对齐 psutil rss）
                    let mut pmc: PROCESS_MEMORY_COUNTERS = std::mem::zeroed();
                    pmc.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
                    if GetProcessMemoryInfo(handle, &mut pmc, pmc.cb) != 0 {
                        rss_bytes = pmc.WorkingSetSize as u64;
                        mem_mb = pmc.WorkingSetSize as f64 / 1_048_576.0;
                    }
                    // 磁盘 IO 累计字节 → 速率 KB/s（对齐 psutil io_counters）
                    let mut io: IO_COUNTERS = std::mem::zeroed();
                    if GetProcessIoCounters(handle, &mut io) != 0 {
                        let rb = io.ReadTransferCount;
                        let wb = io.WriteTransferCount;
                        if let Some(prev) = io_cache.get(&pid) {
                            let dt = now.duration_since(prev.at).as_secs_f64().max(0.1);
                            dr = (rb.saturating_sub(prev.rb) as f64 / dt / 1024.0).max(0.0);
                            dw = (wb.saturating_sub(prev.wb) as f64 / dt / 1024.0).max(0.0);
                        }
                        io_cache.insert(pid, ProcIo { rb, wb, at: now });
                    }
                    CloseHandle(handle);
                }
                rows.push(ProcRow { name, cpu, mem_mb, rss_bytes, disk_r: dr, disk_w: dw });
                if Process32NextW(snapshot, &mut entry) == 0 { break; }
            }
        }
    }
    unsafe { CloseHandle(snapshot) };
    // 缓存别无限涨（对齐 Python 600 上限）
    if cpu_cache.len() > 600 { cpu_cache.clear(); }
    if io_cache.len() > 600 { io_cache.clear(); }
    ProcSnap { rows }
}

fn strip_exe(name: &str) -> String {
    if name.to_ascii_lowercase().ends_with(".exe") {
        name[..name.len() - 4].to_string()
    } else {
        name.to_string()
    }
}

/// 进程 top N（按 CPU 占用），对齐 Python collect_proc_top5 的字段。
pub fn proc_top5_json(snap: &ProcSnap, n: usize) -> String {
    let mut rows = snap.rows.clone();
    rows.sort_by(|a, b| b.cpu.partial_cmp(&a.cpu).unwrap_or(std::cmp::Ordering::Equal));
    let esc = super::json::escape;
    let items: Vec<String> = rows.into_iter().take(n).map(|r| {
        format!("{{\"name\":{},\"cpu\":{},\"mem\":{},\"disk_r\":{},\"disk_w\":{}}}",
                esc(&strip_exe(&r.name)), round1(r.cpu), round1(r.mem_mb),
                round1(r.disk_r), round1(r.disk_w))
    }).collect();
    format!("[{}]", items.join(","))
}

/// 内存 TOP N：按同名进程聚合 RSS，share = 相对第一名百分比（对齐 collect_top_procs）。
pub fn top_json(snap: &ProcSnap, n: usize) -> String {
    let rows = &snap.rows;
    let mut agg: HashMap<String, (String, u64)> = HashMap::new();
    for r in rows {
        let key = r.name.to_ascii_lowercase();
        let e = agg.entry(key).or_insert_with(|| (r.name.clone(), 0));
        e.1 = e.1.saturating_add(r.rss_bytes);
    }
    let mut items: Vec<(String, u64)> = agg.into_values().collect();
    items.sort_by(|a, b| b.1.cmp(&a.1));
    items.truncate(n);
    let top = items.first().map(|x| x.1).unwrap_or(1).max(1);
    let esc = super::json::escape;
    let out: Vec<String> = items.into_iter().map(|(name, rss)| {
        let share = (rss as f64 / top as f64 * 1000.0).round() / 10.0;
        format!("{{\"name\":{},\"mem\":{},\"share\":{}}}",
                esc(&strip_exe(&name)), round1(rss as f64 / 1_048_576.0), share)
    }).collect();
    format!("[{}]", out.join(","))
}

fn pid_is_valid(pid: u32) -> bool {
    pid > 4 && pid != u32::MAX
}

// ---------------------------------------------------------------- 应用启动器（apps.json）

fn read_apps() -> Vec<super::json::JVal> {
    let raw = match std::fs::read_to_string(super::config::apps_path()) {
        Ok(s) => s,
        Err(_) => return Vec::new(),
    };
    match super::json::parse(&raw) {
        Some(v) => match v.get("apps") {
            Some(super::json::JVal::Arr(xs)) => xs.clone(),
            _ => Vec::new(),
        },
        None => Vec::new(),
    }
}

fn jstr(v: &super::json::JVal, key: &str) -> String {
    v.get(key).and_then(|x| x.as_str()).unwrap_or("").to_string()
}

/// url 的主机名（去掉 www.），对齐 Python urlparse(target).netloc.replace("www.", "")。
fn url_host(target: &str) -> String {
    let rest = target.split("://").nth(1).unwrap_or("");
    let host = rest.split(['/', '?', '#']).next().unwrap_or("");
    let host = host.rsplit('@').next().unwrap_or(host);
    host.replace("www.", "")
}

/// 轻量 percent-encode（对齐 urllib.parse.quote 默认 safe='/'）。
pub fn quote_url(s: &str) -> String {
    let mut out = String::new();
    for b in s.bytes() {
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.' | b'~' | b'/') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

/// r0.52：percent-decode（/api/icon 的 p 由 quote_url 编码，含 `%3A` 与中文）。
pub fn url_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(b.len());
    let mut i = 0usize;
    while i < b.len() {
        if b[i] == b'%' && i + 2 < b.len() {
            let hi = (b[i + 1] as char).to_digit(16);
            let lo = (b[i + 2] as char).to_digit(16);
            if let (Some(h), Some(l)) = (hi, lo) {
                out.push((h * 16 + l) as u8);
                i += 3;
                continue;
            }
        }
        out.push(b[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// d.apps：启动器按钮列表（对齐 Python apps_state）。
pub fn apps_json(snap: &ProcSnap) -> String {
    let apps = read_apps();
    let mut running: HashMap<String, f64> = HashMap::new();
    for r in &snap.rows {
        let key = r.name.to_ascii_lowercase();
        running.entry(key).or_insert(r.mem_mb);
    }
    let token = super::config::token();
    let esc = super::json::escape;
    let mut items = Vec::new();
    for a in &apps {
        let id = jstr(a, "id");
        if id.is_empty() {
            continue;
        }
        let name = jstr(a, "name");
        let typ = jstr(a, "type");
        let icon = jstr(a, "icon");
        let target = jstr(a, "target");
        let exists = if typ == "url" {
            true
        } else {
            let t = target.replace('/', "\\");
            !t.is_empty() && Path::new(&t).exists()
        };
        let is_running = if typ == "exe" {
            let proc = jstr(a, "proc").to_ascii_lowercase();
            !proc.is_empty() && running.contains_key(&proc)
        } else {
            false
        };
        let host = if typ == "url" { url_host(&target) } else { String::new() };
        let icon_url = if !icon.is_empty() {
            format!("/icons/{}", icon)
        } else if Path::new(&target.replace('/', "\\")).is_file() {
            format!("/api/icon?p={}&k={}", quote_url(&target), token)
        } else {
            String::new()
        };
        items.push(format!(
            "{{\"id\":{},\"name\":{},\"type\":{},\"icon\":{},\"host\":{},\"icon_url\":{},\"exists\":{},\"running\":{}}}",
            esc(&id), esc(&name), esc(&typ), esc(&icon), esc(&host),
            esc(&icon_url), exists, is_running
        ));
    }
    format!("[{}]", items.join(","))
}

/// d.procs：白名单里本地程序（exe）的运行状态（对齐 Python collect_procs，最多 5 条）。
pub fn procs_json(snap: &ProcSnap) -> String {
    let apps = read_apps();
    let mut running: HashMap<String, f64> = HashMap::new();
    for r in &snap.rows {
        let key = r.name.to_ascii_lowercase();
        running.entry(key).or_insert(round1(r.mem_mb));
    }
    let esc = super::json::escape;
    let mut items = Vec::new();
    for a in &apps {
        if jstr(a, "type") != "exe" {
            continue;
        }
        let proc = jstr(a, "proc").to_ascii_lowercase();
        let mem = running.get(&proc).copied();
        items.push(format!("{{\"name\":{},\"running\":{},\"mem\":{}}}",
            esc(&jstr(a, "name")), mem.is_some(), mem.unwrap_or(0.0)));
        if items.len() >= 5 {
            break;
        }
    }
    format!("[{}]", items.join(","))
}

#[cfg(test)]
mod capture_test {
    use super::*;
    #[test]
    fn print_sysinfo_and_procs() {
        println!("SYSINFO = {}", sysinfo_json());
        let snap = snapshot_procs();
        println!("PROCS = {}", proc_top5_json(&snap, 3));
        println!("TOP = {}", top_json(&snap, 3));
        println!("APPS = {}", apps_json(&snap));
        println!("DISKS = {}", disks_json());
    }

    #[test]
    fn url_host_strips_www_and_path() {
        assert_eq!(url_host("https://www.youtube.com/feed"), "youtube.com");
        assert_eq!(url_host("https://example.com:8080/x?y=1"), "example.com:8080");
        assert_eq!(url_host(""), "");
    }

    #[test]
    fn quote_url_encodes_space_and_cjk() {
        assert_eq!(quote_url("D:/a b/c.exe"), "D%3A/a%20b/c.exe");
    }

    #[test]
    fn url_decode_restores_quote_url_output() {
        let p = "D:/Desktop/杂/A/YouTube.lnk";
        assert_eq!(url_decode(&quote_url(p)), p);
        assert_eq!(url_decode("D%3A/a%20b/c.exe"), "D:/a b/c.exe");
        assert_eq!(url_decode("no-percent"), "no-percent");
        assert_eq!(url_decode("%E4%B8%AD"), "中");
    }
}
