//! r0.16：USB 网络共享（RNDIS）自动开启 —— 对齐 Python dashboard/watchdog.py::ensure_usb_tether，
//! 并按用户 2026-12-16 的规则补上「已 root 手机默认每次都自动开」。
//!
//! 规则（apps.json 的 usb_tether 三态，缺项/坏值回落 auto）：
//!   never  —— 什么都不做（不主动关已开的 RNDIS：麦克风走 USB_ONLY，关了会把麦断掉）
//!   always —— 手机在线且 rndis0 没有 IP，就下发 `svc usb setFunctions rndis`
//!   auto（默认）——
//!       · 手机已 root（adb shell 能找到 su / magisk）→ 等同 always：跳过 WiFi 探测直接开，
//!         这样每次手机连上电脑都走 USB 链路；
//!       · 未 root → 沿用 Python 版：手机 WiFi 能 ping 通就不开，不通才兜底开。
//!
//! 安全边界：
//!   · root 只「查存在」（which su / which magisk / [ -x ... ]），**绝不执行 su**，
//!     避免 Magisk 弹授权框；探测结果按序列号缓存 60s。
//!   · adb 端口固定 15037（对齐 dashboard/adb_port.py），每次调用都带 ANDROID_ADB_SERVER_PORT。
//!   · adb 通道不通（没授权/没开调试）时不瞎折腾：Windows 侧 RNDIS 已有 IP 就当共享已开。
//!   · 15s 冷却与 Python 一致；只在真的要下发时才记冷却。
//!   · 闸门用 AGENTDASH_RUST_ADB / AGENTDASH_RUST_PING 指向假程序；显式指定但不存在时
//!     视为「没有 adb」，绝不回落去动真机。

use std::env;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use crate::config;
use crate::json;
use crate::netinfo;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

/// 与 dashboard/adb_port.py 的 PORT 一致，绕开 Windows 保留段里的 5037。
pub const ADB_PORT: &str = "15037";
/// 与 Python `_TETHER_COOLDOWN` 一致：设备一在线就试，没生效 15s 后再来。
pub const COOLDOWN_SECS: u64 = 15;
/// root 判定缓存：手机状态很少变，避免每轮巡检都多跑一次 adb shell。
const ROOT_CACHE_SECS: u64 = 60;
/// CREATE_NO_WINDOW，和无控制台的 Python 服务口径一致，避免闪黑窗。
const NO_WINDOW: u32 = 0x0800_0000;

/// 只查 su / magisk 是否存在（不执行 su，不会弹 Magisk 授权框）。
/// `which` 覆盖 PATH；再显式看两个常见路径，防止精简 PATH 的机型漏判。
pub const ROOT_PROBE_CMD: &str = "which su 2>/dev/null; which magisk 2>/dev/null; \
[ -x /system/bin/su ] && echo /system/bin/su; [ -x /system/xbin/su ] && echo /system/xbin/su";

const CMD_RNDIS_IP: &str = "ip -4 addr show rndis0 2>/dev/null | grep inet";
const CMD_WLAN_IP: &str = "ip -4 addr show wlan0 2>/dev/null | grep inet";
const CMD_ENABLE: &str = "svc usb setFunctions rndis";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Auto,
    Always,
    Never,
}

impl Mode {
    pub fn as_str(self) -> &'static str {
        match self {
            Mode::Auto => "auto",
            Mode::Always => "always",
            Mode::Never => "never",
        }
    }
}

/// 从 apps.json 原文解析 usb_tether；缺项/坏值一律回落 auto（保持升级前的原行为）。
pub fn parse_mode(raw: &str) -> Mode {
    let v = json::parse(raw)
        .and_then(|cfg| cfg.get("usb_tether").and_then(|x| x.as_str()).map(|s| s.to_string()));
    match v.as_deref() {
        Some("always") => Mode::Always,
        Some("never") => Mode::Never,
        _ => Mode::Auto,
    }
}

