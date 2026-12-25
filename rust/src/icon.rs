//! r0.18：按需从 .lnk / .exe / .ico 提取图标并转成 PNG 缓存（对齐 Python icons_dyn.py）。
//!
//! 不引第三方图片库：
//!  - 图标像素用 Win32 PrivateExtractIconsW / SHGetFileInfoW + GetIconInfo + GetDIBits 取 BGRA；
//!  - PNG 用纯 Rust 写（zlib stored 块 + CRC32/Adler32），128px 图约 66KB，够看板用；
//!  - 缓存目录 dashboard/icons/cache/<hash>.png，key 含 mtime，换图标会自动刷新。
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::UNIX_EPOCH;

use windows_sys::Win32::Graphics::Gdi::{
    DeleteObject, GetDC, GetDIBits, GetObjectW, ReleaseDC, BITMAP, BITMAPINFO,
    BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS, HBITMAP, HDC,
};
use windows_sys::Win32::UI::Shell::{SHGetFileInfoW, SHFILEINFOW, SHGFI_ICON, SHGFI_LARGEICON};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    DestroyIcon, GetIconInfo, PrivateExtractIconsW, HICON, ICONINFO,
};

static BUILD_LOCK: Mutex<()> = Mutex::new(());

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn cache_dir() -> PathBuf {
    crate::config::dashboard_dir().join("icons").join("cache")
}

fn fnv1a(data: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for &b in data {
        h ^= b as u64;
        h = h.wrapping_mul(0x100000001b3);
    }
    h
}

// ---------------------------------------------------------------- PNG 编码

fn crc32(data: &[u8]) -> u32 {
    let mut crc: u32 = 0xFFFF_FFFF;
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            crc = if crc & 1 != 0 { (crc >> 1) ^ 0xEDB8_8320 } else { crc >> 1 };
        }
    }
    !crc
}

fn adler32(data: &[u8]) -> u32 {
    let mut a: u32 = 1;
    let mut b: u32 = 0;
    for &x in data {
        a = (a + x as u32) % 65521;
        b = (b + a) % 65521;
    }
    (b << 16) | a
}

fn push_chunk(out: &mut Vec<u8>, kind: &[u8; 4], data: &[u8]) {
    out.extend_from_slice(&(data.len() as u32).to_be_bytes());
    let start = out.len();
    out.extend_from_slice(kind);
    out.extend_from_slice(data);
    let crc = crc32(&out[start..]);
    out.extend_from_slice(&crc.to_be_bytes());
}

/// RGBA 像素 → PNG 字节。zlib 用 stored（未压缩）deflate 块，零依赖。
pub fn png_encode(width: u32, height: u32, rgba: &[u8]) -> Vec<u8> {
    let mut raw: Vec<u8> = Vec::with_capacity((width as usize) * (height as usize) * 4 + height as usize);
    let row = (width as usize) * 4;
    for y in 0..height as usize {
        raw.push(0); // filter type 0
        let start = y * row;
        let end = (start + row).min(rgba.len());
        if start < rgba.len() {
            raw.extend_from_slice(&rgba[start..end]);
        }
        while raw.len() < (y + 1) * (row + 1) {
            raw.push(0);
        }
    }
    let mut z: Vec<u8> = Vec::with_capacity(raw.len() + 16);
    z.push(0x78);
    z.push(0x01);
    let mut pos = 0usize;
    loop {
        let remaining = raw.len() - pos;
        let n = remaining.min(65535);
        let last = pos + n >= raw.len();
        z.push(if last { 1 } else { 0 });
        z.extend_from_slice(&(n as u16).to_le_bytes());
        z.extend_from_slice(&(!(n as u16)).to_le_bytes());
        z.extend_from_slice(&raw[pos..pos + n]);
        pos += n;
        if last {
            break;
        }
    }
    z.extend_from_slice(&adler32(&raw).to_be_bytes());

    let mut out = Vec::with_capacity(z.len() + 64);
    out.extend_from_slice(&[137, 80, 78, 71, 13, 10, 26, 10]);
    let mut ihdr = Vec::with_capacity(13);
    ihdr.extend_from_slice(&width.to_be_bytes());
    ihdr.extend_from_slice(&height.to_be_bytes());
    ihdr.extend_from_slice(&[8, 6, 0, 0, 0]); // 8bit RGBA
    push_chunk(&mut out, b"IHDR", &ihdr);
    push_chunk(&mut out, b"IDAT", &z);
    push_chunk(&mut out, b"IEND", &[]);
    out
}

