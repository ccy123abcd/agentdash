//! r0.03：音视频桥服务（并行验证端口，默认关闭）。
//!
//! 只做「收流 + 状态 + 最新帧/PCM 留存」，虚拟声卡渲染留到后续阶段。
//! 绝不碰 Python 版 8868/8869：默认端口 18868/18869，且必须显式
//! `AGENTDASH_RUST_BRIDGE=1` 才启动。token 运行时从 dashboard/apps.json 读，
//! 不写进二进制（红线）。协议完全走现有 APK：`bridge::authenticate` +
//! `bridge::read_packet`（4 字节大端长度），麦克风多一层 20 字节 AGENTMIC 头。
use std::env;
use std::io::Read;
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use crate::{bridge, config};

const CAM_MAX_FRAME: usize = 4 * 1024 * 1024;   // 对齐 cam_bridge.py
const PCM_MAX_CHUNK: usize = 512 * 1024;        // 对齐 mic_bridge.py
const PCM_KEEP_BYTES: usize = 48000 * 2 * 10;   // 最近 10 秒 16bit 单声道

fn now_secs() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

fn peer_ip(s: &TcpStream) -> String {
    s.peer_addr().map(|a| a.ip().to_string()).unwrap_or_default()
}

fn prune(recent: &mut Vec<(Instant, usize)>) {
    let cut = Instant::now() - Duration::from_secs(3);
    recent.retain(|(t, _)| *t >= cut);
}

fn rate_kbps(recent: &[(Instant, usize)]) -> (f64, f64) {
    if recent.len() < 2 {
        return (0.0, 0.0);
    }
    let span = (recent.last().unwrap().0 - recent.first().unwrap().0)
        .as_secs_f64().max(0.2);
    let bytes: usize = recent.iter().map(|(_, n)| *n).sum();
    let fps = ((recent.len() - 1) as f64 / span * 10.0).round() / 10.0;
    let kbps = (bytes as f64 / span / 1024.0).round();
    (fps, kbps)
}

// ---------------------------------------------------------------- 摄像头状态

struct CamInner {
    on: bool,
    client: String,
    frames: u64,
    // r0.06：MJPEG 流靠 seq 判断「是不是新帧」，跨连接单调递增，不能按连接清零。
    seq: u64,
    since: u64,
    w: u32,
    h: u32,
    fps: f64,
    kbps: f64,
    error: String,
    latest: Option<Vec<u8>>,
    recent: Vec<(Instant, usize)>,
}

pub struct CamState {
    inner: Mutex<CamInner>,
}

impl Default for CamState {
    fn default() -> Self {
        Self {
            inner: Mutex::new(CamInner {
                on: false, client: String::new(), frames: 0, seq: 0, since: 0,
                w: 0, h: 0, fps: 0.0, kbps: 0.0, error: String::new(),
                latest: None, recent: Vec::new(),
            }),
        }
    }
}

impl CamState {
    fn begin(&self, ip: String) {
        let mut g = self.inner.lock().unwrap();
        g.on = true;
        g.client = ip;
        g.frames = 0;
        g.since = now_secs();
        g.w = 0;
        g.h = 0;
        g.fps = 0.0;
        g.kbps = 0.0;
        g.error.clear();
        g.latest = None;
        g.recent.clear();
    }

    fn push(&self, frame: Vec<u8>) {
        let mut g = self.inner.lock().unwrap();
        let (w, h) = jpeg_size(&frame);
        if w > 0 && h > 0 {
            g.w = w;
            g.h = h;
        }
        let n = frame.len();
        g.frames += 1;
        g.seq += 1;
        g.latest = Some(frame);
        g.recent.push((Instant::now(), n));
        prune(&mut g.recent);
        let (fps, kbps) = rate_kbps(&g.recent);
        g.fps = fps;
        g.kbps = kbps;
    }

    fn fail(&self, msg: &str) {
        let mut g = self.inner.lock().unwrap();
        g.error = msg.to_string();
    }

    fn end_if(&self, ip: &str) {
        let mut g = self.inner.lock().unwrap();
        if g.client == ip {
            g.on = false;
            g.client.clear();
            if g.error != "pro_not_allowed" {
                g.error = "peer_closed".into();
            }
        }
    }

    fn end_pro_if(&self, ip: &str) {
        let mut g = self.inner.lock().unwrap();
        if g.client == ip {
            g.on = false;
            g.client.clear();
            g.error = "pro_not_allowed".into();
        }
    }

