//! 更多硬件数据（r0.17，对齐 Python dashboard/hwdata.py）：
//! 温度 / 风扇 / 刷新率 / 链路 ping / CPU 频率 / 电池。
//! 原则：只返回真实读到的数值；读不到给 null + notes 里写明原因，绝不编造。
//! 后台 watcher 每 5 秒刷一次，collect() 只读缓存快照，不拖慢 /api/stats。
use std::path::Path;
use std::sync::Mutex;
use std::time::Duration;

use windows_sys::Win32::Graphics::Gdi::{EnumDisplaySettingsW, DEVMODEW};
use windows_sys::Win32::System::Power::{GetSystemPowerStatus, SYSTEM_POWER_STATUS};

use crate::json::escape;

const REFRESH_SEC: u64 = 5;

#[derive(Clone)]
struct HwSnap {
    ts: u64,
    gpu_temp: Option<f64>,
    cpu_temp: Option<f64>,
    fan_rpm: Option<f64>,
    cpu_freq_mhz: Option<f64>,
    battery_pct: Option<f64>,
    battery_plugged: Option<bool>,
    refresh_hz: Option<f64>,
    screen: String,
    ping_ms: Option<f64>,
    ping_host: String,
    notes: Vec<(String, String)>,
}

impl Default for HwSnap {
    fn default() -> Self {
        Self {
            ts: 0,
            gpu_temp: None,
            cpu_temp: None,
            fan_rpm: None,
            cpu_freq_mhz: None,
            battery_pct: None,
            battery_plugged: None,
            refresh_hz: None,
            screen: String::new(),
            ping_ms: None,
            ping_host: String::new(),
            notes: Vec::new(),
        }
    }
}

static CACHE: Mutex<Option<HwSnap>> = Mutex::new(None);

fn num_opt(v: Option<f64>) -> String {
    match v {
        Some(x) => format!("{}", x),
        None => "null".into(),
    }
}

fn bool_opt(v: Option<bool>) -> String {
    match v {
        Some(true) => "true".into(),
        Some(false) => "false".into(),
        None => "null".into(),
    }
}

fn round1(v: f64) -> f64 {
    (v * 10.0).round() / 10.0
}

fn parse_f64(s: &str) -> Option<f64> {
    s.trim().parse::<f64>().ok().filter(|v| v.is_finite()).map(round1)
}