// ---------------------------------------------------------------- Win32 取图标

struct Pixels {
    w: i32,
    h: i32,
    rgba: Vec<u8>,
}

fn hicon_to_rgba(hicon: HICON) -> Option<Pixels> {
    if hicon == 0 {
        return None;
    }
    let mut ii: ICONINFO = unsafe { std::mem::zeroed() };
    let ok = unsafe { GetIconInfo(hicon, &mut ii) };
    if ok == 0 {
        return None;
    }
    let hbm: HBITMAP = if ii.hbmColor != 0 { ii.hbmColor } else { ii.hbmMask };
    let mut result = None;
    if hbm != 0 {
        let mut bm: BITMAP = unsafe { std::mem::zeroed() };
        let got = unsafe {
            GetObjectW(hbm, std::mem::size_of::<BITMAP>() as i32, &mut bm as *mut _ as *mut _)
        };
        if got > 0 && bm.bmWidth > 0 && bm.bmHeight > 0 {
            let w = bm.bmWidth;
            let h = bm.bmHeight;
            let mut bi: BITMAPINFO = unsafe { std::mem::zeroed() };
            bi.bmiHeader = BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: w,
                biHeight: -h,
                biPlanes: 1,
                biBitCount: 32,
                biCompression: BI_RGB,
                biSizeImage: 0,
                biXPelsPerMeter: 0,
                biYPelsPerMeter: 0,
                biClrUsed: 0,
                biClrImportant: 0,
            };
            let mut buf = vec![0u8; (w as usize) * (h as usize) * 4];
            let hdc: HDC = unsafe { GetDC(0) };
            if hdc != 0 {
                let lines = unsafe {
                    GetDIBits(hdc, hbm, 0, h as u32, buf.as_mut_ptr() as *mut _,
                              &mut bi, DIB_RGB_COLORS)
                };
                unsafe { ReleaseDC(0, hdc) };
                if lines > 0 {
                    let mut any_alpha = false;
                    for px in buf.chunks_exact_mut(4) {
                        let (b, g, r, a) = (px[0], px[1], px[2], px[3]);
                        px[0] = r;
                        px[1] = g;
                        px[2] = b;
                        if a != 0 {
                            any_alpha = true;
                        }
                    }
                    if !any_alpha {
                        for px in buf.chunks_exact_mut(4) {
                            px[3] = 255;
                        }
                    }
                    result = Some(Pixels { w, h, rgba: buf });
                }
            }
        }
    }
    if ii.hbmColor != 0 {
        unsafe { DeleteObject(ii.hbmColor) };
    }
    if ii.hbmMask != 0 {
        unsafe { DeleteObject(ii.hbmMask) };
    }
    result
}

fn icon_from_path(path: &str, size: i32) -> Option<Pixels> {
    let wpath = wide(path);
    let mut hicon: HICON = 0;
    let mut nid: u32 = 0;
    let got = unsafe {
        PrivateExtractIconsW(wpath.as_ptr(), 0, size, size, &mut hicon, &mut nid, 1, 0)
    };
    if got == 0 || hicon == 0 {
        return None;
    }
    let px = hicon_to_rgba(hicon);
    unsafe { DestroyIcon(hicon) };
    px
}

