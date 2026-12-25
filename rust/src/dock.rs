//! r0.57：原生 Rust Dock 栏（Win32 分层窗口自绘，零前端依赖）。
//!
//! 形态：
//!  - 屏幕底部（主屏工作区）水平居中，无边框、置顶、不进任务栏/Alt-Tab、不抢焦点；
//!  - 图标与顺序直接读 `apps.json` 的 `apps`（与启动页同一份，手机/桌面改动自动同步）；
//!  - 单击启动（复用 `launcher::launch_by_id`）；悬停放大（macOS 风格）；拖动排序写回 apps.json；
//!  - 可选自动隐藏（鼠标离开下滑隐藏，靠近屏幕底边再出现）。
//!
//! 线程：主进程内独立线程（自有消息循环 + 渲染节拍），`dock_enabled=false` 时不建窗口；
//! `AGENTDASH_RUST_DOCK=off` 可完全关闭（闸门/隔离测试用）。
//!
//! 配置：`dock_enabled / dock_size / dock_magnify / dock_magnify_scale / dock_autohide`
//! （见 `config_store.rs`，默认值/范围与设置页一致）。
use std::cell::RefCell;
use std::collections::HashMap;
use std::fs;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use windows_sys::Win32::Foundation::{HWND, LPARAM, LRESULT, POINT, RECT, SIZE, WPARAM};
use windows_sys::Win32::Graphics::Gdi::{
    CreateCompatibleDC, CreateDIBSection, DeleteDC, DeleteObject, GetDC, GetDeviceCaps, ReleaseDC,
    ScreenToClient, SelectObject, AC_SRC_ALPHA, AC_SRC_OVER, BI_RGB, BITMAPINFO, BITMAPINFOHEADER,
    BLENDFUNCTION, DIB_RGB_COLORS, HBITMAP, HDC, HGDIOBJ, LOGPIXELSX,
};
use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
use windows_sys::Win32::UI::Input::KeyboardAndMouse::{ReleaseCapture, SetCapture};
use windows_sys::Win32::UI::WindowsAndMessaging::{
    CreateWindowExW, DefWindowProcW, DestroyWindow, DispatchMessageW, GetCursorPos,
    GetSystemMetrics, HWND_TOPMOST, PeekMessageW, RegisterClassExW, SetWindowPos, ShowWindow,
    SystemParametersInfoW, TranslateMessage, UpdateLayeredWindow, MA_NOACTIVATE, MSG, PM_REMOVE,
    SM_CYSCREEN, SPI_GETWORKAREA, SW_SHOWNOACTIVATE, SWP_NOACTIVATE, SWP_NOSIZE, ULW_ALPHA,
    WM_CAPTURECHANGED, WM_DESTROY, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_MOUSEACTIVATE, WM_MOUSEMOVE,
    WNDCLASSEXW, WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_POPUP,
};

use crate::config_store::DockSettings;
use crate::json::JVal;

static REFRESH: AtomicBool = AtomicBool::new(false);
static CLASS_NAME: &str = "AgentDashDockWindow";

/// 配置保存后通知 Dock 线程立即刷新（开关/大小/顺序）。
pub fn refresh() {
    REFRESH.store(true, Ordering::SeqCst);
}

/// 启动 Dock 线程（主进程启动时调用一次；`AGENTDASH_RUST_DOCK=off` 时跳过）。
pub fn start() {
    if std::env::var("AGENTDASH_RUST_DOCK").ok().as_deref() == Some("off") {
        return;
    }
    thread::Builder::new().name("agentdash-dock".into()).spawn(|| {
        // 图标提取走 shell/COM 路径时更稳。
        unsafe {
            windows_sys::Win32::System::Com::CoInitializeEx(std::ptr::null(), 0x2);
        }
        if let Err(e) = run_loop() {
            eprintln!("[rust/dock] 线程退出: {}", e);
        }
    }).ok();
}

#[derive(Clone, Debug, PartialEq)]
struct DockItem {
    id: String,
    name: String,
    target: String,
}

