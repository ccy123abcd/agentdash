//! r0.07：Win32 字符串工具。只做 UTF-8 → UTF-16N，不引入额外依赖。
use std::ffi::OsStr;
use std::os::windows::ffi::OsStrExt;

pub fn wide(s: &str) -> Vec<u16> {
    OsStr::new(s).encode_wide().chain(std::iter::once(0)).collect()
}

pub fn fill(dst: &mut [u16], s: &str) {
    for (slot, unit) in dst.iter_mut().zip(s.encode_utf16().chain(std::iter::once(0))) {
        *slot = unit;
    }
}