fn shell_icon(path: &str) -> Option<Pixels> {
    let wpath = wide(path);
    let mut sfi: SHFILEINFOW = unsafe { std::mem::zeroed() };
    let ok = unsafe {
        SHGetFileInfoW(wpath.as_ptr(), 0, &mut sfi, std::mem::size_of::<SHFILEINFOW>() as u32,
                       SHGFI_ICON | SHGFI_LARGEICON)
    };
    if ok == 0 || sfi.hIcon == 0 {
        return None;
    }
    let px = hicon_to_rgba(sfi.hIcon);
    unsafe { DestroyIcon(sfi.hIcon) };
    px
}

fn expand_env(s: &str) -> String {
    let mut out = String::new();
    let bytes = s.as_bytes();
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            if let Some(end) = s[i + 1..].find('%') {
                let name = &s[i + 1..i + 1 + end];
                if !name.is_empty() && name.len() <= 64 {
                    if let Ok(v) = std::env::var(name) {
                        out.push_str(&v);
                        i = i + 1 + end + 1;
                        continue;
                    }
                }
            }
        }
        let ch = s[i..].chars().next().unwrap();
        out.push(ch);
        i += ch.len_utf8();
    }
    out
}

/// 从 .lnk 原始字节里扫字符串（UTF-16LE 与 ANSI/GBK 两路），找 .ico / .exe 候选。
/// r0.52：部分快捷方式（如夸克）目标路径只存 ANSI/GBK，旧版只扫 UTF-16LE 会漏。
fn lnk_candidates(path: &Path) -> (Vec<String>, Vec<String>) {
    let raw = match fs::read(path) {
        Ok(b) => b,
        Err(_) => return (Vec::new(), Vec::new()),
    };
    let mut strings: Vec<String> = Vec::new();
    let mut run: Vec<u16> = Vec::new();
    let flush = |run: &mut Vec<u16>, strings: &mut Vec<String>| {
        if run.len() >= 4 {
            let s = String::from_utf16_lossy(run);
            strings.push(s);
        }
        run.clear();
    };
    let mut i = 0usize;
    while i + 1 < raw.len() {
        let lo = raw[i];
        let hi = raw[i + 1];
        let ok = (0x20..=0x7e).contains(&lo) && hi == 0
            || (0x4e..=0x9f).contains(&hi);
        if ok {
            run.push(u16::from_le_bytes([lo, hi]));
            i += 2;
        } else {
            flush(&mut run, &mut strings);
            i += 1;
        }
    }
    flush(&mut run, &mut strings);
    // ANSI/GBK 路径（LinkInfo 的 ANSI 分支）：按系统代码页解码后只留 .ico / .exe 结尾的串。
    let mut arun: Vec<u8> = Vec::new();
    let flush_a = |run: &mut Vec<u8>, out: &mut Vec<String>| {
        if run.len() >= 4 {
            let s = acp_to_string(run);
            let low = s.to_lowercase();
            if low.ends_with(".ico") || low.ends_with(".exe") {
                out.push(s);
            }
        }
        run.clear();
    };
    for &b in &raw {
        if b == 0 || b == 0x0d || b == 0x0a || b == 0x09 {
            flush_a(&mut arun, &mut strings);
        } else if (0x20..=0x7e).contains(&b) || b >= 0x80 {
            arun.push(b);
        } else {
            flush_a(&mut arun, &mut strings);
        }
    }
    flush_a(&mut arun, &mut strings);
    let mut icos = Vec::new();
    let mut exes = Vec::new();
    for s in strings {
        let t = s.trim_end_matches('\0').trim().to_string();
        if t.is_empty() {
            continue;
        }
        let low = t.to_lowercase();
        if low.ends_with(".ico") {
            icos.push(expand_env(&t));
        } else if low.ends_with(".exe") {
            exes.push(expand_env(&t));
        }
    }
    (icos, exes)
}