impl DockItem {
    fn key(&self) -> String {
        format!("{}|{}", self.id, self.target)
    }
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn read_config() -> (DockSettings, Vec<DockItem>) {
    let raw = fs::read_to_string(crate::config::apps_path()).unwrap_or_default();
    let cfg = crate::json::parse(&raw).unwrap_or(JVal::Obj(Vec::new()));
    let settings = crate::config_store::dock_settings_from(&cfg);
    let mut items = Vec::new();
    if let Some(JVal::Arr(xs)) = cfg.get("apps") {
        for a in xs {
            let id = a.get("id").and_then(|v| v.as_str()).unwrap_or("").to_string();
            if id.is_empty() {
                continue;
            }
            let name = a.get("name").and_then(|v| v.as_str()).unwrap_or("").to_string();
            let target = a.get("target").and_then(|v| v.as_str()).unwrap_or("").to_string();
            items.push(DockItem { id, name, target });
        }
    }
    (settings, items)
}

fn items_sig(items: &[DockItem]) -> String {
    items.iter().map(|i| i.key()).collect::<Vec<_>>().join("||")
}

// ---------------------------------------------------------------- 纯函数（可单测）

/// 每个图标的悬停目标缩放：鼠标所在图标最大，左右邻居按距离衰减。
pub fn hover_scales(hover: Option<usize>, n: usize, mag_scale: f64) -> Vec<f64> {
    let mag = mag_scale.clamp(1.0, 1.6);
    let mut out = vec![1.0; n];
    if let Some(h) = hover {
        if h < n && mag > 1.0 {
            for (i, s) in out.iter_mut().enumerate() {
                let d = (i as i32 - h as i32).abs() as f64;
                if d < 2.0 {
                    let f = 1.0 - d / 2.0;
                    *s = 1.0 + (mag - 1.0) * f;
                }
            }
        }
    }
    out
}

/// 拖动排序：把 from 位置的元素移到 to 位置（其它元素顺次移动）。
pub fn move_item<T: Clone>(items: &[T], from: usize, to: usize) -> Vec<T> {
    let mut v = items.to_vec();
    if from >= v.len() || to >= v.len() || from == to {
        return v;
    }
    let it = v.remove(from);
    v.insert(to, it);
    v
}

/// 窗口几何：底部居中 + 放大溢出边距。返回 (x, y, w, h)。
pub fn dock_geometry(work: (i32, i32, i32, i32), n: usize, base: i32, gap: i32,
                     pad_x: i32, pad_y: i32, max_scale: f64) -> (i32, i32, i32, i32) {
    let extra = ((base as f64) * (max_scale.clamp(1.0, 1.6) - 1.0)).ceil() as i32;
    let margin_x = extra * 2 + 10;
    let margin_top = extra + 4;
    let content_w = if n > 0 { n as i32 * base + (n as i32 - 1).max(0) * gap } else { base * 2 };
    let w = pad_x * 2 + content_w + margin_x * 2;
    let h = pad_y * 2 + base + margin_top;
    let x = work.0 + ((work.2 - work.0) - w) / 2;
    let y = work.3 - h;
    (x, y, w, h)
}

/// 给定光标 x（客户区坐标），算落在第几个图标槽位（最近槽位，夹紧到 0..n-1）。
pub fn slot_at(x: i32, n: usize, margin_x: i32, pad_x: i32, base: i32, gap: i32) -> usize {
    if n == 0 {
        return 0;
    }
    let start = (margin_x + pad_x) as f64;
    let step = (base + gap) as f64;
    let rel = (x as f64 - start - base as f64 / 2.0) / step;
    (rel.round() as i32).clamp(0, n as i32 - 1) as usize
}

// ---------------------------------------------------------------- 绘制辅助

fn point_in_rect(x: i32, y: i32, r: (i32, i32, i32, i32)) -> bool {
    x >= r.0 && y >= r.1 && x < r.2 && y < r.3
}

/// 圆角矩形 SDF 覆盖率（1px 抗锯齿）。
fn round_rect_cov(px: f32, py: f32, x0: f32, y0: f32, x1: f32, y1: f32, r: f32) -> f32 {
    let hw = (x1 - x0) * 0.5;
    let hh = (y1 - y0) * 0.5;
    if hw <= 0.0 || hh <= 0.0 {
        return 0.0;
    }
    let r = r.min(hw).min(hh).max(0.0);
    let cx = (x0 + x1) * 0.5;
    let cy = (y0 + y1) * 0.5;
    let qx = (px - cx).abs() - (hw - r);
    let qy = (py - cy).abs() - (hh - r);
    let d = (qx.max(0.0).powi(2) + qy.max(0.0).powi(2)).sqrt() + qx.max(qy).min(0.0) - r;
    (0.5 - d).clamp(0.0, 1.0)
}

/// 往预乘 BGRA 缓冲上叠一个非预乘颜色 (r,g,b,a)，a ∈ [0,1]。
#[inline]
fn blend_px(buf: &mut [u8], w: i32, h: i32, x: i32, y: i32, r: u8, g: u8, b: u8, a: f32) {
    if x < 0 || y < 0 || x >= w || y >= h || a <= 0.0 {
        return;
    }
    let i = ((y * w + x) * 4) as usize;
    let ia = 1.0 - a;
    let dr = buf[i + 2] as f32;
    let dg = buf[i + 1] as f32;
    let db = buf[i] as f32;
    let da = buf[i + 3] as f32;
    buf[i] = (b as f32 * a + db * ia).clamp(0.0, 255.0) as u8;
    buf[i + 1] = (g as f32 * a + dg * ia).clamp(0.0, 255.0) as u8;
    buf[i + 2] = (r as f32 * a + dr * ia).clamp(0.0, 255.0) as u8;
    buf[i + 3] = ((a * 255.0) + da * ia).clamp(0.0, 255.0) as u8;
}

fn fill_round_rect(buf: &mut [u8], w: i32, h: i32, x0: f32, y0: f32, x1: f32, y1: f32,
                   radius: f32, r: u8, g: u8, b: u8, alpha: f32) {
    let ix0 = x0.floor() as i32;
    let iy0 = y0.floor() as i32;
    let ix1 = x1.ceil() as i32;
    let iy1 = y1.ceil() as i32;
    for y in iy0..=iy1 {
        for x in ix0..=ix1 {
            let cov = round_rect_cov(x as f32 + 0.5, y as f32 + 0.5, x0, y0, x1, y1, radius);
            if cov > 0.0 {
                blend_px(buf, w, h, x, y, r, g, b, alpha * cov);
            }
        }
    }
}

/// 把 src（RGBA 非预乘，sw×sh）双线性缩放绘制到 dest 矩形（预乘 BGRA 缓冲）。
fn draw_rgba_scaled(buf: &mut [u8], w: i32, h: i32, src: &[u8], sw: i32, sh: i32,
                    dx: i32, dy: i32, dw: i32, dh: i32, alpha: f32) {
    if dw <= 0 || dh <= 0 || sw <= 0 || sh <= 0 {
        return;
    }
    for yy in 0..dh {
        let sy = ((yy as f32 + 0.5) * sh as f32 / dh as f32 - 0.5).clamp(0.0, (sh - 1) as f32);
        let y0 = sy.floor() as i32;
        let y1 = (y0 + 1).min(sh - 1);
        let fy = sy - y0 as f32;
        for xx in 0..dw {
            let sx = ((xx as f32 + 0.5) * sw as f32 / dw as f32 - 0.5).clamp(0.0, (sw - 1) as f32);
            let x0 = sx.floor() as i32;
            let x1 = (x0 + 1).min(sw - 1);
            let fx = sx - x0 as f32;
            let idx = |ix: i32, iy: i32| ((iy * sw + ix) * 4) as usize;
            let mut c = [0f32; 4];
            for k in 0..4 {
                let p00 = src[idx(x0, y0) + k] as f32;
                let p10 = src[idx(x1, y0) + k] as f32;
                let p01 = src[idx(x0, y1) + k] as f32;
                let p11 = src[idx(x1, y1) + k] as f32;
                c[k] = (p00 * (1.0 - fx) + p10 * fx) * (1.0 - fy)
                    + (p01 * (1.0 - fx) + p11 * fx) * fy;
            }
            let a = (c[3] / 255.0) * alpha;
            if a <= 0.0 {
                continue;
            }
            blend_px(buf, w, h, dx + xx, dy + yy,
                     c[0].round().clamp(0.0, 255.0) as u8,
                     c[1].round().clamp(0.0, 255.0) as u8,
                     c[2].round().clamp(0.0, 255.0) as u8, a);
        }
    }
}

/// 自动隐藏时的下滑量：让窗口顶边落到屏幕底边（含任务栏）之外，避免置顶窗口盖住任务栏。
fn hide_offset(win_h: i32, work_bottom: i32, screen_bottom: i32) -> f64 {
    (win_h + (screen_bottom - work_bottom).max(0)) as f64
}

fn name_color(name: &str) -> (u8, u8, u8) {
    let mut h: u32 = 2166136261;
    for b in name.bytes() {
        h ^= b as u32;
        h = h.wrapping_mul(16777619);
    }
    let palette = [(66, 133, 244), (219, 68, 55), (244, 180, 0), (15, 157, 88),
                   (171, 71, 188), (0, 172, 193), (255, 112, 67)];
    palette[(h as usize) % palette.len()]
}

// ---------------------------------------------------------------- Dock 状态

struct Dock {
    hwnd: HWND,
    settings: DockSettings,
    items: Vec<DockItem>,
    dpi: f64,
    base: i32,
    gap: i32,
    pad_x: i32,
    pad_y: i32,
    margin_x: i32,
    margin_top: i32,
    capsule_h: i32,
    work: (i32, i32, i32, i32),
    /// 主屏底边（含任务栏区域）。自动隐藏要滑到任务栏下面/屏幕外，否则置顶窗口会盖住任务栏。
    screen_bottom: i32,
    win_x: i32,
    win_y: i32,
    win_w: i32,
    win_h: i32,
    cur_y: i32,
    scales: Vec<f64>,
    hover: Option<usize>,
    hidden_off: f64,
    mouse_down: bool,
    drag_idx: Option<usize>,
    drag_start_x: i32,
    dragging: bool,
    dirty: bool,
    icons: HashMap<String, Option<(Vec<u8>, u32, u32)>>,
    icon_rects: Vec<(i32, i32, i32, i32)>,
    mem_dc: HDC,
    dib: HBITMAP,
    dib_bits: *mut u8,
    old_bmp: HGDIOBJ,
}

impl Dock {
    fn new(settings: DockSettings, items: Vec<DockItem>) -> Result<Dock, String> {
        let mut d = Dock {
            hwnd: 0,
            settings,
            items,
            dpi: 1.0,
            base: 56,
            gap: 10,
            pad_x: 14,
            pad_y: 9,
            margin_x: 20,
            margin_top: 20,
            capsule_h: 74,
            work: (0, 0, 1920, 1080),
            screen_bottom: 1080,
            win_x: 0,
            win_y: 0,
            win_w: 300,
            win_h: 90,
            cur_y: 0,
            scales: Vec::new(),
            hover: None,
            hidden_off: 0.0,
            mouse_down: false,
            drag_idx: None,
            drag_start_x: 0,
            dragging: false,
            dirty: true,
            icons: HashMap::new(),
            icon_rects: Vec::new(),
            mem_dc: 0,
            dib: 0,
            dib_bits: std::ptr::null_mut(),
            old_bmp: 0,
        };
        d.compute_metrics();
        d.load_icons();
        let hwnd = unsafe { create_dock_window(d.win_x, d.win_y, d.win_w, d.win_h)? };
        d.hwnd = hwnd;
        d.cur_y = d.win_y;
        d.realloc_surface();
        d.render();
        Ok(d)
    }

