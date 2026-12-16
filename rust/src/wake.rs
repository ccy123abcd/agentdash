//! r0.22：对齐 Python dashboard/wake.py —— 意图记录 + 开机按意图 adb 唤醒手机服务。
//!
//! 背景：手机 App 先开着、电脑后启动时，MicService 停在待机（3 分钟才兜底自检一次）。
//! Python 版每 5 秒把「此刻 cam/mic 是否真在推流」写进 logs/device_intent.json，
//! 服务启动时再按这份意图用 adb 带 host 拉起手机服务，秒级退待机。
//! Rust 版 r0.01~r0.21 漏了这一环，表现就是：页面显示已连接、左下角麦克风却是灰的，
//! 必须手动关开一次。此模块补齐该链路。
//!
//! 隐私红线（沿用 wake.py，r0.23 微调 mic 条件）：
//!   · 摄像头默认关：意图缺失 / cam=false / 读不出来 → 一律不唤起。
//!   · 麦克风由用户设置页的 mic_auto 开关驱动（r0.23）：用户明确要求
//!     「打开 AgentDash 就默认连上」，不能因为新版安装目录的意图文件是空的
//!     就不唤。关掉 mic_auto 仍然不唤，用户关麦的权利不变。
//!   · 未授权（pro=false）两边都不唤起。
//!   · host 只从本机网卡探测拿（USB 共享优先），代码里不写任何固定 IP。

use std::env;
use std::fs;
use std::path::PathBuf;
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const CAM_SVC: &str = "com.agentdash.app/.CamService";
const MIC_SVC: &str = "com.agentdash.app/.MicService";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Intent {
    pub cam: bool,
    pub mic: bool,
    pub ts: u64,
}

impl Default for Intent {
    fn default() -> Self {
        Intent { cam: false, mic: false, ts: 0 }
    }
}

fn now_ts() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

/// 闸门可用 AGENTDASH_RUST_INTENT 指到临时文件，绝不污染生产 logs。
fn intent_path() -> PathBuf {
    if let Ok(p) = env::var("AGENTDASH_RUST_INTENT") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    crate::config::logs_dir().join("device_intent.json")
}

pub fn intent_json(cam: bool, mic: bool, ts: u64) -> String {
    format!("{{\"cam\":{},\"mic\":{},\"ts\":{}}}", cam, mic, ts)
}

pub fn parse_intent(text: &str) -> Intent {
    let cfg = match crate::json::parse(text) {
        Some(v) => v,
        None => return Intent::default(),
    };
    let b = |k: &str| cfg.get(k).and_then(|v| v.as_bool()).unwrap_or(false);
    let ts = cfg.get("ts").and_then(|v| v.as_f64()).unwrap_or(0.0) as u64;
    Intent { cam: b("cam"), mic: b("mic"), ts }
}

pub fn load() -> Intent {
    let path = intent_path();
    match fs::read_to_string(path) {
        Ok(txt) => parse_intent(&txt),
        Err(_) => Intent::default(),
    }
}

pub fn record(cam_on: bool, mic_on: bool) -> Intent {
    let data = Intent { cam: cam_on, mic: mic_on, ts: now_ts() };
    let path = intent_path();
    if let Some(dir) = path.parent() {
        let _ = fs::create_dir_all(dir);
    }
    let tmp = path.with_extension("json.rust.tmp");
    if fs::write(&tmp, intent_json(cam_on, mic_on, data.ts)).is_ok() {
        if fs::rename(&tmp, &path).is_err() {
            // Windows 上目标存在时个别环境 rename 失败，退化为直接写。
            let _ = fs::remove_file(&path);
            let _ = fs::rename(&tmp, &path);
        }
    }
    data
}

fn status_on(json: &str) -> bool {
    crate::json::parse(json)
        .and_then(|v| v.get("on").and_then(|x| x.as_bool()))
        .unwrap_or(false)
}

fn pro_allowed() -> bool {
    crate::json::parse(&crate::license::status_json())
        .and_then(|v| v.get("pro").and_then(|x| x.as_bool()))
        .unwrap_or(false)
}

