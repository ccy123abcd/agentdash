//! 硬件信息与进程采集（r0.02），对齐 Python 版 collect_sysinfo / collect_procs。
//! 全部走 Win32 API，失败返回安全默认。
use std::collections::HashMap;
use std::ffi::OsString;
use std::os::windows::ffi::OsStringExt;
use std::sync::Mutex;
use std::time::Instant;

use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
use windows_sys::Win32::System::Diagnostics::ToolHelp::{
    CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
};
use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegOpenKeyExW, RegQueryValueExW, HKEY, HKEY_LOCAL_MACHINE, KEY_READ,
};
use windows_sys::Win32::System::Threading::{
    GetProcessTimes, OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION,
};
use windows_sys::Win32::System::ProcessStatus::{
    GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS,
};
use windows_sys::Win32::Foundation::FILETIME;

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

fn clean_cpu(s: &str) -> String {
    s.replace("(R)", "").replace("(TM)", "").replace("CPU", "")
        .replace("  ", " ").trim().to_string()
}

/// 系统信息：CPU 型号 / 核心 / 主板 / BIOS / 内存总量。对齐 Python collect_sysinfo 的核心字段。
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

    let (used, total, _pct) = super::sysinfo::memory();
    let cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1);
    let (logical, physical) = core_counts();

    let esc = super::json::escape;
    format!(
        concat!(
            "{{\"cpu\":{},\"cores\":{},\"threads\":{},\"freq_max\":0,",
            "\"board\":{},\"model\":{},\"bios\":{},\"bios_date\":{},",
            "\"mem_total\":{},\"disks\":[],\"gpu\":{{\"name\":\"\",\"driver\":\"\"}},",
            "\"os\":\"Windows\",\"os_ver\":\"\",\"host\":\"\",\"screen\":\"\",\"arch\":\"AMD64\"}}"
        ),
        esc(&cpu), physical, logical,
        esc(&board_s), esc(&model_s), esc(&bios_s), esc(&bios_date_s),
        total
    )
}

fn core_counts() -> (usize, usize) {
    let mut si: windows_sys::Win32::System::SystemInformation::SYSTEM_INFO =
        unsafe { std::mem::zeroed() };
    unsafe { windows_sys::Win32::System::SystemInformation::GetSystemInfo(&mut si) };
    let logical = si.dwNumberOfProcessors as usize;
    // 物理核数：一期用逻辑核数近似（精确要 GetLogicalProcessorInformationEx）
    (logical, logical.max(1))
}

// ---- 进程采集 ----
struct ProcCpu { cpu_time: u64, at: Instant }

static PROC_CPU: Mutex<Option<HashMap<u32, ProcCpu>>> = Mutex::new(None);

fn ft_to_u64(ft: FILETIME) -> u64 {
    ((ft.dwHighDateTime as u64) << 32) | (ft.dwLowDateTime as u64)
}

/// 进程 top N（按 CPU 占用），对齐 Python 的 procs 字段。
pub fn procs_json(n: usize) -> String {
    let snapshot = unsafe { CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0) };
    if snapshot == INVALID_HANDLE_VALUE {
        return "[]".into();
    }
    let mut entry: PROCESSENTRY32W = unsafe { std::mem::zeroed() };
    entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
    let mut rows: Vec<(String, f64, f64)> = Vec::new(); // (name, cpu%, memMB)
    let now = Instant::now();
    let logical = core_counts().0.max(1) as f64;

    let mut guard = PROC_CPU.lock().unwrap();
    if guard.is_none() {
        *guard = Some(HashMap::new());
    }
    let cache = guard.as_mut().unwrap();

    unsafe {
        if Process32FirstW(snapshot, &mut entry) != 0 {
            loop {
                let pid = entry.th32ProcessID;
                let name_wide: Vec<u16> = entry.szExeFile.iter().take_while(|&&c| c != 0).copied().collect();
                let mut name = OsString::from_wide(&name_wide).to_string_lossy().to_string();
                if !pid_is_valid(pid) {
                    if Process32NextW(snapshot, &mut entry) == 0 { break; }
                    continue;
                }
                let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
                let mut cpu = 0.0f64;
                let mut mem_mb = 0.0f64;
                if handle != 0 && handle != INVALID_HANDLE_VALUE {
                    let mut kt = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    let mut ut = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    let mut st = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    let mut et = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
                    if GetProcessTimes(handle, &mut kt, &mut et, &mut ut, &mut st) != 0 {
                        let cur = ft_to_u64(ut) + ft_to_u64(st);
                        if let Some(prev) = cache.get(&pid) {
                            let dt = now.duration_since(prev.at).as_secs_f64();
                            if dt > 0.0 {
                                cpu = (cur.saturating_sub(prev.cpu_time) as f64 / 10_000_000.0)
                                    / dt * 100.0 / logical;
                            }
                        }
                        cache.insert(pid, ProcCpu { cpu_time: cur, at: now });
                    }
                    // 内存 RSS：GetProcessMemoryInfo 的 WorkingSetSize（对齐 psutil rss）
                    let mut pmc: PROCESS_MEMORY_COUNTERS = unsafe { std::mem::zeroed() };
                    pmc.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
                    if GetProcessMemoryInfo(handle, &mut pmc, pmc.cb) != 0 {
                        mem_mb = pmc.WorkingSetSize as f64 / 1_048_576.0;
                    }
                    CloseHandle(handle);
                }
                if name.to_ascii_lowercase().ends_with(".exe") {
                    name.truncate(name.len() - 4);
                }
                rows.push((name, cpu, mem_mb));
                if Process32NextW(snapshot, &mut entry) == 0 { break; }
            }
        }
    }
    unsafe { CloseHandle(snapshot) };

    rows.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
    let esc = super::json::escape;
    let items: Vec<String> = rows.into_iter().take(n).map(|(name, cpu, mem)| {
        format!("{{\"name\":{},\"cpu\":{},\"mem\":{},\"disk_r\":0,\"disk_w\":0}}",
                esc(&name), (cpu * 10.0).round() / 10.0, (mem * 10.0).round() / 10.0)
    }).collect();
    format!("[{}]", items.join(","))
}

fn pid_is_valid(pid: u32) -> bool {
    pid > 4 && pid != u32::MAX
}

#[cfg(test)]
mod capture_test {
    use super::*;
    #[test]
    fn print_sysinfo_and_procs() {
        println!("SYSINFO = {}", sysinfo_json());
        println!("PROCS = {}", procs_json(3));
    }
}