/// r0.52：按系统 ANSI 代码页（CP_ACP，中文机为 GBK）把字节转成字符串。
fn acp_to_string(bytes: &[u8]) -> String {
    use windows_sys::Win32::Globalization::MultiByteToWideChar;
    if bytes.is_empty() {
        return String::new();
    }
    let n = unsafe {
        MultiByteToWideChar(0, 0, bytes.as_ptr(), bytes.len() as i32, std::ptr::null_mut(), 0)
    };
    if n <= 0 {
        return String::new();
    }
    let mut w = vec![0u16; n as usize];
    let got = unsafe {
        MultiByteToWideChar(0, 0, bytes.as_ptr(), bytes.len() as i32, w.as_mut_ptr(), n)
    };
    if got <= 0 {
        return String::new();
    }
    String::from_utf16_lossy(&w[..got as usize])
}

fn build_pixels(path: &str) -> Option<Pixels> {
    let ext = Path::new(path).extension().and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase()).unwrap_or_default();
    // r0.52：Win32 图标 API 不认正斜杠，统一转成反斜杠再取（apps.json 里存的是 `/`）。
    let win = path.replace('/', "\\");
    match ext.as_str() {
        "ico" | "exe" => {
            for size in [256, 128, 64, 48, 32] {
                if let Some(px) = icon_from_path(&win, size) {
                    return Some(px);
                }
            }
            shell_icon(&win)
        }
        "lnk" => {
            let (icos, exes) = lnk_candidates(Path::new(&win));
            for c in icos.iter().chain(exes.iter()) {
                if Path::new(c).exists() {
                    for size in [256, 128, 64, 48, 32] {
                        if let Some(px) = icon_from_path(c, size) {
                            return Some(px);
                        }
                    }
                }
            }
            // 最后交给系统解析（PWA 快捷方式、中文路径都靠它）
            shell_icon(&win)
        }
        _ => None,
    }
}

/// 大于 128 的方图用 2x2 盒式平均缩到 128（足够看板图标清晰度）。
fn shrink_to_128(px: Pixels) -> Pixels {
    if px.w <= 128 || px.h <= 128 || px.w % 2 != 0 || px.h % 2 != 0 {
        return px;
    }
    let nw = px.w / 2;
    let nh = px.h / 2;
    if nw > 128 || nh > 128 {
        let half = Pixels { w: nw, h: nh, rgba: {
            let mut out = vec![0u8; (nw as usize) * (nh as usize) * 4];
            for y in 0..nh as usize {
                for x in 0..nw as usize {
                    let mut sum = [0u32; 4];
                    for dy in 0..2 {
                        for dx in 0..2 {
                            let sx = x * 2 + dx;
                            let sy = y * 2 + dy;
                            let i = (sy * px.w as usize + sx) * 4;
                            for c in 0..4 {
                                sum[c] += px.rgba[i + c] as u32;
                            }
                        }
                    }
                    let o = (y * nw as usize + x) * 4;
                    for c in 0..4 {
                        out[o + c] = (sum[c] / 4) as u8;
                    }
                }
            }
            out
        }};
        return shrink_to_128(half);
    }
    let mut out = vec![0u8; (nw as usize) * (nh as usize) * 4];
    for y in 0..nh as usize {
        for x in 0..nw as usize {
            let mut sum = [0u32; 4];
            for dy in 0..2 {
                for dx in 0..2 {
                    let sx = x * 2 + dx;
                    let sy = y * 2 + dy;
                    let i = (sy * px.w as usize + sx) * 4;
                    for c in 0..4 {
                        sum[c] += px.rgba[i + c] as u32;
                    }
                }
            }
            let o = (y * nw as usize + x) * 4;
            for c in 0..4 {
                out[o + c] = (sum[c] / 4) as u8;
            }
        }
    }
    Pixels { w: nw, h: nh, rgba: out }
}