pub fn mode() -> Mode {
    parse_mode(&fs::read_to_string(config::apps_path()).unwrap_or_default())
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Decision {
    SkipNever,
    SkipNoAdb,
    SkipCooldown,
    SkipAdbOfflineRndisUp,
    SkipAdbOfflineNoRndis,
    SkipNoDevice,
    SkipAlreadyOn,
    SkipWifiOk,
    EnableAlways,
    EnableRooted,
    EnableWifiDown,
    EnableFailed,
}

impl Decision {
    pub fn reason(&self) -> &'static str {
        match self {
            Decision::SkipNever => "never",
            Decision::SkipNoAdb => "no_adb",
            Decision::SkipCooldown => "cooldown",
            Decision::SkipAdbOfflineRndisUp => "adb_offline_rndis_up",
            Decision::SkipAdbOfflineNoRndis => "adb_offline_no_rndis",
            Decision::SkipNoDevice => "no_device",
            Decision::SkipAlreadyOn => "already_on",
            Decision::SkipWifiOk => "wifi_ok",
            Decision::EnableAlways => "always",
            Decision::EnableRooted => "rooted",
            Decision::EnableWifiDown => "wifi_down",
            Decision::EnableFailed => "enable_failed",
        }
    }

    pub fn is_enable(&self) -> bool {
        matches!(self, Decision::EnableAlways | Decision::EnableRooted | Decision::EnableWifiDown)
    }
}

/// 一次巡检的结果（含可读摘要，闸门/日志用）。
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Outcome {
    pub decision: Decision,
    pub mode: Mode,
    pub rooted: Option<bool>,
    pub serial: Option<String>,
}

impl Outcome {
    pub fn summary(&self) -> String {
        let verb = if self.decision.is_enable() {
            "enable"
        } else if self.decision == Decision::EnableFailed {
            "error"
        } else {
            "skip"
        };
        format!(
            "decision={} reason={} mode={} rooted={} serial={}",
            verb,
            self.decision.reason(),
            self.mode.as_str(),
            match self.rooted {
                Some(true) => "true",
                Some(false) => "false",
                None => "-",
            },
            self.serial.as_deref().unwrap_or("-")
        )
    }
}

/// 外部依赖抽出来，单测用假实现，闸门用假 adb 跑真实现。
pub trait Env {
    fn adb_ready(&self) -> bool;
    fn adb_devices(&self) -> Option<String>;
    fn adb_shell(&self, serial: &str, cmd: &str, timeout_secs: u64) -> Option<String>;
    fn ping(&self, ip: &str) -> bool;
    fn windows_usb_ip(&self) -> String;
}

pub(crate) struct RunOut {
    pub ok: bool,
    pub text: String,
}

/// 跑一个短命令：带超时、无窗口、stdout 单独线程读（避免管道满死锁）。
pub(crate) fn run_program(program: &Path, args: &[&str], timeout_secs: u64) -> Option<RunOut> {
    let ext = program
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    let mut cmd = if ext == "cmd" || ext == "bat" {
        // 闸门的假 adb / 假 ping 是 .cmd，需要经 cmd.exe 执行。
        let mut c = Command::new("cmd");
        c.arg("/c").arg(program);
        c
    } else {
        Command::new(program)
    };
    for a in args {
        cmd.arg(a);
    }
    cmd.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    cmd.env("ANDROID_ADB_SERVER_PORT", ADB_PORT);
    #[cfg(windows)]
    cmd.creation_flags(NO_WINDOW);
    let mut child = cmd.spawn().ok()?;
    let mut stdout = child.stdout.take()?;
    let reader = std::thread::spawn(move || {
        let mut buf = Vec::new();
        let _ = stdout.read_to_end(&mut buf);
        buf
    });
    let deadline = Instant::now() + Duration::from_secs(timeout_secs);
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break Some(st),
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    break None;
                }
                std::thread::sleep(Duration::from_millis(20));
            }
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
                break None;
            }
        }
    };
    let buf = reader.join().unwrap_or_default();
    status.map(|st| RunOut {
        ok: st.success(),
        text: String::from_utf8_lossy(&buf).to_string(),
    })
}