    pub fn latest(&self) -> Option<Vec<u8>> {
        self.inner.lock().unwrap().latest.clone()
    }

    /// r0.06：MJPEG 流用 seq 去重，同一帧只推一次；跨连接单调，不会漏新帧。
    pub fn latest_with_seq(&self) -> (u64, Option<Vec<u8>>) {
        let g = self.inner.lock().unwrap();
        (g.seq, g.latest.clone())
    }

    pub fn status_json(&self) -> String {
        let g = self.inner.lock().unwrap();
        format!(
            "{{\"on\":{},\"client\":{},\"link\":{},\"frames\":{},\"since\":{},\"w\":{},\"h\":{},\"fps\":{},\"kbps\":{},\"error\":{}}}",
            g.on, crate::json::escape(&g.client),
            crate::json::escape(crate::netinfo::link_of(&g.client)),
            g.frames, g.since, g.w, g.h,
            g.fps, g.kbps, crate::json::escape(&g.error))
    }

    pub fn health(&self) -> (bool, String, f64) {
        let g = self.inner.lock().unwrap();
        (g.on, g.client.clone(), g.fps)
    }
}

/// 从 JPEG SOF 段读宽高（照搬 cam_bridge.py::_jpeg_size，零依赖）。
pub fn jpeg_size(jpeg: &[u8]) -> (u32, u32) {
    let n = jpeg.len();
    let mut i = 2usize;
    while i + 9 < n {
        if jpeg[i] != 0xFF {
            i += 1;
            continue;
        }
        let m = jpeg[i + 1];
        if matches!(m, 0xC0 | 0xC1 | 0xC2 | 0xC3 | 0xC5 | 0xC6 | 0xC7
                     | 0xC9 | 0xCA | 0xCB | 0xCD | 0xCE | 0xCF) {
            let h = ((jpeg[i + 5] as u32) << 8) | jpeg[i + 6] as u32;
            let w = ((jpeg[i + 7] as u32) << 8) | jpeg[i + 8] as u32;
            return (w, h);
        }
        if m == 0xD8 || m == 0xD9 || (0xD0..=0xD7).contains(&m) {
            i += 2;
            continue;
        }
        if i + 3 >= n { break; }
        let seg = ((jpeg[i + 2] as usize) << 8) | jpeg[i + 3] as usize;
        i += 2 + seg;
    }
    (0, 0)
}

// ---- r0.63 Fix B：Pro 桥门控（不改配对/token 算法，只在握手成功后校验权益） ----
// 复查周期 2s（对齐 Python cam_bridge/mic_worker 的周期性 _lic_ok 收口并收紧延迟）。
// 复查线程通过 shutdown 本连接打断阻塞中的 read_packet，绝不截断半包后继续读（避免错位误杀正常连接）。
const PRO_CHECK_INTERVAL: Duration = Duration::from_secs(2);

struct CamGateGuard {
    stop: Arc<AtomicBool>,
    handle: Option<thread::JoinHandle<()>>,
}

impl Drop for CamGateGuard {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() { let _ = h.join(); }
    }
}

fn spawn_cam_pro_guard(stream: &TcpStream, ip: &str, state: &Arc<CamState>) -> Option<CamGateGuard> {
    let watch_stream = match stream.try_clone() {
        Ok(s) => s,
        Err(_) => return None,
    };
    let stop = Arc::new(AtomicBool::new(false));
    let stop_w = stop.clone();
    let ip_w = ip.to_string();
    let st_w = state.clone();
    let handle = thread::spawn(move || {
        let mut last = Instant::now();
        loop {
            if stop_w.load(Ordering::Relaxed) { break; }
            if last.elapsed() >= PRO_CHECK_INTERVAL {
                last = Instant::now();
                if !crate::license::pro_allowed() {
                    st_w.end_pro_if(&ip_w);
                    let _ = watch_stream.shutdown(std::net::Shutdown::Both);
                    eprintln!("[rust/cam] {} Pro 已到期/不可用，断开已建立推流", ip_w);
                    break;
                }
            }
            thread::sleep(Duration::from_millis(200));
        }
    });
    Some(CamGateGuard { stop, handle: Some(handle) })
}