    fn compute_metrics(&mut self) {
        let s = unsafe {
            let dc = GetDC(0);
            let dpi = GetDeviceCaps(dc, LOGPIXELSX as i32) as f64;
            ReleaseDC(0, dc);
            (dpi / 96.0).clamp(0.75, 3.0)
        };
        self.dpi = s;
        let base = ((self.settings.size as f64) * s).round() as i32;
        self.base = base.max(24);
        self.gap = ((self.base as f64) * 0.18).round() as i32;
        self.pad_x = ((self.base as f64) * 0.26).round() as i32;
        self.pad_y = ((self.base as f64) * 0.16).round() as i32;
        self.capsule_h = self.base + self.pad_y * 2;
        let max_scale = if self.settings.magnify { self.settings.magnify_scale } else { 1.0 };
        let extra = ((self.base as f64) * (max_scale - 1.0)).ceil() as i32;
        self.margin_x = extra * 2 + 10;
        self.margin_top = extra + 4;
        let n = self.items.len();
        let content_w = if n > 0 { n as i32 * self.base + (n as i32 - 1).max(0) * self.gap }
                        else { self.base * 2 };
        self.win_w = self.pad_x * 2 + content_w + self.margin_x * 2;
        self.win_h = self.pad_y * 2 + self.base + self.margin_top;
        let mut rc: RECT = unsafe { std::mem::zeroed() };
        unsafe { SystemParametersInfoW(SPI_GETWORKAREA, 0, &mut rc as *mut RECT as *mut _, 0); }
        if rc.right > rc.left && rc.bottom > rc.top {
            self.work = (rc.left, rc.top, rc.right, rc.bottom);
        }
        let screen_h = unsafe { GetSystemMetrics(SM_CYSCREEN) };
        self.screen_bottom = self.work.1 + screen_h.max(self.work.3 - self.work.1);
        let (x, y, w, h) = dock_geometry(self.work, n, self.base, self.gap,
                                         self.pad_x, self.pad_y, max_scale);
        self.win_x = x;
        self.win_y = y;
        self.win_w = w;
        self.win_h = h;
        self.scales.resize(n, 1.0);
        self.scales.truncate(n);
    }