/// adb.exe 位置：优先 AGENTDASH_RUST_ADB（显式指定但不存在 → 当没有，绝不回落真机）；
/// 否则仓库/独立包根下的 platform-tools/adb.exe。
pub fn adb_path() -> Option<PathBuf> {
    if let Ok(p) = env::var("AGENTDASH_RUST_ADB") {
        let pb = PathBuf::from(&p);
        return if pb.is_file() { Some(pb) } else { None };
    }
    let mut cands: Vec<PathBuf> = Vec::new();
    cands.push(config::repo_root().join("platform-tools").join("adb.exe"));
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            cands.push(dir.join("platform-tools").join("adb.exe"));
            cands.push(dir.join("..").join("platform-tools").join("adb.exe"));
        }
    }
    cands.into_iter().find(|p| p.is_file())
}

pub(crate) fn ping_bin() -> String {
    env::var("AGENTDASH_RUST_PING").ok().filter(|s| !s.trim().is_empty()).unwrap_or_else(|| "ping".into())
}

/// 解析 `adb devices` 输出：[(serial, state)]。
pub fn parse_devices(text: &str) -> Vec<(String, String)> {
    let mut out = Vec::new();
    for line in text.lines() {
        let t = line.trim();
        if t.is_empty() || t.starts_with("List of devices") || t.starts_with('*') {
            continue;
        }
        let parts: Vec<&str> = t.split_whitespace().collect();
        if parts.len() >= 2 {
            out.push((parts[0].to_string(), parts[1].to_string()));
        }
    }
    out
}

pub fn has_device(devs: &[(String, String)]) -> bool {
    devs.iter().any(|(_, st)| st == "device")
}

/// 对齐 adb_port._detect_serial：优先唯一的物理机（排除 emulator-*）；
/// 多台物理机时不敢猜，返回 None（跳过，不瞎下发）。
pub fn select_serial(devs: &[(String, String)]) -> Option<String> {
    let physical: Vec<&String> = devs
        .iter()
        .filter(|(s, st)| st == "device" && !s.starts_with("emulator-"))
        .map(|(s, _)| s)
        .collect();
    if physical.len() == 1 {
        return Some(physical[0].clone());
    }
    if physical.is_empty() {
        let all: Vec<&String> = devs.iter().filter(|(_, st)| st == "device").map(|(s, _)| s).collect();
        if all.len() == 1 {
            return Some(all[0].clone());
        }
    }
    None
}

/// root 判定只看「输出里有没有一行以 / 开头的路径」（which su → /system/bin/su）。
pub fn detect_root_output(text: &str) -> bool {
    text.lines().any(|l| {
        let t = l.trim();
        t.starts_with('/') && t.len() > 1
    })
}

/// 从 `ip -4 addr show ... | grep inet` 输出里取 IPv4（对齐 Python 的 re.search）。
pub fn parse_inet_ip(text: &str) -> Option<String> {
    let idx = text.find("inet ")?;
    let rest = &text[idx + 5..];
    let tok = rest.split_whitespace().next()?;
    let ip = tok.split('/').next()?;
    let parts: Vec<&str> = ip.split('.').collect();
    if parts.len() == 4 && parts.iter().all(|p| !p.is_empty() && p.len() <= 3 && p.parse::<u8>().is_ok()) {
        Some(ip.to_string())
    } else {
        None
    }
}

pub struct RealEnv;

impl Env for RealEnv {
    fn adb_ready(&self) -> bool {
        adb_path().is_some()
    }

    fn adb_devices(&self) -> Option<String> {
        let adb = adb_path()?;
        run_program(&adb, &["devices"], 10).map(|r| r.text)
    }

    fn adb_shell(&self, serial: &str, cmd: &str, timeout_secs: u64) -> Option<String> {
        let adb = adb_path()?;
        run_program(&adb, &["-s", serial, "shell", cmd], timeout_secs).map(|r| r.text)
    }

    fn ping(&self, ip: &str) -> bool {
        let bin = ping_bin();
        run_program(Path::new(&bin), &["-n", "1", "-w", "800", ip], 4)
            .map(|r| r.ok)
            .unwrap_or(false)
    }

    fn windows_usb_ip(&self) -> String {
        // 对齐 Python netinfo.info(force=True)：绕开 10 秒缓存现扫。
        netinfo::refresh().usb
    }
}

pub struct State {
    last_try: Option<Instant>,
    root_cache: Option<(String, bool, Instant)>,
}