fn mic_auto_enabled() -> bool {
    crate::json::parse(&crate::config_store::get_config_json())
        .and_then(|v| v.get("mic_auto").and_then(|x| x.as_bool()))
        .unwrap_or(true) // 与 Python 默认开保持一致
}

fn adb() -> Option<PathBuf> {
    crate::tether::adb_path()
}

fn phone_present() -> bool {
    let adb = match adb() {
        Some(p) => p,
        None => return false,
    };
    match crate::tether::run_program(&adb, &["devices"], 8) {
        Some(out) => out.text.lines().any(|l| l.contains("\tdevice")),
        None => false,
    }
}

/// adb 带 host 拉起手机服务；手机 onStartCommand 收到后立刻退待机重连。
fn push(svc: &str, action: &str, host: &str) -> bool {
    let adb = match adb() {
        Some(p) => p,
        None => return false,
    };
    let out = crate::tether::run_program(
        &adb,
        &["shell", "am", "start-foreground-service", "-n", svc,
          "-a", action, "--es", "host", host],
        8,
    );
    match out {
        Some(o) => o.ok && !o.text.contains("Error") && !o.text.to_ascii_lowercase().contains("error"),
        None => false,
    }
}

pub fn wake_once(mic_auto: bool) -> (bool, bool) {
    let mut woke = (false, false);
    if !phone_present() {
        return woke;
    }
    let host = crate::netinfo::refresh().usb;
    if host.is_empty() {
        return woke;
    }
    let intent = load();
    let pro = pro_allowed();
    if pro && intent.cam && push(CAM_SVC, "cam.start", &host) {
        woke.0 = true;
    }
    // r0.23：mic 由 mic_auto 驱动，不再看意图文件。用户明确要求
    // 「打开 AgentDash 就默认连上」；新版安装目录的意图文件是新建空文件，
    // 若沿用 intent.mic 会永远不唤，手机只能停在待机。关 mic_auto 仍不唤。
    if pro && mic_auto && push(MIC_SVC, "mic.start", &host) {
        woke.1 = true;
    }
    woke
}

/// 由 main 在非闸门启动时调用：先按意图唤醒，再常驻记录真实推流状态。
pub fn start() {
    let _ = thread::Builder::new().name("rust-wake".into()).spawn(|| {
        // 对齐 Python wake_boot()：等网卡 / adb 就绪再唤一次。
        thread::sleep(Duration::from_secs(3));
        let _ = wake_once(mic_auto_enabled());
        loop {
            thread::sleep(Duration::from_secs(5));
            let cam_on = status_on(&crate::bridge_service::cam_status_json());
            let mic_on = status_on(&crate::bridge_service::mic_status_json());
            let _ = record(cam_on, mic_on);
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_intent_defaults_to_off() {
        assert_eq!(parse_intent(""), Intent::default());
        assert_eq!(parse_intent("{bad json"), Intent::default());
        let i = parse_intent("{\"cam\":false,\"mic\":true,\"ts\":123}");
        assert!(!i.cam);
        assert!(i.mic);
        assert_eq!(i.ts, 123);
    }

    #[test]
    fn intent_json_roundtrip() {
        let s = intent_json(true, false, 42);
        let i = parse_intent(&s);
        assert!(i.cam);
        assert!(!i.mic);
        assert_eq!(i.ts, 42);
    }

    #[test]
    fn intent_json_has_no_host_or_secret() {
        let s = intent_json(true, true, 7);
        assert_eq!(s, "{\"cam\":true,\"mic\":true,\"ts\":7}");
        assert!(!s.contains('.')); // 不含 IP / 地址
    }

    #[test]
    fn record_and_load_roundtrip_temp_file() {
        let nanos = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().subsec_nanos();
        let path = env::temp_dir().join(format!("rust-wake-gate-{}-{}.json", std::process::id(), nanos));
        env::set_var("AGENTDASH_RUST_INTENT", &path);
        let saved = record(true, false);
        let loaded = load();
        env::remove_var("AGENTDASH_RUST_INTENT");
        let _ = fs::remove_file(&path);
        assert!(saved.cam && !saved.mic);
        assert_eq!(loaded, saved);
        assert!(loaded.ts > 0);
    }
}