    fn load_icons(&mut self) {
        for item in &self.items {
            let key = item.target.clone();
            if self.icons.contains_key(&key) {
                continue;
            }
            let low = item.target.to_ascii_lowercase();
            let icon = if low.ends_with(".lnk") || low.ends_with(".exe") || low.ends_with(".ico") {
                crate::icon::app_icon_rgba(&item.target, 192)
            } else {
                None
            };
            self.icons.insert(key, icon);
        }
    }

    fn realloc_surface(&mut self) {
        unsafe {
            if self.dib != 0 {
                DeleteObject(self.dib as HGDIOBJ);
                self.dib = 0;
            }
            if self.mem_dc != 0 {
                DeleteDC(self.mem_dc);
                self.mem_dc = 0;
            }
            if self.win_w <= 0 || self.win_h <= 0 {
                return;
            }
            let dc = CreateCompatibleDC(0);
            let mut bmi: BITMAPINFO = std::mem::zeroed();
            bmi.bmiHeader.biSize = std::mem::size_of::<BITMAPINFOHEADER>() as u32;
            bmi.bmiHeader.biWidth = self.win_w;
            bmi.bmiHeader.biHeight = -self.win_h;
            bmi.bmiHeader.biPlanes = 1;
            bmi.bmiHeader.biBitCount = 32;
            bmi.bmiHeader.biCompression = BI_RGB;
            let mut bits: *mut std::ffi::c_void = std::ptr::null_mut();
            let dib = CreateDIBSection(dc, &bmi, DIB_RGB_COLORS, &mut bits, 0, 0);
            if dib == 0 || bits.is_null() {
                DeleteDC(dc);
                return;
            }
            self.old_bmp = SelectObject(dc, dib as HGDIOBJ);
            self.mem_dc = dc;
            self.dib = dib;
            self.dib_bits = bits as *mut u8;
        }
    }