impl Default for State {
    fn default() -> Self {
        Self::new()
    }
}

impl State {
    pub fn new() -> Self {
        State { last_try: None, root_cache: None }
    }

    pub fn ensure_with(&mut self, mode: Mode, env: &dyn Env, force: bool) -> Outcome {
        let mut out = Outcome { decision: Decision::SkipNever, mode, rooted: None, serial: None };
        if mode == Mode::Never {
            out.decision = Decision::SkipNever;
            return out;
        }
        if !env.adb_ready() {
            out.decision = Decision::SkipNoAdb;
            return out;
        }
        let now = Instant::now();
        if !force {
            if let Some(t) = self.last_try {
                if now.duration_since(t).as_secs() < COOLDOWN_SECS {
                    out.decision = Decision::SkipCooldown;
                    return out;
                }
            }
        }
        let devs_text = env.adb_devices().unwrap_or_default();
        let devs = parse_devices(&devs_text);
        if !has_device(&devs) {
            // adb 通道不通：Windows 侧 RNDIS 已有 IP 就说明共享已开，直接放过。
            let usb = env.windows_usb_ip();
            out.decision = if !usb.is_empty() {
                Decision::SkipAdbOfflineRndisUp
            } else {
                Decision::SkipAdbOfflineNoRndis
            };
            return out;
        }
        let serial = match select_serial(&devs) {
            Some(s) => s,
            None => {
                out.decision = Decision::SkipNoDevice;
                return out;
            }
        };
        out.serial = Some(serial.clone());

        let ip = env.adb_shell(&serial, CMD_RNDIS_IP, 10).unwrap_or_default();
        if ip.contains("inet ") {
            out.decision = Decision::SkipAlreadyOn;
            return out;
        }

        let enable_reason = if mode == Mode::Always {
            Decision::EnableAlways
        } else {
            let rooted = self.rooted_for(&serial, env, now);
            out.rooted = Some(rooted);
            if rooted {
                // 已 root 手机：默认每次自动开 USB 共享，跳过 WiFi 探测。
                Decision::EnableRooted
            } else {
                let wip = env.adb_shell(&serial, CMD_WLAN_IP, 10).unwrap_or_default();
                if let Some(wip_ip) = parse_inet_ip(&wip) {
                    if env.ping(&wip_ip) {
                        out.decision = Decision::SkipWifiOk;
                        return out;
                    }
                }
                Decision::EnableWifiDown
            }
        };

        self.last_try = Some(now);
        match env.adb_shell(&serial, CMD_ENABLE, 15) {
            Some(_) => out.decision = enable_reason,
            None => out.decision = Decision::EnableFailed,
        }
        out
    }

    fn rooted_for(&mut self, serial: &str, env: &dyn Env, now: Instant) -> bool {
        if let Some((s, r, at)) = &self.root_cache {
            if s == serial && now.duration_since(*at).as_secs() < ROOT_CACHE_SECS {
                return *r;
            }
        }
        let rooted = env
            .adb_shell(serial, ROOT_PROBE_CMD, 8)
            .map(|t| detect_root_output(&t))
            .unwrap_or(false);
        self.root_cache = Some((serial.to_string(), rooted, now));
        rooted
    }
}

static STATE: Mutex<State> = Mutex::new(State { last_try: None, root_cache: None });

/// watchdog 每轮巡检调用；返回本次判定（含摘要信息）。
pub fn ensure(force: bool) -> Outcome {
    let m = mode();
    let env = RealEnv;
    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    guard.ensure_with(m, &env, force)
}

