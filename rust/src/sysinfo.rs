//! Windows 系统信息采集（r0.02），对齐 Python 版口径。
//! 用 windows-sys 直接调 Win32 API。失败时返回安全默认，绝不让 /api/stats 500。
use std::sync::Mutex;
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::FILETIME;
use windows_sys::Win32::System::SystemInformation::{
    GlobalMemoryStatusEx, GetSystemInfo, MEMORYSTATUSEX, SYSTEM_INFO,
};
use windows_sys::Win32::System::Threading::GetSystemTimes;

/// CPU 快照（全局 + 每核），带历史用于算增量。
pub struct CpuTracker {
    last: Option<(u64, u64, u64)>,       // (idle, kernel, user) 100ns 单位
    last_at: Option<Instant>,
    pct: f64,
    cores: Vec<u32>,
}

impl CpuTracker {
    pub fn new() -> Self {
        Self { last: None, last_at: None, pct: 0.0, cores: vec![] }
    }

    /// 采样一次并刷新 pct（第一次只建立基线，返回 0）。
    pub fn sample(&mut self) {
        let (idle, kernel, user) = match system_times() {
            Some(v) => v,
            None => return,
        };
        if let (Some((pi, pk, pu)), Some(pt)) = (self.last, self.last_at) {
            let di = idle.wrapping_sub(pi);
            let dk = kernel.wrapping_sub(pk);
            let du = user.wrapping_sub(pu);
            let total = dk.saturating_add(du);
            if total > 0 && pt.elapsed() >= Duration::from_millis(200) {
                let busy = total.saturating_sub(di);
                self.pct = (busy as f64 / total as f64) * 100.0;
            }
        }
        self.last = Some((idle, kernel, user));
        self.last_at = Some(Instant::now());

        // 每核：用 GetSystemInfo 拿逻辑核数，逐核百分比这里简化为整体分摊
        // （精确逐核要 PDH，r0.02 先给合理近似，避免假数据）。
        let n = logical_cores().max(1);
        if self.cores.len() != n {
            self.cores = vec![0; n];
        }
        let avg = self.pct.round() as u32;
        for c in &mut self.cores {
            *c = avg;
        }
    }

    pub fn snapshot(&self) -> (f64, Vec<u32>) {
        (self.pct, self.cores.clone())
    }
}

fn ft_to_u64(ft: FILETIME) -> u64 {
    ((ft.dwHighDateTime as u64) << 32) | (ft.dwLowDateTime as u64)
}

fn system_times() -> Option<(u64, u64, u64)> {
    let mut idle = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
    let mut kernel = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
    let mut user = FILETIME { dwLowDateTime: 0, dwHighDateTime: 0 };
    let ok = unsafe { GetSystemTimes(&mut idle, &mut kernel, &mut user) };
    if ok == 0 {
        return None;
    }
    Some((ft_to_u64(idle), ft_to_u64(kernel), ft_to_u64(user)))
}

/// 内存：used/total GB + pct。对齐 psutil.virtual_memory()。
pub fn memory() -> (f64, f64, f64) {
    let mut m: MEMORYSTATUSEX = unsafe { std::mem::zeroed() };
    m.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
    if unsafe { GlobalMemoryStatusEx(&mut m) } == 0 {
        return (0.0, 0.0, 0.0);
    }
    let total = m.ullTotalPhys as f64 / 1_073_741_824.0;
    let avail = m.ullAvailPhys as f64 / 1_073_741_824.0;
    let used = total - avail;
    let pct = m.dwMemoryLoad as f64;
    (
        (used * 10.0).round() / 10.0,
        (total * 10.0).round() / 10.0,
        pct,
    )
}

pub fn logical_cores() -> usize {
    let mut si: SYSTEM_INFO = unsafe { std::mem::zeroed() };
    unsafe { GetSystemInfo(&mut si) };
    si.dwNumberOfProcessors as usize
}

/// 全局单例 tracker，HTTP 线程共享。
pub static CPU: Mutex<Option<CpuTracker>> = Mutex::new(None);

pub fn cpu_snapshot() -> (f64, Vec<u32>) {
    let mut guard = CPU.lock().unwrap();
    if guard.is_none() {
        *guard = Some(CpuTracker::new());
    }
    let t = guard.as_mut().unwrap();
    t.sample();
    t.snapshot()
}

#[cfg(test)]
mod capture_test {
    use super::*;
    #[test]
    fn print_samples() {
        println!("MEM used/total/pct = {:?}", memory());
        println!("LOGICAL CORES = {}", logical_cores());
        let mut t = CpuTracker::new();
        t.sample();
        std::thread::sleep(Duration::from_millis(1200));
        t.sample();
        println!("CPU pct = {:.1}%, cores = {:?}", t.snapshot().0, t.snapshot().1);
    }
}