    fn apply(&mut self, settings: DockSettings, items: Vec<DockItem>) {
        let size_changed = settings.size != self.settings.size
            || settings.magnify != self.settings.magnify
            || settings.magnify_scale != self.settings.magnify_scale;
        let items_changed = items_sig(&items) != items_sig(&self.items);
        self.settings = settings;
        if items_changed {
            self.items = items;
            self.load_icons();
        }
        if size_changed || items_changed {
            self.compute_metrics();
            self.realloc_surface();
            unsafe {
                SetWindowPos(self.hwnd, HWND_TOPMOST, self.win_x, self.win_y,
                             self.win_w, self.win_h, SWP_NOACTIVATE);
            }
            self.cur_y = self.win_y;
        }
        self.dirty = true;
    }

    fn icon_rect(&self, i: usize, scale: f64) -> (i32, i32, i32, i32) {
        let size = ((self.base as f64) * scale).round() as i32;
        let slot_left = self.margin_x + self.pad_x + i as i32 * (self.base + self.gap);
        let x = slot_left + (self.base - size) / 2;
        let bottom = self.win_h - self.pad_y;
        let y = bottom - size;
        (x, y, x + size, y + size)
    }

    fn render(&mut self) {
        if self.dib_bits.is_null() || self.win_w <= 0 || self.win_h <= 0 {
            return;
        }
        let w = self.win_w;
        let h = self.win_h;
        unsafe {
            std::ptr::write_bytes(self.dib_bits, 0, (w * h * 4) as usize);
        }
        let buf = unsafe { std::slice::from_raw_parts_mut(self.dib_bits, (w * h * 4) as usize) };
        // 胶囊底：半透明深色 + 细边
        let cap_x0 = self.margin_x as f32;
        let cap_x1 = (w - self.margin_x) as f32;
        let cap_y0 = (h - self.capsule_h) as f32;
        let cap_y1 = h as f32;
        let radius = (self.capsule_h as f32) * 0.5;
        fill_round_rect(buf, w, h, cap_x0, cap_y0, cap_x1, cap_y1, radius, 255, 255, 255, 0.10);
        fill_round_rect(buf, w, h, cap_x0 + 1.0, cap_y0 + 1.0, cap_x1 - 1.0, cap_y1 - 1.0,
                        (radius - 1.0).max(0.0), 15, 18, 23, 0.86);

        // 图标（按缩放从小到大画，放大的盖在上面）
        let n = self.items.len();
        let mut order: Vec<usize> = (0..n).collect();
        order.sort_by(|a, b| self.scales.get(*a).unwrap_or(&1.0)
            .partial_cmp(self.scales.get(*b).unwrap_or(&1.0))
            .unwrap_or(std::cmp::Ordering::Equal));
        let mut rects = vec![(0, 0, 0, 0); n];
        for i in 0..n {
            let s = *self.scales.get(i).unwrap_or(&1.0);
            rects[i] = self.icon_rect(i, s);
        }
        for i in order {
            let r = rects[i];
            let item = &self.items[i];
            let key = item.target.clone();
            if let Some(Some((rgba, sw, sh))) = self.icons.get(&key) {
                draw_rgba_scaled(buf, w, h, rgba, *sw as i32, *sh as i32,
                                 r.0, r.1, r.2 - r.0, r.3 - r.1, 1.0);
            } else {
                // 占位图标：按名字取色的圆角方块 + 白色小图形
                let (cr, cg, cb) = name_color(&item.name);
                let pad = ((r.2 - r.0) as f32 * 0.08).round() as i32;
                fill_round_rect(buf, w, h, (r.0 + pad) as f32, (r.1 + pad) as f32,
                                (r.2 - pad) as f32, (r.3 - pad) as f32,
                                (r.2 - r.0) as f32 * 0.22, cr, cg, cb, 0.95);
                let gx0 = r.0 as f32 + (r.2 - r.0) as f32 * 0.30;
                let gx1 = r.0 as f32 + (r.2 - r.0) as f32 * 0.70;
                let gy0 = r.1 as f32 + (r.3 - r.1) as f32 * 0.30;
                let gy1 = r.1 as f32 + (r.3 - r.1) as f32 * 0.70;
                fill_round_rect(buf, w, h, gx0, gy0, gx1, gy1,
                                (r.2 - r.0) as f32 * 0.12, 255, 255, 255, 0.85);
            }
        }
        self.icon_rects = rects;
        // 提交到分层窗口
        unsafe {
            let screen_dc = GetDC(0);
            let pt_dst = POINT { x: self.win_x, y: self.cur_y };
            let size = SIZE { cx: self.win_w, cy: self.win_h };
            let pt_src = POINT { x: 0, y: 0 };
            let blend = BLENDFUNCTION {
                BlendOp: AC_SRC_OVER as u8,
                BlendFlags: 0,
                SourceConstantAlpha: 255,
                AlphaFormat: AC_SRC_ALPHA as u8,
            };
            UpdateLayeredWindow(self.hwnd, screen_dc, &pt_dst, &size, self.mem_dc, &pt_src,
                                0, &blend, ULW_ALPHA);
            ReleaseDC(0, screen_dc);
        }
    }