/// `--tether-once` 子命令：跑一次并打印一行摘要，供闸门/排查用。
pub fn cli_once(force: bool) -> Outcome {
    let out = ensure(force);
    println!("{}", out.summary());
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    struct Fake {
        adb_ready: bool,
        devices: String,
        rndis: String,
        wlan: String,
        root: String,
        ping_ok: bool,
        usb_ip: String,
        calls: RefCell<Vec<String>>,
    }

    impl Fake {
        fn new() -> Self {
            Fake {
                adb_ready: true,
                devices: "List of devices attached\nFAKESER001\tdevice\n".into(),
                rndis: String::new(),
                wlan: "    inet 192.168.1.1/24 scope global wlan0\n".into(),
                root: String::new(),
                ping_ok: true,
                usb_ip: String::new(),
                calls: RefCell::new(Vec::new()),
            }
        }
        fn called(&self, needle: &str) -> bool {
            self.calls.borrow().iter().any(|c| c.contains(needle))
        }
        fn count(&self, needle: &str) -> usize {
            self.calls.borrow().iter().filter(|c| c.contains(needle)).count()
        }
    }

    impl Env for Fake {
        fn adb_ready(&self) -> bool {
            self.adb_ready
        }
        fn adb_devices(&self) -> Option<String> {
            self.calls.borrow_mut().push("devices".into());
            Some(self.devices.clone())
        }
        fn adb_shell(&self, serial: &str, cmd: &str, _t: u64) -> Option<String> {
            self.calls.borrow_mut().push(format!("{}|{}", serial, cmd));
            if cmd.contains("rndis0") {
                Some(self.rndis.clone())
            } else if cmd.contains("wlan0") {
                Some(self.wlan.clone())
            } else if cmd.contains("setFunctions") {
                Some("ok\n".into())
            } else if cmd.contains("which su") {
                Some(self.root.clone())
            } else {
                Some(String::new())
            }
        }
        fn ping(&self, ip: &str) -> bool {
            self.calls.borrow_mut().push(format!("ping|{}", ip));
            self.ping_ok
        }
        fn windows_usb_ip(&self) -> String {
            self.calls.borrow_mut().push("win_usb".into());
            self.usb_ip.clone()
        }
    }

    #[test]
    fn parse_mode_three_states() {
        assert_eq!(parse_mode(r#"{"usb_tether":"always"}"#), Mode::Always);
        assert_eq!(parse_mode(r#"{"usb_tether":"never"}"#), Mode::Never);
        assert_eq!(parse_mode(r#"{"usb_tether":"auto"}"#), Mode::Auto);
        assert_eq!(parse_mode(r#"{"usb_tether":"weird"}"#), Mode::Auto);
        assert_eq!(parse_mode("{}"), Mode::Auto);
        assert_eq!(parse_mode(""), Mode::Auto);
    }

    #[test]
    fn never_touches_nothing() {
        let env = Fake::new();
        let mut st = State::new();
        let out = st.ensure_with(Mode::Never, &env, false);
        assert_eq!(out.decision, Decision::SkipNever);
        assert!(env.calls.borrow().is_empty());
    }

    #[test]
    fn rooted_auto_enables_without_wifi_probe() {
        let mut env = Fake::new();
        env.root = "/system/bin/su\n".into();
        env.ping_ok = true; // 即使 WiFi 通，rooted 也要开
        let mut st = State::new();
        let out = st.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out.decision, Decision::EnableRooted);
        assert_eq!(out.rooted, Some(true));
        assert!(env.called("setFunctions"));
        assert!(env.called("which su"));
        assert!(!env.called("wlan0"), "rooted 不该再探 WiFi");
        assert!(!env.called("ping|"));
    }

    #[test]
    fn non_rooted_auto_wifi_ok_skips() {
        let env = Fake::new(); // 默认 ping_ok=true
        let mut st = State::new();
        let out = st.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out.decision, Decision::SkipWifiOk);
        assert_eq!(out.rooted, Some(false));
        assert!(!env.called("setFunctions"));
        assert!(env.called("ping|192.168.1.1"));
    }

    #[test]
    fn non_rooted_auto_wifi_down_enables() {
        let mut env = Fake::new();
        env.ping_ok = false;
        let mut st = State::new();
        let out = st.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out.decision, Decision::EnableWifiDown);
        assert_eq!(out.rooted, Some(false));
        assert!(env.called("setFunctions"));
    }

    #[test]
    fn non_rooted_auto_wlan_missing_enables() {
        let mut env = Fake::new();
        env.wlan = String::new();
        env.ping_ok = true;
        let mut st = State::new();
        let out = st.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out.decision, Decision::EnableWifiDown);
        assert!(!env.called("ping|"));
    }

    #[test]
    fn always_skips_root_and_wifi_probes() {
        let env = Fake::new();
        let mut st = State::new();
        let out = st.ensure_with(Mode::Always, &env, false);
        assert_eq!(out.decision, Decision::EnableAlways);
        assert_eq!(out.rooted, None);
        assert!(env.called("setFunctions"));
        assert!(!env.called("which su"));
        assert!(!env.called("wlan0"));
    }

    #[test]
    fn already_on_skips() {
        let mut env = Fake::new();
        env.root = "/system/bin/su\n".into();
        env.rndis = "    inet 192.168.1.1/24 scope global rndis0\n".into();
        let mut st = State::new();
        let out = st.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out.decision, Decision::SkipAlreadyOn);
        assert!(!env.called("setFunctions"));
        assert!(!env.called("which su"));
    }

    #[test]
    fn adb_offline_checks_windows_rndis() {
        let mut env = Fake::new();
        env.devices = "List of devices attached\n".into();
        env.usb_ip = String::new();
        let mut st = State::new();
        let out = st.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out.decision, Decision::SkipAdbOfflineNoRndis);
        assert!(!env.called("setFunctions"));

        env.usb_ip = "192.168.1.1".into();
        let mut st2 = State::new();
        let out2 = st2.ensure_with(Mode::Auto, &env, false);
        assert_eq!(out2.decision, Decision::SkipAdbOfflineRndisUp);
        assert!(!env.called("setFunctions"));
    }

    #[test]
    fn missing_adb_and_multiple_devices() {
        let mut env = Fake::new();
        env.adb_ready = false;
        let mut st = State::new();
        assert_eq!(st.ensure_with(Mode::Auto, &env, false).decision, Decision::SkipNoAdb);

        let mut env2 = Fake::new();
        env2.devices = "List of devices attached\nAAA111\tdevice\nBBB222\tdevice\n".into();
        let mut st2 = State::new();
        assert_eq!(st2.ensure_with(Mode::Auto, &env2, false).decision, Decision::SkipNoDevice);
    }

    #[test]
    fn cooldown_blocks_second_attempt() {
        let mut env = Fake::new();
        env.root = "/system/bin/su\n".into();
        let mut st = State::new();
        assert_eq!(st.ensure_with(Mode::Auto, &env, false).decision, Decision::EnableRooted);
        assert_eq!(st.ensure_with(Mode::Auto, &env, false).decision, Decision::SkipCooldown);
        assert_eq!(env.count("setFunctions"), 1);
        // force 绕过冷却，且 root 缓存命中不重复探测
        assert_eq!(st.ensure_with(Mode::Auto, &env, true).decision, Decision::EnableRooted);
        assert_eq!(env.count("setFunctions"), 2);
        assert_eq!(env.count("which su"), 1);
    }

    #[test]
    fn root_probe_never_executes_su() {
        assert!(ROOT_PROBE_CMD.contains("which su"));
        assert!(ROOT_PROBE_CMD.contains("which magisk"));
        assert!(!ROOT_PROBE_CMD.contains("su -c"));
        assert!(!ROOT_PROBE_CMD.contains("su 0"));
        assert!(!ROOT_PROBE_CMD.contains("su root"));
    }

    #[test]
    fn helper_parsers() {
        let devs = parse_devices("List of devices attached\n8ABC\tdevice\nemulator-5582\tdevice\n");
        assert_eq!(devs.len(), 2);
        assert!(has_device(&devs));
        assert_eq!(select_serial(&devs), Some("8ABC".into()));
        let two = parse_devices("List of devices attached\nA\tdevice\nB\tdevice\n");
        assert_eq!(select_serial(&two), None);
        let offline = parse_devices("List of devices attached\nA\toffline\n");
        assert!(!has_device(&offline));

        assert!(detect_root_output("/system/bin/su\n"));
        assert!(!detect_root_output(""));
        assert!(!detect_root_output("which: not found\n"));

        assert_eq!(
            parse_inet_ip("    inet 192.168.1.1/24 scope global wlan0\n"),
            Some("192.168.1.1".into())
        );
        assert_eq!(parse_inet_ip("    inet6 fe80::1/64 scope link\n"), None);
        assert_eq!(parse_inet_ip(""), None);
    }
}