fn build_png(path: &str) -> Option<Vec<u8>> {
    let px = shrink_to_128(build_pixels(path)?);
    Some(png_encode(px.w as u32, px.h as u32, &px.rgba))
}

/// r0.50：桌面 APP 窗口图标（从随包 agent.ico / 托盘图标取 64px RGBA）。
/// 返回 (rgba, width, height)；拿不到返回 None（窗口用系统默认图标，不阻塞打开）。
pub fn window_icon_rgba() -> Option<(Vec<u8>, u32, u32)> {
    let dash = crate::config::dashboard_dir();
    let root = crate::config::repo_root();
    let candidates = [
        dash.join("agent.ico"),
        dash.join("icons").join("tray.ico"),
        root.join("dashboard").join("agent.ico"),
        crate::config::assets_dir().join("tray.ico"),
    ];
    for p in &candidates {
        if !p.is_file() {
            continue;
        }
        if let Some(px) = icon_from_path(&p.to_string_lossy(), 64) {
            if px.w > 0 && px.h > 0
                && px.rgba.len() == (px.w as usize) * (px.h as usize) * 4
            {
                return Some((px.rgba, px.w as u32, px.h as u32));
            }
        }
    }
    None
}

/// r0.57：给原生 Dock 用的应用图标 RGBA（非预乘），等比缩放居中到 size×size 透明画布。
pub fn app_icon_rgba(path: &str, size: u32) -> Option<(Vec<u8>, u32, u32)> {
    let px = build_pixels(path)?;
    if px.w == 0 || px.h == 0
        || px.rgba.len() != (px.w as usize) * (px.h as usize) * 4
    {
        return None;
    }
    let size = size.clamp(16, 256) as usize;
    let out = scale_into_square(&px, size);
    Some((out, size as u32, size as u32))
}

fn scale_into_square(px: &Pixels, size: usize) -> Vec<u8> {
    let mut out = vec![0u8; size * size * 4];
    let sw = px.w as f64;
    let sh = px.h as f64;
    let scale = (size as f64 / sw).min(size as f64 / sh);
    let dw = ((sw * scale).round() as i32).clamp(1, size as i32);
    let dh = ((sh * scale).round() as i32).clamp(1, size as i32);
    let ox = (size as i32 - dw) / 2;
    let oy = (size as i32 - dh) / 2;
    let pw = px.w as usize;
    let ph = px.h as usize;
    for y in 0..dh {
        for x in 0..dw {
            let sx = (((x as f64 + 0.5) / scale) - 0.5).clamp(0.0, sw - 1.0);
            let sy = (((y as f64 + 0.5) / scale) - 0.5).clamp(0.0, sh - 1.0);
            let x0 = sx.floor() as usize;
            let y0 = sy.floor() as usize;
            let x1 = (x0 + 1).min(pw - 1);
            let y1 = (y0 + 1).min(ph - 1);
            let fx = sx - x0 as f64;
            let fy = sy - y0 as f64;
            let idx = |xx: usize, yy: usize| (yy * pw + xx) * 4;
            let mut c = [0f64; 4];
            for k in 0..4 {
                let p00 = px.rgba[idx(x0, y0) + k] as f64;
                let p10 = px.rgba[idx(x1, y0) + k] as f64;
                let p01 = px.rgba[idx(x0, y1) + k] as f64;
                let p11 = px.rgba[idx(x1, y1) + k] as f64;
                c[k] = (p00 * (1.0 - fx) + p10 * fx) * (1.0 - fy)
                    + (p01 * (1.0 - fx) + p11 * fx) * fy;
            }
            let dx = (ox + x).max(0) as usize;
            let dy = (oy + y).max(0) as usize;
            if dx < size && dy < size {
                let o = (dy * size + dx) * 4;
                out[o] = c[0].round().clamp(0.0, 255.0) as u8;
                out[o + 1] = c[1].round().clamp(0.0, 255.0) as u8;
                out[o + 2] = c[2].round().clamp(0.0, 255.0) as u8;
                out[o + 3] = c[3].round().clamp(0.0, 255.0) as u8;
            }
        }
    }
    out
}