fn cam_conn(mut stream: TcpStream, token: String, state: Arc<CamState>) {
    let ip = peer_ip(&stream);
    let hs = match bridge::authenticate(&mut stream, &token, crate::pair_auth::window_open()) {
        Ok(v) => v,
        Err(e) => {
            let _ = stream.shutdown(std::net::Shutdown::Both);
            eprintln!("[rust/cam] {} 握手失败: {}", ip, e);
            return;
        }
    };
    if hs.legacy {
        // authenticate 已经确认配对窗口开着才返回 legacy；窗口外根本走不到这里。
        println!("[rust/cam] {} 老 APK 在配对窗口内放行，首帧未丢", ip);
    }
    if !crate::license::pro_allowed() {
        eprintln!("[rust/cam] {} Pro 不可用（试用到期或未激活），拒绝摄像头推流", ip);
        let _ = stream.shutdown(std::net::Shutdown::Both);
        return;
    }
    state.begin(ip.clone());
    let _guard = spawn_cam_pro_guard(&stream, &ip, &state);
    loop {
        match bridge::read_packet(&mut stream, CAM_MAX_FRAME) {
            Ok(frame) => state.push(frame),
            Err(e) => {
                state.fail(&e.to_string());
                break;
            }
        }
    }
    drop(_guard);
    state.end_if(&ip);
}

// ---------------------------------------------------------------- 麦克风状态

struct MicInner {
    on: bool,
    client: String,
    device: String,
    rate: u32,
    ch: u8,
    bits: u16,
    frame_ms: u32,
    frames: u64,
    since: u64,
    level: f64,
    kbps: f64,
    error: String,
    sink: String,
    sink_ok: bool,
    sink_frames: u64,
    last_pcm: Vec<u8>,
    recent: Vec<(Instant, usize)>,
}

pub struct MicState {
    inner: Mutex<MicInner>,
}

impl Default for MicState {
    fn default() -> Self {
        Self {
            inner: Mutex::new(MicInner {
                on: false, client: String::new(), device: String::new(),
                rate: 0, ch: 0, bits: 0, frame_ms: 0, frames: 0, since: 0,
                level: 0.0, kbps: 0.0, error: String::new(),
                sink: "rust_capture_only".into(), sink_ok: false, sink_frames: 0,
                last_pcm: Vec::new(), recent: Vec::new(),
            }),
        }
    }
}

impl MicState {
    fn begin(&self, ip: String, rate: u32, ch: u8, bits: u16, frame_ms: u32) {
        let rate = if rate == 0 { 48000 } else { rate };
        // 只有显式开桥时才动声卡；单测直接调 mic_conn 不会抢用户的 VB-CABLE。
        let sink_off = std::env::var("AGENTDASH_RUST_SINK").ok().as_deref() == Some("off");
        let (sink, sink_ok, sink_err) = if !sink_off
            && std::env::var("AGENTDASH_RUST_BRIDGE").ok().as_deref() == Some("1") {
            match crate::audio_sink::start(rate) {
                Ok(name) => (name, true, String::new()),
                Err(e) => ("rust_capture_only".to_string(), false, e),
            }
        } else {
            ("rust_capture_only".to_string(), false, "bridge_disabled".to_string())
        };
        let mut g = self.inner.lock().unwrap();
        g.on = true;
        g.client = ip;
        g.rate = rate;
        g.ch = ch;
        g.bits = if bits == 0 { 16 } else { bits };
        g.frame_ms = frame_ms;
        g.device = format!("手机麦克风 {}Hz/{}bit", g.rate, g.bits);
        g.frames = 0;
        g.since = now_secs();
        g.level = 0.0;
        g.kbps = 0.0;
        g.sink = sink;
        g.sink_ok = sink_ok;
        g.sink_frames = crate::audio_sink::frames_pushed();
        g.error = if sink_ok { String::new() } else { sink_err };
        g.last_pcm.clear();
        g.recent.clear();
    }

    fn push_pcm(&self, pcm: &[u8]) {
        crate::audio_sink::push_pcm(pcm);
        let sink_frames = crate::audio_sink::frames_pushed();
        let mut g = self.inner.lock().unwrap();
        g.sink_frames = sink_frames;
        let n = pcm.len();
        g.frames += 1;
        // 16bit PCM 的 RMS（够看板点亮，不冒充专业电平表）。
        let mut sum = 0f64;
        let mut count = 0usize;
        let mut i = 0usize;
        while i + 1 < n {
            let v = i16::from_le_bytes([pcm[i], pcm[i + 1]]) as f64;
            sum += v * v;
            count += 1;
            i += 2;
        }
        if count > 0 {
            g.level = ((sum / count as f64).sqrt() / 32768.0 * 1000.0).round() / 1000.0;
        }
        g.last_pcm.extend_from_slice(pcm);
        if g.last_pcm.len() > PCM_KEEP_BYTES {
            let drain = g.last_pcm.len() - PCM_KEEP_BYTES;
            g.last_pcm.drain(..drain);
        }
        g.recent.push((Instant::now(), n));
        prune(&mut g.recent);
        let (_, kbps) = rate_kbps(&g.recent);
        g.kbps = kbps;
    }