    fn tick(&mut self) -> bool {
        let mut fast = false;
        let mut pt = POINT { x: 0, y: 0 };
        unsafe { GetCursorPos(&mut pt); }
        let mut cpt = pt;
        unsafe { ScreenToClient(self.hwnd, &mut cpt); }

        // 悬停检测（拖动或自动隐藏中不放大）
        let hidden_ratio = if self.win_h > 0 { self.hidden_off / self.win_h as f64 } else { 0.0 };
        let new_hover = if self.dragging || hidden_ratio > 0.5 {
            None
        } else {
            self.icon_rects.iter().position(|r| point_in_rect(cpt.x, cpt.y, *r))
        };
        if new_hover != self.hover {
            self.hover = new_hover;
            fast = true;
        }
        let mag = if self.settings.magnify { self.settings.magnify_scale } else { 1.0 };
        let targets = hover_scales(self.hover, self.items.len(), mag);
        let mut animating = false;
        for (i, t) in targets.iter().enumerate() {
            if let Some(s) = self.scales.get_mut(i) {
                let diff = *t - *s;
                if diff.abs() > 0.002 {
                    *s += diff * 0.28;
                    animating = true;
                } else {
                    *s = *t;
                }
            }
        }
        if animating {
            fast = true;
            self.dirty = true;
        }

        // 自动隐藏
        let want_hidden = if self.settings.autohide && !self.dragging && !self.mouse_down {
            let near_bottom = pt.y >= self.work.3 - 6;
            let over = point_in_rect(pt.x, pt.y,
                (self.win_x, self.cur_y, self.win_x + self.win_w, self.cur_y + self.win_h))
                && self.hidden_off < 10.0;
            !(near_bottom || over || self.hover.is_some())
        } else {
            false
        };
        // 隐藏时整块滑到屏幕底边之外（含任务栏高度）：置顶窗口若只滑到任务栏后面，
        // 会反过来盖住任务栏（r0.57 实测：原来 target=win_h-3 会露出图标压住任务栏）。
        let hide_off = hide_offset(self.win_h, self.work.3, self.screen_bottom);
        let target_off = if want_hidden { hide_off } else { 0.0 };
        if (self.hidden_off - target_off).abs() > 0.5 {
            self.hidden_off += (target_off - self.hidden_off) * 0.25;
            animating = true;
            self.dirty = true;
        } else {
            self.hidden_off = target_off;
        }
        if animating {
            fast = true;
        }
        let ny = self.work.3 - self.win_h + self.hidden_off.round() as i32;
        if ny != self.cur_y {
            self.cur_y = ny;
            unsafe {
                SetWindowPos(self.hwnd, HWND_TOPMOST, self.win_x, self.cur_y, 0, 0,
                             SWP_NOSIZE | SWP_NOACTIVATE);
            }
            self.dirty = true;
        }
        if self.dirty {
            self.render();
            self.dirty = false;
        }
        fast || animating
    }

    fn on_lbutton_down(&mut self, x: i32, y: i32) {
        if let Some(i) = self.icon_rects.iter().position(|r| point_in_rect(x, y, *r)) {
            self.mouse_down = true;
            self.drag_idx = Some(i);
            self.drag_start_x = x;
            self.dragging = false;
            unsafe { SetCapture(self.hwnd); }
        }
    }

    fn on_mouse_move(&mut self, x: i32, _y: i32) {
        if !self.mouse_down || self.drag_idx.is_none() {
            return;
        }
        if !self.dragging && (x - self.drag_start_x).abs() > 6 {
            self.dragging = true;
        }
        if self.dragging {
            let n = self.items.len();
            let target = slot_at(x, n, self.margin_x, self.pad_x, self.base, self.gap);
            if let Some(from) = self.drag_idx {
                if target != from && from < n && target < n {
                    self.items = move_item(&self.items, from, target);
                    self.drag_idx = Some(target);
                    self.dirty = true;
                }
            }
        }
    }