/// GPU 温度：nvidia-smi；无 N 卡 / 失败 → (None, Some(原因))。
fn gpu_temp() -> (Option<f64>, Option<String>) {
    let r = crate::tether::run_program(
        Path::new("nvidia-smi"),
        &["--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
        6,
    );
    let text = r.map(|x| x.text).unwrap_or_default();
    let line = text.lines().next().unwrap_or("").trim();
    if line.is_empty() {
        return (None, Some("nvidia-smi 不可用或无 NVIDIA 显卡".into()));
    }
    match parse_f64(line) {
        Some(v) => (Some(v), None),
        None => (None, Some("nvidia-smi 返回非数值".into())),
    }
}

/// CPU 温度 / 风扇转速：WMI（消费级机器普遍读不到，如实返回原因）。
fn cpu_temp_fan() -> (Option<f64>, Option<f64>, Vec<(String, String)>) {
    let mut notes = Vec::new();
    let mut temp = None;
    let mut fan = None;
    let windir = std::env::var("WINDIR").unwrap_or_else(|_| r"C:\Windows".into());
    let ps = format!(r"{}\System32\WindowsPowerShell\v1.0\powershell.exe", windir);
    let script = "$t=Get-CimInstance Win32_TemperatureProbe -EA SilentlyContinue;\
foreach($x in $t){if($x.CurrentReading -is [int]){Write-Output $x.CurrentReading}};\
$f=Get-CimInstance Win32_Fan -EA SilentlyContinue;\
foreach($y in $f){if($y.DesiredSpeed -is [int] -and $y.DesiredSpeed -gt 0){\
Write-Output ('FAN:'+$y.DesiredSpeed)}}";
    if let Some(r) = crate::tether::run_program(
        Path::new(&ps),
        &["-NoProfile", "-NonInteractive", "-Command", script],
        8,
    ) {
        if r.ok {
            for raw in r.text.lines() {
                let line = raw.trim();
                if let Some(rest) = line.strip_prefix("FAN:") {
                    if fan.is_none() {
                        fan = parse_f64(rest);
                    }
                } else if temp.is_none() && !line.is_empty() {
                    temp = parse_f64(line);
                }
            }
        }
    }
    if temp.is_none() {
        notes.push((
            "cpu_temp".into(),
            "WMI Win32_TemperatureProbe 无有效读数（本机返回占位符）".into(),
        ));
    }
    if fan.is_none() {
        notes.push(("fan_rpm".into(), "WMI Win32_Fan 无有效读数（本机不支持）".into()));
    }
    (temp, fan, notes)
}

/// 主屏刷新率 + 分辨率：EnumDisplaySettingsW。
fn display_info() -> (Option<f64>, String, Option<String>) {
    let mut dm: DEVMODEW = unsafe { std::mem::zeroed() };
    dm.dmSize = std::mem::size_of::<DEVMODEW>() as u16;
    let ok = unsafe { EnumDisplaySettingsW(std::ptr::null(), (-1i32) as _, &mut dm) };
    if ok == 0 {
        return (None, String::new(), Some("EnumDisplaySettingsW 失败".into()));
    }
    let hz = Some(round1(dm.dmDisplayFrequency as f64));
    let screen = format!("{}x{}", dm.dmPelsWidth, dm.dmPelsHeight);
    (hz, screen, None)
}

/// 电池：无电池设备（台式机）返回 (None, None)。
fn battery() -> (Option<f64>, Option<bool>) {
    let mut st: SYSTEM_POWER_STATUS = unsafe { std::mem::zeroed() };
    let ok = unsafe { GetSystemPowerStatus(&mut st) };
    if ok == 0 || st.BatteryFlag == 128 || st.BatteryLifePercent == 255 {
        return (None, None);
    }
    (Some(round1(st.BatteryLifePercent as f64)), Some(st.ACLineStatus != 0))
}

fn is_ipv4(s: &str) -> bool {
    let parts: Vec<&str> = s.split('.').collect();
    parts.len() == 4 && parts.iter().all(|p| !p.is_empty() && p.len() <= 3 && p.parse::<u8>().is_ok())
}

/// 手机 IP：优先正在推流的 mic 客户端，再退到 logs/device_intent.json。
fn phone_host() -> String {
    let client = crate::bridge_service::mic_state().client_ip();
    if is_ipv4(&client) {
        return client;
    }
    let path = crate::config::logs_dir().join("device_intent.json");
    if let Ok(raw) = std::fs::read_to_string(path) {
        if let Some(v) = crate::json::parse(&raw) {
            for key in ["host", "client"] {
                if let Some(ip) = v.get(key).and_then(|x| x.as_str()) {
                    if is_ipv4(ip) {
                        return ip.to_string();
                    }
                }
            }
        }
    }
    String::new()
}

/// 从 ping 输出解析毫秒数（兼容中英文 Windows：`time=12ms` / `time<1ms` / `时间=12ms`）。
pub fn parse_ping_ms(text: &str) -> Option<f64> {
    for line in text.lines() {
        let lower = line.to_ascii_lowercase();
        let Some(pos) = lower.find("ms") else { continue };
        let bytes = lower.as_bytes();
        let mut i = pos;
        // 跳过 ms 前的空格 / '=' / '<'
        while i > 0 && matches!(bytes[i - 1], b' ' | b'=' | b'<') {
            i -= 1;
        }
        let end = i;
        while i > 0 && bytes[i - 1].is_ascii_digit() {
            i -= 1;
        }
        if i < end {
            if let Ok(v) = lower[i..end].parse::<f64>() {
                return Some(round1(v));
            }
        }
    }
    None
}

fn ping_host(host: &str) -> (Option<f64>, Option<String>) {
    if host.is_empty() {
        return (None, Some("没有可 ping 的手机地址".into()));
    }
    let bin = crate::tether::ping_bin();
    let r = crate::tether::run_program(Path::new(&bin), &["-n", "1", "-w", "1000", host], 3);
    match r {
        Some(o) if o.ok => {
            let ms = parse_ping_ms(&o.text);
            if ms.is_none() {
                return (None, Some(format!("ping {} 超时", host)));
            }
            (ms, None)
        }
        _ => (None, Some(format!("ping {} 超时", host))),
    }
}

fn now_secs() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// 真正采集一次（慢），更新缓存。任何子系统失败都不抛、只记原因。
fn refresh() {
    let mut notes: Vec<(String, String)> = Vec::new();
    let (gpu, why) = gpu_temp();
    if let Some(w) = why {
        notes.push(("gpu_temp".into(), w));
    }
    let (cpu_t, fan, wn) = cpu_temp_fan();
    notes.extend(wn);
    let (hz, screen, why) = display_info();
    if let Some(w) = why {
        notes.push(("refresh_hz".into(), w));
    }
    let (_max, cur) = crate::hardware::cpu_freq_mhz();
    let cpu_freq = if cur > 0 { Some(cur as f64) } else { None };
    let (bpct, bplug) = battery();
    let host = phone_host();
    let (ping, why) = ping_host(&host);
    if let Some(w) = why {
        notes.push(("ping_ms".into(), w));
    }
    let snap = HwSnap {
        ts: now_secs(),
        gpu_temp: gpu,
        cpu_temp: cpu_t,
        fan_rpm: fan,
        cpu_freq_mhz: cpu_freq,
        battery_pct: bpct,
        battery_plugged: bplug,
        refresh_hz: hz,
        screen,
        ping_ms: ping,
        ping_host: host,
        notes,
    };
    if let Ok(mut g) = CACHE.lock() {
        *g = Some(snap);
    }
}

fn watcher_loop() {
    loop {
        refresh();
        std::thread::sleep(Duration::from_secs(REFRESH_SEC));
    }
}

/// 启动后台 watcher（由 main 在起 HTTP 前调用）。
pub fn start_watcher() {
    let _ = std::thread::Builder::new().name("hwdata".into()).spawn(watcher_loop);
}

/// 给 /api/stats 用的只读快照（不触发采集）。
pub fn collect_json() -> String {
    let snap = CACHE.lock().ok().and_then(|g| g.clone()).unwrap_or_default();
    let notes: Vec<String> = snap.notes.iter().map(|(k, v)| {
        format!("{}:{}", escape(k), escape(v))
    }).collect();
    format!(
        concat!(
            "{{\"ts\":{},\"gpu_temp\":{},\"cpu_temp\":{},\"fan_rpm\":{},",
            "\"cpu_freq_mhz\":{},\"battery_pct\":{},\"battery_plugged\":{},",
            "\"refresh_hz\":{},\"screen\":{},\"ping_ms\":{},\"ping_host\":{},\"notes\":{{{}}}}}"
        ),
        snap.ts,
        num_opt(snap.gpu_temp), num_opt(snap.cpu_temp), num_opt(snap.fan_rpm),
        num_opt(snap.cpu_freq_mhz), num_opt(snap.battery_pct), bool_opt(snap.battery_plugged),
        num_opt(snap.refresh_hz), escape(&snap.screen), num_opt(snap.ping_ms),
        escape(&snap.ping_host), notes.join(",")
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ping_parse_variants() {
        assert_eq!(parse_ping_ms("Reply from 192.168.1.1: bytes=32 time=12ms TTL=64"), Some(12.0));
        assert_eq!(parse_ping_ms("Reply from 192.168.1.1: bytes=32 time<1ms TTL=128"), Some(1.0));
        assert_eq!(parse_ping_ms("来自 192.168.1.1 的回复: 字节=32 时间=7ms TTL=64"), Some(7.0));
        assert_eq!(parse_ping_ms("Request timed out."), None);
    }

    #[test]
    fn snapshot_is_valid_json() {
        let s = collect_json();
        assert!(s.starts_with("{\"ts\":") && s.contains("\"notes\":{"));
    }
}