    fn fail(&self, msg: &str) {
        let mut g = self.inner.lock().unwrap();
        g.error = msg.to_string();
    }

    fn end_if(&self, ip: &str) {
        let mut g = self.inner.lock().unwrap();
        if g.client == ip {
            g.on = false;
            g.client.clear();
            if g.error != "pro_not_allowed" {
                g.error = "peer_closed".into();
            }
        }
    }

    fn end_pro_if(&self, ip: &str) {
        let mut g = self.inner.lock().unwrap();
        if g.client == ip {
            g.on = false;
            g.client.clear();
            g.error = "pro_not_allowed".into();
        }
    }

    pub fn status_json(&self) -> String {
        let st = crate::audio_sink::stats();
        let g = self.inner.lock().unwrap();
        format!(
            "{{\"on\":{},\"client\":{},\"link\":{},\"device\":{},\"rate\":{},\"ch\":{},\"bits\":{},\"frame_ms\":{},\"frames\":{},\"since\":{},\"level\":{},\"kbps\":{},\"sink\":{},\"sink_ok\":{},\"sink_frames\":{},\"qms\":{},\"under\":{},\"drop\":{},\"drift\":{:.4},\"error\":{}}}",
            g.on, crate::json::escape(&g.client),
            crate::json::escape(crate::netinfo::link_of(&g.client)),
            crate::json::escape(&g.device),
            g.rate, g.ch, g.bits, g.frame_ms, g.frames, g.since,
            g.level, g.kbps, crate::json::escape(&g.sink), g.sink_ok,
            g.sink_frames, st.queue_ms, st.underruns, st.dropped_frames, st.drift,
            crate::json::escape(&g.error))
    }

    /// r0.18：最近 10 秒 PCM 的只读快照，供 /api/mic/sample.wav 导出。
    pub fn recent_pcm(&self) -> (Vec<u8>, u32, u16, u16) {
        let g = self.inner.lock().unwrap();
        (g.last_pcm.clone(), g.rate.max(1), g.ch.max(1) as u16, if g.bits == 0 { 16 } else { g.bits })
    }

    #[allow(dead_code)]
    pub fn health(&self) -> (bool, String, f64, String, bool) {
        let g = self.inner.lock().unwrap();
        (g.on, g.device.clone(), g.level, g.sink.clone(), g.sink_ok)
    }

    /// r0.17：当前推流手机 IP（hwdata ping 目标用；空串表示没有）。
    pub fn client_ip(&self) -> String {
        let g = self.inner.lock().unwrap();
        g.client.clone()
    }
}

struct MicGateGuard {
    stop: Arc<AtomicBool>,
    handle: Option<thread::JoinHandle<()>>,
}

impl Drop for MicGateGuard {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() { let _ = h.join(); }
    }
}

fn spawn_mic_pro_guard(stream: &TcpStream, ip: &str, state: &Arc<MicState>) -> Option<MicGateGuard> {
    let watch_stream = match stream.try_clone() {
        Ok(s) => s,
        Err(_) => return None,
    };
    let stop = Arc::new(AtomicBool::new(false));
    let stop_w = stop.clone();
    let ip_w = ip.to_string();
    let st_w = state.clone();
    let handle = thread::spawn(move || {
        let mut last = Instant::now();
        loop {
            if stop_w.load(Ordering::Relaxed) { break; }
            if last.elapsed() >= PRO_CHECK_INTERVAL {
                last = Instant::now();
                if !crate::license::pro_allowed() {
                    st_w.end_pro_if(&ip_w);
                    let _ = watch_stream.shutdown(std::net::Shutdown::Both);
                    eprintln!("[rust/mic] {} Pro 已到期/不可用，断开已建立推流", ip_w);
                    break;
                }
            }
            thread::sleep(Duration::from_millis(200));
        }
    });
    Some(MicGateGuard { stop, handle: Some(handle) })
}