    fn on_lbutton_up(&mut self) {
        if !self.mouse_down {
            return;
        }
        unsafe { ReleaseCapture(); }
        self.mouse_down = false;
        let was_dragging = self.dragging;
        self.dragging = false;
        if was_dragging {
            let ids: Vec<String> = self.items.iter().map(|i| i.id.clone()).collect();
            if let Err(e) = crate::config_store::reorder_apps(&ids) {
                eprintln!("[rust/dock] 保存顺序失败，恢复原顺序: {}", e);
                let (settings, items) = read_config();
                self.apply(settings, items);
            }
            self.drag_idx = None;
            self.dirty = true;
            return;
        }
        if let Some(i) = self.drag_idx.take() {
            if let Some(item) = self.items.get(i) {
                let id = item.id.clone();
                thread::spawn(move || {
                    let _ = crate::launcher::launch_by_id(&id);
                });
            }
        }
        self.dirty = true;
    }

    fn destroy(&mut self) {
        unsafe {
            if self.dib != 0 {
                if self.mem_dc != 0 && self.old_bmp != 0 {
                    SelectObject(self.mem_dc, self.old_bmp);
                }
                DeleteObject(self.dib as HGDIOBJ);
                self.dib = 0;
            }
            if self.mem_dc != 0 {
                DeleteDC(self.mem_dc);
                self.mem_dc = 0;
            }
            if self.hwnd != 0 {
                DestroyWindow(self.hwnd);
                self.hwnd = 0;
            }
        }
    }
}

impl Drop for Dock {
    fn drop(&mut self) {
        self.destroy();
    }
}

unsafe fn create_dock_window(x: i32, y: i32, w: i32, h: i32) -> Result<HWND, String> {
    let hinst = GetModuleHandleW(std::ptr::null());
    let class = wide(CLASS_NAME);
    let mut wc: WNDCLASSEXW = std::mem::zeroed();
    wc.cbSize = std::mem::size_of::<WNDCLASSEXW>() as u32;
    wc.lpfnWndProc = Some(wndproc);
    wc.hInstance = hinst;
    wc.lpszClassName = class.as_ptr();
    RegisterClassExW(&wc); // 已注册会返回 0，忽略
    let title = wide("AgentDash Dock");
    let ex = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE;
    let hwnd = CreateWindowExW(ex, class.as_ptr(), title.as_ptr(), WS_POPUP,
                               x, y, w, h, 0, 0, hinst, std::ptr::null());
    if hwnd == 0 {
        return Err("CreateWindowExW 失败".into());
    }
    ShowWindow(hwnd, SW_SHOWNOACTIVATE);
    Ok(hwnd)
}

fn lparam_xy(lparam: LPARAM) -> (i32, i32) {
    let x = (lparam & 0xFFFF) as u16 as i16 as i32;
    let y = ((lparam >> 16) & 0xFFFF) as u16 as i16 as i32;
    (x, y)
}

/// 在 wndproc 里安全地操作 Dock。
/// 注意：ReleaseCapture/SetCapture 会同步回调 WM_CAPTURECHANGED，形成窗口过程重入；
/// 此时 RefCell 仍处于可变借用中，`borrow_mut` 会 panic，而 extern "system" 里 panic
/// 会直接 abort 整个服务进程（r0.57 实测踩坑）。这里统一用 `try_borrow_mut`，重入时跳过。
fn with_dock(f: impl FnOnce(&mut Dock)) {
    DOCK.with(|c| {
        if let Ok(mut b) = c.try_borrow_mut() {
            if let Some(d) = b.as_mut() {
                f(d);
            }
        }
    });
}

unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, _wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    match msg {
        WM_MOUSEACTIVATE => MA_NOACTIVATE as LRESULT,
        WM_LBUTTONDOWN => {
            let (x, y) = lparam_xy(lparam);
            with_dock(|d| d.on_lbutton_down(x, y));
            0
        }
        WM_MOUSEMOVE => {
            let (x, y) = lparam_xy(lparam);
            with_dock(|d| d.on_mouse_move(x, y));
            0
        }
        WM_LBUTTONUP => {
            with_dock(|d| d.on_lbutton_up());
            0
        }
        WM_CAPTURECHANGED => {
            with_dock(|d| {
                d.mouse_down = false;
                d.dragging = false;
                d.drag_idx = None;
            });
            0
        }
        WM_DESTROY => 0,
        _ => DefWindowProcW(hwnd, msg, _wparam, lparam),
    }
}

thread_local! {
    static DOCK: RefCell<Option<Dock>> = RefCell::new(None);
}

