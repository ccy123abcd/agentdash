//! /api/stats 动态采集（r0.17，对齐 Python server.py 的 collect_gpu / collect_net /
//! collect_phone / fmt_uptime）。
//! 读不到就返回安全默认 / null，绝不编造数字，绝不让 /api/stats 500。
use std::collections::HashMap;
use std::path::Path;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use windows_sys::Win32::NetworkManagement::IpHelper::{FreeMibTable, GetIfTable2, MIB_IF_ROW2, MIB_IF_TABLE2};
use windows_sys::Win32::System::SystemInformation::GetTickCount64;

use crate::json::escape;

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

fn round2(v: f64) -> f64 {
    (v * 100.0).round() / 100.0
}

fn parse_f64(s: &str) -> Option<f64> {
    s.trim().parse::<f64>().ok().filter(|v| v.is_finite())
}

// ---------------------------------------------------------------- GPU（nvidia-smi）

static GPU_CACHE: Mutex<Option<(Instant, String)>> = Mutex::new(None);

/// GPU 实时状态：temp/util/mem_used/mem_total/power；无 N 卡或命令失败 → "null"。
pub fn gpu_json() -> String {
    if let Ok(g) = GPU_CACHE.lock() {
        if let Some((at, v)) = g.as_ref() {
            if at.elapsed() < Duration::from_millis(1500) {
                return v.clone();
            }
        }
    }
    let mut out = "null".to_string();
    if let Some(r) = crate::tether::run_program(
        Path::new("nvidia-smi"),
        &[
            "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
            "--format=csv,noheader,nounits",
        ],
        6,
    ) {
        if r.ok && !r.text.trim().is_empty() {
            if let Some(line) = r.text.lines().next() {
                let p: Vec<&str> = line.split(',').map(|s| s.trim()).collect();
                let num = |i: usize| -> String {
                    match p.get(i).and_then(|s| parse_f64(s)) {
                        Some(v) => format!("{}", round1(v)),
                        None => "null".into(),
                    }
                };
                out = format!(
                    "{{\"temp\":{},\"util\":{},\"mem_used\":{},\"mem_total\":{},\"power\":{}}}",
                    num(0), num(1), num(2), num(3), num(4)
                );
            }
        }
    }
    if let Ok(mut g) = GPU_CACHE.lock() {
        *g = Some((Instant::now(), out.clone()));
    }
    out
}

// ---------------------------------------------------------------- 网卡吞吐

struct NetState {
    prev: HashMap<String, (u64, u64)>, // name -> (out_bytes, in_bytes)
    last_at: Option<Instant>,
    next_at: Option<Instant>,
    cache: String,
}

static NET: Mutex<Option<NetState>> = Mutex::new(None);

const NET_TTL: Duration = Duration::from_secs(6);

/// 每网卡速率（MB/s），6 秒缓存，取流量最大的 3 个，对齐 Python collect_net。
pub fn net_json() -> String {
    let mut guard = match NET.lock() {
        Ok(g) => g,
        Err(_) => return "[]".into(),
    };
    if guard.is_none() {
        *guard = Some(NetState {
            prev: HashMap::new(),
            last_at: None,
            next_at: None,
            cache: "[]".into(),
        });
    }
    let st = guard.as_mut().unwrap();
    let now = Instant::now();
    if let Some(next) = st.next_at {
        if now < next {
            return st.cache.clone();
        }
    }

    let mut rows: Vec<(String, u64, u64)> = Vec::new();
    unsafe {
        let mut table: *mut MIB_IF_TABLE2 = std::ptr::null_mut();
        let rc = GetIfTable2(&mut table);
        if rc == 0 && !table.is_null() {
            let n = (*table).NumEntries as usize;
            let first = &(*table).Table[0] as *const MIB_IF_ROW2;
            let list = std::slice::from_raw_parts(first, n);
            for row in list {
                // 24 = IF_TYPE_SOFTWARE_LOOPBACK；FilterInterface（WFP 过滤驱动）不是真实网卡，
                // 对齐 psutil.net_io_counters(pernic=True) 的口径（别名如 WLAN / 以太网 3）
                if row.Type == 24 || (row.InterfaceAndOperStatusFlags._bitfield & 0x02) != 0 {
                    continue;
                }
                let alias_units: Vec<u16> = row.Alias.iter().take_while(|&&c| c != 0).copied().collect();
                let name = String::from_utf16_lossy(&alias_units);
                if name.is_empty() {
                    continue;
                }
                rows.push((name, row.OutOctets, row.InOctets));
            }
            FreeMibTable(table as *const std::ffi::c_void);
        }
    }

    let had_prev = st.last_at.is_some();
    let dt = st
        .last_at
        .map(|t| now.duration_since(t).as_secs_f64().max(0.1))
        .unwrap_or(0.0);
    let mut ifaces: Vec<(String, f64, f64)> = Vec::new();
    for (name, out, inb) in rows {
        if out.saturating_add(inb) < 1_048_576 {
            continue;
        }
        let prev = st.prev.get(&name).copied();
        st.prev.insert(name.clone(), (out, inb));
        let Some((pout, pin)) = prev else { continue };
        if dt <= 0.0 {
            continue;
        }
        let up = (out.saturating_sub(pout) as f64 / dt / 1_048_576.0).max(0.0);
        let down = (inb.saturating_sub(pin) as f64 / dt / 1_048_576.0).max(0.0);
        ifaces.push((name, round2(up), round2(down)));
    }
    ifaces.sort_by(|a, b| {
        (b.1 + b.2).partial_cmp(&(a.1 + a.2)).unwrap_or(std::cmp::Ordering::Equal)
    });
    ifaces.truncate(3);
    let items: Vec<String> = ifaces.into_iter().map(|(name, up, down)| {
        format!("{{\"name\":{},\"up\":{},\"down\":{}}}", escape(&name), up, down)
    }).collect();
    st.cache = format!("[{}]", items.join(","));
    st.last_at = Some(now);
    // 第一次采样只建立基线（无速率），不缓存空结果，下一轮立刻能算出速率
    st.next_at = if had_prev { Some(now + NET_TTL) } else { None };
    st.cache.clone()
}

