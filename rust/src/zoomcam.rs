//! r0.20：启动时拉起 Python 的 zoomcam.py（虚拟摄像头喂帧），对齐 Python
//! server.py::zoomcam_boot()。虚拟摄像头是复杂的 DirectShow 喂帧，按用户拍板
//! 继续复用 Python（pyvirtualcam），不用 Rust 重写；Rust 只负责「叫它上班」并
//! 把端口/配置指到 Rust 这边。
//!
//! 设计约束：
//!   · 交付包里没有 Python runtime / zoomcam.py，也不许写死本机绝对路径（红线）。
//!     因此只有在环境变量 AGENTDASH_PYTHON（python.exe）+ AGENTDASH_ZOOMCAM
//!     （zoomcam.py）都给出时才拉起；没给就静默跳过，主功能零影响。
//!   · 本机 start-rust-test.bat 里设置这两个变量，指向仓库的 runtime/python
//!     与 zoomcam/zoomcam.py。
//!   · 闸门隔离（AGENTDASH_RUST_NO_WATCHDOG=1）时不拉，避免污染生产设备。
//!   · zoomcam.py 自带 38999 单实例锁；这里也先探一次，重复启动它会自退，双保险。

use std::env;
use std::net::{SocketAddr, TcpStream};
use std::process::Command;
use std::time::Duration;

use crate::config;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

const LOCK_PORT: u16 = 38999;

fn port_alive(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    match TcpStream::connect_timeout(&addr, Duration::from_millis(400)) {
        Ok(s) => { drop(s); true }
        Err(_) => false,
    }
}

fn detached(cmd: &mut Command) {
    #[cfg(windows)]
    {
        // 与 watchdog 一致：脱离作业对象，工具命令结束不连根回收。
        const FLAGS: u32 = 0x00000008 | 0x00000200 | 0x00010000;
        // DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB
        cmd.creation_flags(FLAGS);
    }
}

/// 是否具备拉起条件（纯逻辑，便于单测）。
fn should_start(no_watchdog: bool, python: &str, script: &str, lock_busy: bool) -> bool {
    if no_watchdog || python.is_empty() || script.is_empty() {
        return false;
    }
    if !std::path::Path::new(python).is_file() || !std::path::Path::new(script).is_file() {
        return false;
    }
    !lock_busy
}

/// 服务启动时调用：条件满足则 detached 拉起 zoomcam.py。
pub fn ensure_zoomcam() {
    let no_watchdog = env::var("AGENTDASH_RUST_NO_WATCHDOG").ok().as_deref() == Some("1");
    let python = env::var("AGENTDASH_PYTHON").unwrap_or_default();
    let script = env::var("AGENTDASH_ZOOMCAM").unwrap_or_default();
    let lock_busy = port_alive(LOCK_PORT);
    if !should_start(no_watchdog, &python, &script, lock_busy) {
        return;
    }

    let base = format!("http://127.0.0.1:{}", config::port());
    let apps = config::apps_path();
    let mut cmd = Command::new(&python);
    cmd.arg(&script)
        .env("AGENTDASH_BASE", &base)
        .env("AGENTDASH_APPS_JSON", &apps);
    detached(&mut cmd);
    match cmd.spawn() {
        Ok(_) => println!("[r0.20] ZoomCam 已拉起（虚拟摄像头喂帧，{}）", base),
        Err(e) => eprintln!("[r0.20] ZoomCam 拉起失败: {}", e),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn no_watchdog_never_starts() {
        assert!(!should_start(true, "py", "zc.py", false));
    }

    #[test]
    fn missing_paths_never_starts() {
        assert!(!should_start(false, "", "", false));
    }

    #[test]
    fn lock_busy_never_starts() {
        assert!(!should_start(false, "py", "zc.py", true));
    }
}