fn mic_conn(mut stream: TcpStream, token: String, state: Arc<MicState>) {
    let ip = peer_ip(&stream);
    let hs = match bridge::authenticate(&mut stream, &token, crate::pair_auth::window_open()) {
        Ok(v) => v,
        Err(e) => {
            let _ = stream.shutdown(std::net::Shutdown::Both);
            eprintln!("[rust/mic] {} 握手失败: {}", ip, e);
            return;
        }
    };
    if hs.legacy {
        println!("[rust/mic] {} 老 APK 在配对窗口内放行，20 字节头未丢", ip);
    }
    if !crate::license::pro_allowed() {
        eprintln!("[rust/mic] {} Pro 不可用（试用到期或未激活），拒绝麦克风推流", ip);
        let _ = stream.shutdown(std::net::Shutdown::Both);
        return;
    }
    let mut head = [0u8; 20];
    if let Err(e) = stream.read_exact(&mut head) {
        state.fail("mic header short");
        eprintln!("[rust/mic] {} 头部读取失败: {}", ip, e);
        return;
    }
    let (rate, ch, bits, frame_ms) = match bridge::parse_mic_header(&head) {
        Ok(v) => v,
        Err(e) => {
            state.fail(&e.to_string());
            return;
        }
    };
    if !crate::license::pro_allowed() {
        eprintln!("[rust/mic] {} 读取头部后 Pro 已不可用，拒绝推流", ip);
        let _ = stream.shutdown(std::net::Shutdown::Both);
        return;
    }
    state.begin(ip.clone(), rate, ch, bits, frame_ms);
    let _guard = spawn_mic_pro_guard(&stream, &ip, &state);
    loop {
        match bridge::read_packet(&mut stream, PCM_MAX_CHUNK) {
            Ok(pcm) => state.push_pcm(&pcm),
            Err(e) => {
                state.fail(&e.to_string());
                break;
            }
        }
    }
    drop(_guard);
    state.end_if(&ip);
}

// ---------------------------------------------------------------- 全局状态与启动

static CAM: OnceLock<Arc<CamState>> = OnceLock::new();
static MIC: OnceLock<Arc<MicState>> = OnceLock::new();

pub fn cam_state() -> Arc<CamState> {
    CAM.get_or_init(|| Arc::new(CamState::default())).clone()
}
pub fn mic_state() -> Arc<MicState> {
    MIC.get_or_init(|| Arc::new(MicState::default())).clone()
}

pub fn cam_status_json() -> String { cam_state().status_json() }
pub fn mic_status_json() -> String { mic_state().status_json() }