// ---------------------------------------------------------------- 手机电量（adb dumpsys battery）

static PHONE_CACHE: Mutex<Option<String>> = Mutex::new(None);

fn collect_phone() -> String {
    let adb = match crate::tether::adb_path() {
        Some(p) => p,
        None => return "{\"online\":false}".into(),
    };
    let out = match crate::tether::run_program(&adb, &["shell", "dumpsys battery"], 12) {
        Some(r) => r.text,
        None => return "{\"online\":false}".into(),
    };
    if !out.contains("level") {
        return "{\"online\":false}".into();
    }
    let mut d: HashMap<String, String> = HashMap::new();
    for line in out.lines() {
        if let Some((k, v)) = line.split_once(':') {
            d.insert(k.trim().to_ascii_lowercase(), v.trim().to_string());
        }
    }
    let en = crate::config::locale().starts_with("en");
    let status_raw = d.get("status").map(|s| s.as_str()).unwrap_or("");
    let status = match status_raw {
        "1" => if en { "Unknown" } else { "未知" },
        "2" => if en { "Charging" } else { "充电中" },
        "3" => if en { "Discharging" } else { "放电中" },
        "4" => if en { "Not charging" } else { "未充电" },
        "5" => if en { "Full" } else { "已充满" },
        _ => if en { "Unknown" } else { "未知" },
    };
    let level: i64 = d.get("level").and_then(|s| s.trim().parse::<i64>().ok()).unwrap_or(0);
    let temp = d
        .get("temperature")
        .and_then(|s| s.trim().parse::<i64>().ok())
        .map(|t| round1(t as f64 / 10.0));
    let temp_json = match temp {
        Some(v) => format!("{}", v),
        None => "null".into(),
    };
    format!(
        "{{\"online\":true,\"level\":{},\"status\":{},\"temp\":{}}}",
        level, escape(status), temp_json
    )
}

/// 当前手机电量快照（后台 phone_loop 每 5 秒刷新）。
pub fn phone_json() -> String {
    if let Ok(g) = PHONE_CACHE.lock() {
        if let Some(s) = g.as_ref() {
            return s.clone();
        }
    }
    "{\"online\":false}".into()
}

fn phone_loop() {
    loop {
        let fresh = collect_phone();
        if let Ok(mut g) = PHONE_CACHE.lock() {
            *g = Some(fresh);
        }
        std::thread::sleep(Duration::from_secs(5));
    }
}

/// 启动后台采集线程（手机电量）。由 main 在起 HTTP 前调用。
pub fn start_watchers() {
    // 预热一次进程采样，避免首屏 proc_top5 CPU 全是 0（CPU 占用需要跨周期 delta）
    let _ = crate::hardware::snapshot_procs();
    let _ = std::thread::Builder::new().name("phone".into()).spawn(phone_loop);
}

// ---------------------------------------------------------------- 运行时长

/// 系统运行时长，文案口径对齐 Python fmt_uptime（中英随 locale）。
pub fn uptime_string() -> String {
    let secs = unsafe { GetTickCount64() } / 1000;
    let mut s = secs;
    let d = s / 86400;
    s %= 86400;
    let h = s / 3600;
    s %= 3600;
    let m = s / 60;
    let en = crate::config::locale().starts_with("en");
    if en {
        if d > 0 {
            format!("{}d {}h", d, h)
        } else if h > 0 {
            format!("{}h {}m", h, m)
        } else {
            format!("{}m", m)
        }
    } else if d > 0 {
        format!("{}天{}小时", d, h)
    } else if h > 0 {
        format!("{}小时{}分", h, m)
    } else {
        format!("{}分", m)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uptime_is_non_empty() {
        assert!(!uptime_string().is_empty());
    }

    #[test]
    fn net_and_gpu_shapes() {
        let _ = net_json();
        let g = gpu_json();
        assert!(g == "null" || g.starts_with("{\"temp\":"));
    }
}
