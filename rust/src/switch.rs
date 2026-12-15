//! r0.08：用户手动执行的 Python↔Rust 自启切换。
//!
//! 只在用户明确运行 `--switch-rust` / `--switch-python` 时改 HKCU Run：
//!   - 切 Rust：把 Python 的 `AgentDash` 值改名备份为 `AgentDashDisabledByRust`，
//!     再写 `AgentDashRust` 指向当前 exe --server；
//!   - 切回 Python：恢复 `AgentDash`，删除 `AgentDashRust`。
//! 绝不删文件、不碰 apps.json/token、不碰手机 APK；只影响下次登录自启。
use std::env;
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;

use windows_sys::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegDeleteValueW, RegOpenKeyExW, RegQueryValueExW,
    RegSetValueExW, HKEY_CURRENT_USER, KEY_READ, KEY_WRITE, REG_SZ,
};

const RUN_KEY: &str = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";
const PY_NAME: &str = "AgentDash";
const PY_BACKUP: &str = "AgentDashDisabledByRust";
const RUST_NAME: &str = "AgentDashRust";

fn wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
}

unsafe fn open(write: bool) -> Option<isize> {
    let key = wide(RUN_KEY);
    let mut hkey: isize = 0;
    let rc = if write {
        RegCreateKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, std::ptr::null(), 0,
            KEY_READ | KEY_WRITE, std::ptr::null(), &mut hkey, std::ptr::null_mut())
    } else {
        RegOpenKeyExW(HKEY_CURRENT_USER, key.as_ptr(), 0, KEY_READ, &mut hkey)
    };
    if rc == 0 { Some(hkey) } else { None }
}

unsafe fn read_value(hkey: isize, name: &str) -> Option<String> {
    let n = wide(name);
    let mut len = 0u32;
    if RegQueryValueExW(hkey, n.as_ptr(), std::ptr::null_mut(), std::ptr::null_mut(),
        std::ptr::null_mut(), &mut len) != 0 || len == 0 { return None; }
    let mut buf = vec![0u8; len as usize];
    if RegQueryValueExW(hkey, n.as_ptr(), std::ptr::null_mut(), std::ptr::null_mut(),
        buf.as_mut_ptr(), &mut len) != 0 { return None; }
    let units: Vec<u16> = buf.chunks_exact(2)
        .map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
    Some(String::from_utf16_lossy(&units))
}

unsafe fn write_value(hkey: isize, name: &str, value: &str) -> bool {
    let n = wide(name);
    let v = wide(value);
    RegSetValueExW(hkey, n.as_ptr(), 0, REG_SZ, v.as_ptr() as *const u8, (v.len() * 2) as u32) == 0
}

unsafe fn delete_value(hkey: isize, name: &str) {
    let n = wide(name);
    RegDeleteValueW(hkey, n.as_ptr());
}

pub fn switch_to_rust() {
    let exe = env::current_exe().unwrap_or_default();
    let cmd = format!("\"{}\" --server", exe.to_string_lossy());
    unsafe {
        let hkey = match open(true) { Some(h) => h, None => { println!("registry_open_failed"); return; } };
        let py = read_value(hkey, PY_NAME);
        if let Some(v) = py {
            if write_value(hkey, PY_BACKUP, &v) {
                delete_value(hkey, PY_NAME);
                println!("python_autostart=backed_up_as_{}", PY_BACKUP);
            } else {
                println!("backup_failed=1 (not touching Python entry)");
                RegCloseKey(hkey);
                return;
            }
        } else {
            println!("python_autostart=none");
        }
        if write_value(hkey, RUST_NAME, &cmd) {
            println!("rust_autostart=on");
        } else {
            println!("rust_autostart=failed");
        }
        RegCloseKey(hkey);
    }
    println!("note=this_only_affects_next_login;_restart_services_manually_for_immediate_switch");
}

pub fn switch_to_python() {
    unsafe {
        let hkey = match open(true) { Some(h) => h, None => { println!("registry_open_failed"); return; } };
        let backup = read_value(hkey, PY_BACKUP);
        if let Some(v) = backup {
            if write_value(hkey, PY_NAME, &v) {
                delete_value(hkey, PY_BACKUP);
                println!("python_autostart=restored");
            } else {
                println!("python_autostart=restore_failed");
            }
        } else {
            println!("python_autostart=already_default");
        }
        delete_value(hkey, RUST_NAME);
        println!("rust_autostart=off");
        RegCloseKey(hkey);
    }
    println!("note=this_only_affects_next_login;_restart_services_manually_for_immediate_switch");
}