/// 只有显式 `AGENTDASH_RUST_BRIDGE=1` 才起桥，默认不动 Python 的 8868/8869。
pub fn maybe_start() {
    if env::var("AGENTDASH_RUST_BRIDGE").ok().as_deref() != Some("1") {
        return;
    }
    let token = config::token();
    let cam_port = config::cam_port();
    let mic_port = config::mic_port();

    let cam = cam_state();
    let cam_token = token.clone();
    let t = thread::Builder::new().name("rust-cam-bridge".into()).spawn(move || {
        match TcpListener::bind(("0.0.0.0", cam_port)) {
            Ok(listener) => {
                println!("[rust] cam 桥监听 0.0.0.0:{}", cam_port);
                for stream in listener.incoming() {
                    match stream {
                        Ok(s) => {
                            let st = cam.clone();
                            let tk = cam_token.clone();
                            thread::spawn(move || cam_conn(s, tk, st));
                        }
                        Err(e) => eprintln!("[rust/cam] accept 失败: {}", e),
                    }
                }
            }
            Err(e) => eprintln!("[rust/cam] 绑定 {} 失败: {}", cam_port, e),
        }
    });
    if let Err(e) = t { eprintln!("[rust/cam] 线程启动失败: {}", e); }

    let mic = mic_state();
    let t = thread::Builder::new().name("rust-mic-bridge".into()).spawn(move || {
        match TcpListener::bind(("0.0.0.0", mic_port)) {
            Ok(listener) => {
                println!("[rust] mic 桥监听 0.0.0.0:{}", mic_port);
                for stream in listener.incoming() {
                    match stream {
                        Ok(s) => {
                            let st = mic.clone();
                            let tk = token.clone();
                            thread::spawn(move || mic_conn(s, tk, st));
                        }
                        Err(e) => eprintln!("[rust/mic] accept 失败: {}", e),
                    }
                }
            }
            Err(e) => eprintln!("[rust/mic] 绑定 {} 失败: {}", mic_port, e),
        }
    });
    if let Err(e) = t { eprintln!("[rust/mic] 线程启动失败: {}", e); }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use std::net::TcpListener;

    fn fake_jpeg() -> Vec<u8> {
        let mut v = vec![0xFF, 0xD8, 0xFF, 0xC0];
        v.extend_from_slice(&[0, 17, 8]);      // 长度 + 精度
        v.extend_from_slice(&[0, 240]);        // h=240
        v.extend_from_slice(&[3, 32]);         // w=800
        v.push(1);
        v.extend_from_slice(&[0xFF, 0xD9]);
        v
    }

    #[test]
    fn jpeg_size_parses_sof() {
        assert_eq!(jpeg_size(&fake_jpeg()), (800, 240));
        assert_eq!(jpeg_size(b"not jpeg"), (0, 0));
    }

    #[test]
    fn pro_denied_status_not_overwritten_by_end_if() {
        let cs = CamState::default();
        cs.begin("127.0.0.1".into());
        cs.end_pro_if("127.0.0.1");
        cs.end_if("127.0.0.1");
        assert!(cs.status_json().contains("\"on\":false"));
        assert!(cs.status_json().contains("pro_not_allowed"));
        let ms = MicState::default();
        ms.begin("127.0.0.1".into(), 48000, 1, 16, 20);
        ms.end_pro_if("127.0.0.1");
        ms.end_if("127.0.0.1");
        assert!(ms.status_json().contains("pro_not_allowed"));
    }

    #[test]
    fn cam_seq_monotonic_across_connections() {
        // MJPEG 流跨手机重连不能把 seq 清零，否则已连上的 OBS 会漏掉新帧。
        let state = CamState::default();
        state.begin("ip-1".into());
        state.push(fake_jpeg());
        let (first, _) = state.latest_with_seq();
        state.end_if("ip-1");
        state.begin("ip-2".into());
        state.push(fake_jpeg());
        let (second, _) = state.latest_with_seq();
        assert!(second > first, "{} -> {}", first, second);
    }

    #[test]
    fn cam_conn_accepts_apk_protocol() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let state = cam_state();
        let st = state.clone();
        let server = thread::spawn(move || {
            let (s, _) = listener.accept().unwrap();
            cam_conn(s, "tok".into(), st);
        });
        let mut client = TcpStream::connect(addr).unwrap();
        client.write_all(b"AGENTAUTH tok\n").unwrap();
        bridge::write_packet(&mut client, &fake_jpeg()).unwrap();
        for _ in 0..50 {
            if state.status_json().contains("\"frames\":1") { break; }
            thread::sleep(Duration::from_millis(20));
        }
        assert!(state.status_json().contains("\"frames\":1"));
        assert!(state.status_json().contains("\"w\":800"));
        assert_eq!(state.latest().unwrap(), fake_jpeg());
        drop(client);
        server.join().unwrap();
    }

    #[test]
    fn mic_conn_accepts_apk_protocol() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let state = mic_state();
        let st = state.clone();
        let server = thread::spawn(move || {
            let (s, _) = listener.accept().unwrap();
            mic_conn(s, "tok".into(), st);
        });
        let mut head = Vec::new();
        head.extend_from_slice(bridge::MIC_HEADER_MAGIC);
        head.extend_from_slice(&48000u32.to_be_bytes());
        head.push(0);
        head.push(1);
        head.extend_from_slice(&16u16.to_be_bytes());
        head.extend_from_slice(&20u32.to_be_bytes());
        let mut pcm = Vec::new();
        for _ in 0..160 {
            pcm.extend_from_slice(&1000i16.to_le_bytes());
        }
        let mut client = TcpStream::connect(addr).unwrap();
        client.write_all(b"AGENTAUTH tok\n").unwrap();
        client.write_all(&head).unwrap();
        bridge::write_packet(&mut client, &pcm).unwrap();
        for _ in 0..50 {
            if state.status_json().contains("\"frames\":1") { break; }
            thread::sleep(Duration::from_millis(20));
        }
        let s = state.status_json();
        assert!(s.contains("\"frames\":1"), "{}", s);
        assert!(s.contains("48000Hz/16bit"), "{}", s);
        assert!(s.contains("\"level\":0.03"), "{}", s);
        drop(client);
        server.join().unwrap();
    }
}
