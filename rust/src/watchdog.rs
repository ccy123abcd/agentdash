//! r0.07：Rust 验证版 watchdog。独立进程模式，不与 Python watchdog 抢服务。
//!
//! 用法：
//!   --watchdog-loop   常驻守护：每 10s 探 /api/ping，坏了就 detached 拉起 --server
//!   --watchdog-check  单次探活，打印 healthy=true/false（闸门用，不拉进程）
//! 默认双击 exe = 起 server + 顺手拉一个 watchdog；--server 只起 server。
use std::env;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::process::Command;
use std::sync::OnceLock;
use std::thread;
use std::time::Duration;

use crate::{config, winutil};
use windows_sys::Win32::Foundation::{CloseHandle, ERROR_ALREADY_EXISTS, GetLastError};
use windows_sys::Win32::System::Threading::{
    CreateMutexW, CREATE_BREAKAWAY_FROM_JOB, CREATE_NEW_PROCESS_GROUP, DETACHED_PROCESS,
};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

const LOCK_NAME: &str = "Local\\AgentDashRustWatchdog";
static MUTEX: OnceLock<isize> = OnceLock::new();

/// 命名互斥保证同时只有一个 watchdog。句柄必须活到进程退出，不能提前 Close。
pub fn try_lock() -> bool {
    unsafe {
        let name = winutil::wide(LOCK_NAME);
        let h = CreateMutexW(std::ptr::null(), 1, name.as_ptr());
        if h == 0 { return false; }
        if GetLastError() == ERROR_ALREADY_EXISTS {
            CloseHandle(h);
            return false;
        }
        let _ = MUTEX.set(h);
        true
    }
}

fn detached(cmd: &mut Command) {
    #[cfg(windows)]
    {
        // 从对话/作业对象里起的子进程必须 BREAKAWAY，否则工具命令结束会被连根回收。
        const FLAGS: u32 = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB;
        cmd.creation_flags(FLAGS);
    }
}

pub fn health_once(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = match TcpStream::connect_timeout(&addr, Duration::from_secs(2)) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
    let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
    if stream.write_all(b"GET /api/ping HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n").is_err() {
        return false;
    }
    let mut buf = String::new();
    if stream.read_to_string(&mut buf).is_err() { return false; }
    buf.contains("200 OK") && buf.contains("\"ok\":true")
}

/// 闸门调用：只读探活，绝不拉进程。
pub fn check_once() -> bool {
    let ok = health_once(config::port());
    println!("healthy={}", ok);
    ok
}

fn spawn(mode: &str) -> bool {
    let exe = match env::current_exe() {
        Ok(p) => p,
        Err(_) => return false,
    };
    let mut cmd = Command::new(exe);
    cmd.arg(mode);
    detached(&mut cmd);
    match cmd.spawn() {
        Ok(_) => true,
        Err(e) => {
            eprintln!("[rust/watchdog] spawn {} 失败: {}", mode, e);
            false
        }
    }
}

/// 默认 server 模式顺手拉起 watchdog；已有 watchdog 时子进程会因互斥秒退。
pub fn ensure_watchdog() {
    if env::var("AGENTDASH_RUST_NO_WATCHDOG").ok().as_deref() == Some("1") {
        return;
    }
    if !spawn("--watchdog-loop") {
        eprintln!("[rust/watchdog] 守护进程未能拉起，服务仍可正常使用");
    }
}

pub fn loop_forever() {
    if !try_lock() {
        eprintln!("[rust/watchdog] 已有 watchdog 在跑，本次退出");
        return;
    }
    println!("[rust/watchdog] 守护启动，端口 {}", config::port());
    let mut last_tether: Option<crate::tether::Decision> = None;
    loop {
        if !health_once(config::port()) {
            eprintln!("[rust/watchdog] /api/ping 不健康，重新拉起 server");
            let _ = spawn("--server");
        }
        // r0.16：每轮巡检按 apps.json 的 usb_tether 三态决定是否开 USB 共享
        // （已 root 手机 auto 也直接开；对齐 Python watchdog 每轮 ensure_usb_tether()）。
        let out = crate::tether::ensure(false);
        if last_tether.as_ref() != Some(&out.decision) {
            if !matches!(
                out.decision,
                crate::tether::Decision::SkipCooldown | crate::tether::Decision::SkipNever
            ) {
                eprintln!("[rust/watchdog] tether {}", out.summary());
            }
            last_tether = Some(out.decision);
        }
        thread::sleep(Duration::from_secs(10));
    }
}