/// 返回 PNG 字节；拿不到就返回 None。
pub fn icon_png(path: &str) -> Option<Vec<u8>> {
    let st = fs::metadata(path).ok()?;
    let mtime = st.modified().ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs()).unwrap_or(0);
    let key = format!("{:016x}", fnv1a(format!("{}|{}", path, mtime).as_bytes()));
    let out = cache_dir().join(format!("{}.png", key));
    if let Ok(b) = fs::read(&out) {
        if !b.is_empty() {
            return Some(b);
        }
    }
    let _g = BUILD_LOCK.lock().unwrap();
    if let Ok(b) = fs::read(&out) {
        if !b.is_empty() {
            return Some(b);
        }
    }
    let png = build_png(path)?;
    let _ = fs::create_dir_all(cache_dir());
    let _ = fs::write(&out, &png);
    Some(png)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn png_encoder_has_signature_and_chunks() {
        let rgba = vec![255u8; 4 * 4 * 4];
        let png = png_encode(4, 4, &rgba);
        assert_eq!(&png[..8], &[137, 80, 78, 71, 13, 10, 26, 10]);
        assert_eq!(&png[12..16], b"IHDR");
        assert!(png.windows(4).any(|w| w == b"IDAT"));
        assert_eq!(&png[png.len() - 8..png.len() - 4], b"IEND");
    }

    #[test]
    fn crc_and_adler_known_values() {
        assert_eq!(crc32(b"123456789"), 0xCBF4_3926);
        assert_eq!(adler32(b"Wikipedia"), 0x11E6_0398);
    }

    #[test]
    fn lnk_scan_finds_paths() {
        // 构造一段带 UTF-16LE 路径的假 lnk 字节
        let mut raw: Vec<u8> = vec![0u8; 8];
        for s in ["C:\\Apps\\foo.ico", "C:\\Apps\\bar.exe"] {
            for u in s.encode_utf16() {
                raw.extend_from_slice(&u.to_le_bytes());
            }
            raw.extend_from_slice(&[0, 0, 0xff, 0xff]);
        }
        let p = std::env::temp_dir().join(format!("agentdash-lnk-{}.lnk", std::process::id()));
        fs::write(&p, &raw).unwrap();
        let (icos, exes) = lnk_candidates(&p);
        let _ = fs::remove_file(&p);
        assert!(icos.iter().any(|s| s.to_lowercase().ends_with("foo.ico")));
        assert!(exes.iter().any(|s| s.to_lowercase().ends_with("bar.exe")));
    }

    #[test]
    fn lnk_scan_finds_ansi_exe_path() {
        // r0.52：GBK/ANSI 存的路径（夸克那种 lnk）也要能扫出来
        let raw = b"\x00\x01junk\x00C:\\Windows\\System32\\notepad.exe\x00\xff";
        let p = std::env::temp_dir().join(format!("agentdash-lnk-ansi-{}.lnk", std::process::id()));
        fs::write(&p, raw).unwrap();
        let (_, exes) = lnk_candidates(&p);
        let _ = fs::remove_file(&p);
        assert!(exes.iter().any(|s| s.to_ascii_lowercase().ends_with("notepad.exe")), "{:?}", exes);
    }

    #[test]
    fn scale_into_square_centers_and_fills() {
        // r0.57：Dock 图标缩放（2x2 纯红 → 4x4 铺满）
        let px = Pixels { w: 2, h: 2, rgba: vec![255, 0, 0, 255].repeat(4) };
        let out = scale_into_square(&px, 4);
        assert_eq!(out.len(), 4 * 4 * 4);
        for p in out.chunks_exact(4) {
            assert_eq!((p[0], p[1], p[2], p[3]), (255, 0, 0, 255));
        }
    }
}