fn run_loop() -> Result<(), String> {
    let mut last_check = Instant::now() - Duration::from_secs(10);
    let mut last_sig = String::new();
    let mut last_settings: Option<DockSettings> = None;
    loop {
        // 1) 消息泵
        unsafe {
            let mut msg: MSG = std::mem::zeroed();
            while PeekMessageW(&mut msg, 0, 0, 0, PM_REMOVE) != 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        // 2) 配置刷新（API 通知立即；否则 400ms 轮询一次）
        let force = REFRESH.swap(false, Ordering::SeqCst);
        if force || last_check.elapsed() > Duration::from_millis(400) {
            last_check = Instant::now();
            let (settings, items) = read_config();
            let sig = items_sig(&items);
            let changed = last_settings.as_ref() != Some(&settings) || sig != last_sig;
            if changed {
                last_settings = Some(settings.clone());
                last_sig = sig;
                let enabled = settings.enabled;
                if !enabled {
                    DOCK.with(|c| {
                        // 先取出来再 drop，避免在 RefCell 借用中析构窗口
                        let old = c.borrow_mut().take();
                        drop(old);
                    });
                } else {
                    let exists = DOCK.with(|c| c.borrow().is_some());
                    if !exists {
                        match Dock::new(settings, items) {
                            Ok(d) => DOCK.with(|c| { *c.borrow_mut() = Some(d); }),
                            Err(e) => eprintln!("[rust/dock] 创建失败: {}", e),
                        }
                    } else {
                        DOCK.with(|c| {
                            if let Some(d) = c.borrow_mut().as_mut() {
                                d.apply(settings, items);
                            }
                        });
                    }
                }
            }
        }
        // 3) 动画/渲染节拍
        let active = DOCK.with(|c| {
            if let Some(d) = c.borrow_mut().as_mut() {
                d.tick()
            } else {
                false
            }
        });
        thread::sleep(Duration::from_millis(if active { 16 } else { 30 }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hover_scales_center_and_neighbors() {
        let s = hover_scales(Some(2), 5, 1.4);
        assert!((s[2] - 1.4).abs() < 1e-9);
        assert!((s[1] - 1.2).abs() < 1e-9);
        assert!((s[3] - 1.2).abs() < 1e-9);
        assert!((s[0] - 1.0).abs() < 1e-9);
        assert!((s[4] - 1.0).abs() < 1e-9);
        // 关闭放大 / 无悬停
        assert_eq!(hover_scales(Some(0), 3, 1.0), vec![1.0, 1.0, 1.0]);
        assert_eq!(hover_scales(None, 3, 1.4), vec![1.0, 1.0, 1.0]);
    }

    #[test]
    fn move_item_reorders_correctly() {
        let v = vec!["a", "b", "c", "d"];
        assert_eq!(move_item(&v, 0, 2), vec!["b", "c", "a", "d"]);
        assert_eq!(move_item(&v, 3, 1), vec!["a", "d", "b", "c"]);
        assert_eq!(move_item(&v, 1, 1), vec!["a", "b", "c", "d"]);
        assert_eq!(move_item(&v, 9, 0), vec!["a", "b", "c", "d"]);
    }

    #[test]
    fn dock_geometry_centers_at_bottom_of_workarea() {
        // 工作区 0,0,1920,1040；5 个图标，base=56 gap=10 pad=14/9 mag=1.4
        let (x, y, w, h) = dock_geometry((0, 0, 1920, 1040), 5, 56, 10, 14, 9, 1.4);
        assert_eq!(x, (1920 - w) / 2);
        assert_eq!(y + h, 1040);
        // 宽度包含内容 + 两侧放大溢出边距
        assert!(w > 5 * 56 + 4 * 10);
        // 0 个图标也不崩
        let (_, _, w0, h0) = dock_geometry((0, 0, 1920, 1040), 0, 56, 10, 14, 9, 1.0);
        assert!(w0 > 0 && h0 > 0);
    }

    #[test]
    fn slot_at_maps_cursor_to_nearest_icon() {
        // margin_x=20 pad_x=14 base=56 gap=10 → 第一槽中心 20+14+28=62
        assert_eq!(slot_at(62, 3, 20, 14, 56, 10), 0);
        assert_eq!(slot_at(62 + 66, 3, 20, 14, 56, 10), 1);
        assert_eq!(slot_at(62 + 132, 3, 20, 14, 56, 10), 2);
        assert_eq!(slot_at(-999, 3, 20, 14, 56, 10), 0);
        assert_eq!(slot_at(99999, 3, 20, 14, 56, 10), 2);
    }

    #[test]
    fn hide_offset_moves_window_below_taskbar() {
        // 工作区底 1394、屏幕底 1440（任务栏 46）、窗口高 98 → 下滑 144，顶边 = 1440
        let off = hide_offset(98, 1394, 1440);
        assert_eq!((1394 - 98) as f64 + off, 1440.0);
        // 任务栏自动隐藏时工作区=屏幕，仍整块滑出屏幕
        let off2 = hide_offset(98, 1440, 1440);
        assert_eq!((1440 - 98) as f64 + off2, 1440.0);
    }

    #[test]
    fn round_rect_coverage_inside_outside() {
        assert!(round_rect_cov(10.0, 10.0, 0.0, 0.0, 20.0, 20.0, 5.0) > 0.9);
        assert_eq!(round_rect_cov(-1.0, -1.0, 0.0, 0.0, 20.0, 20.0, 5.0), 0.0);
        // 圆角外侧（角点）应被裁掉
        assert!(round_rect_cov(0.5, 0.5, 0.0, 0.0, 20.0, 20.0, 5.0) < 0.5);
    }
}
