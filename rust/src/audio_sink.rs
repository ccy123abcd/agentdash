//! r0.05：把手机 PCM 渲染进 VB-CABLE（WASAPI，cpal）。
//!
//! 不做自研虚拟声卡驱动（签名周期以月计），沿用现版 VB-CABLE 路线；
//! 只负责把 16bit 单声道 PCM 送进 "CABLE In" / "VB-Audio Virtual Cable" 输出端点。
//! 设备找不到 / 采样率不支持时 fail-soft：mic 收流继续，sink_ok 保持 false。
//!
//! cpal 0.15 的 WASAPI Stream 既不是 Send 也不是 Sync，所以设备枚举/建流/播放
//! 全部放在一条专用线程里，主线程只通过 mpsc 发 Start 命令；Stream 存在该线程
//! 的局部变量里，活到进程退出。
//!
//! r0.28：修「录音最后一段被吃掉」。手机时钟比电脑声卡快约 0.5%，
//! 旧实现只有 100ms 预缓冲 + 2 秒上限、没有任何水位控制/漂移补偿，
//! 队列会一路涨到 2 秒并在上限处长期停住 → 所有录音 App 停止录音时
//! 最近约 2 秒的话都还没渲染出来，听感就是「最后几个字听不到」。
//! 现在对齐 Python mic_bridge 的成熟做法：
//!   1. 预缓冲 8 帧（20ms/帧 = 160ms），达到后才开始出声；
//!   2. 队列上限 18 帧（360ms），超过就按整帧丢最旧、回到 8 帧水位；
//!   3. 用水位闭环微调线性插值重采样比例（0.97~1.03），抵消手机/声卡时钟漂移；
//!   4. 新连接进来时清空队列、重置预缓冲与漂移状态，不播放上一次的残留音频。
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, Stream};
use std::collections::VecDeque;
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, OnceLock};
use std::thread;
use std::time::{Duration, Instant};

const HINTS: [&str; 4] = ["virtual cable", "vb-audio", "cable input", "cable in"];
const PREFILL_FRAMES: usize = 8;        // 8 × 20ms = 160ms 预缓冲
const TARGET_FRAMES: usize = 8;         // 水位回落到 160ms
const MAX_FRAMES: usize = 18;           // 上限 360ms，超了丢最旧帧

static QUEUE: OnceLock<Arc<Mutex<SinkBuffer>>> = OnceLock::new();
static CONTROL: OnceLock<Mutex<Option<mpsc::Sender<Cmd>>>> = OnceLock::new();
static STARTED_RATE: AtomicU32 = AtomicU32::new(0);
static SINK_FRAMES: AtomicU64 = AtomicU64::new(0);

/// gate 可回读：已经推进渲染队列的 PCM 包数（兼容旧字段 sink_frames）。
pub fn frames_pushed() -> u64 { SINK_FRAMES.load(Ordering::Relaxed) }

struct SinkBuffer {
    q: VecDeque<i16>,
    rate: u32,
    frame_samples: usize,
    prefill: usize,
    target: usize,
    max: usize,
    primed: bool,
    underruns: u64,
    dropped_frames: u64,
    // 漂移补偿（对齐 Python mic_bridge._drift_resample / _drift_track）
    ratio: f64,
    pos: f64,
    hist: [f32; 2],
    lsum: f64,
    ln: u64,
    last_track: Option<Instant>,
}

impl SinkBuffer {
    fn new() -> Self {
        let mut b = Self {
            q: VecDeque::with_capacity(48000),
            rate: 48000,
            frame_samples: 960,
            prefill: 960 * PREFILL_FRAMES,
            target: 960 * TARGET_FRAMES,
            max: 960 * MAX_FRAMES,
            primed: false,
            underruns: 0,
            dropped_frames: 0,
            ratio: 1.0,
            pos: 0.0,
            hist: [0.0, 0.0],
            lsum: 0.0,
            ln: 0,
            last_track: None,
        };
        b.configure(48000);
        b
    }

    fn configure(&mut self, rate: u32) {
        self.rate = rate.max(1);
        self.frame_samples = ((self.rate as usize) / 50).max(1); // 20ms
        self.prefill = self.frame_samples * PREFILL_FRAMES;
        self.target = self.frame_samples * TARGET_FRAMES;
        self.max = self.frame_samples * MAX_FRAMES;
    }

    fn reset(&mut self) {
        self.q.clear();
        self.primed = false;
        self.underruns = 0;
        self.dropped_frames = 0;
        self.ratio = 1.0;
        self.pos = 0.0;
        self.hist = [0.0, 0.0];
        self.lsum = 0.0;
        self.ln = 0;
        self.last_track = None;
    }

    fn resample(&mut self, a: &[i16]) -> Vec<i16> {
        let n = a.len();
        if n == 0 {
            return Vec::new();
        }
        if n < 2 || (self.ratio - 1.0).abs() < 2e-4 {
            if n >= 2 {
                self.hist = [a[n - 2] as f32, a[n - 1] as f32];
            }
            self.pos = 0.0;
            return a.to_vec();
        }
        let mut src = Vec::with_capacity(n + 2);
        src.push(self.hist[0]);
        src.push(self.hist[1]);
        src.extend(a.iter().map(|&v| v as f32));
        let step = 1.0 / self.ratio;
        let n_out = (((n as f64 - 1.0 - self.pos) / step).floor() + 1.0) as i64;
        if n_out <= 0 {
            self.pos -= n as f64;
            self.hist = [a[n - 2] as f32, a[n - 1] as f32];
            return Vec::new();
        }
        let last = (src.len() - 1) as f64;
        let mut out = Vec::with_capacity(n_out as usize);
        let mut idx = self.pos;
        for _ in 0..n_out {
            let x = (idx + 2.0).clamp(0.0, last);
            let i0 = x.floor() as usize;
            let i1 = (i0 + 1).min(src.len() - 1);
            let frac = (x - i0 as f64) as f32;
            let v = src[i0] + (src[i1] - src[i0]) * frac;
            out.push(v.round().clamp(-32768.0, 32767.0) as i16);
            idx += step;
        }
        self.pos = idx - n as f64;
        self.hist = [a[n - 2] as f32, a[n - 1] as f32];
        out
    }

    fn track_drift(&mut self) {
        self.lsum += self.q.len() as f64 / self.frame_samples.max(1) as f64;
        self.ln += 1;
        let now = Instant::now();
        match self.last_track {
            None => {
                self.last_track = Some(now);
                return;
            }
            Some(t) if now.duration_since(t) < Duration::from_secs(5) || self.ln < 50 => return,
            _ => {}
        }
        let avg = self.lsum / self.ln as f64;
        self.lsum = 0.0;
        self.ln = 0;
        self.last_track = Some(now);
        let err = avg - TARGET_FRAMES as f64;
        if err.abs() < 3.0 {
            return;
        }
        let err = err.clamp(-10.0, 10.0);
        self.ratio *= 1.0 - 0.00025 * err;
        self.ratio = self.ratio.clamp(0.97, 1.03);
    }

    fn push_bytes(&mut self, bytes: &[u8]) {
        let mut raw = Vec::with_capacity(bytes.len() / 2);
        for chunk in bytes.chunks_exact(2) {
            raw.push(i16::from_le_bytes([chunk[0], chunk[1]]));
        }
        if raw.is_empty() {
            return;
        }
        let samples = self.resample(&raw);
        if samples.is_empty() {
            return;
        }
        // 水位控制：超过上限就按整帧丢最旧的，回到目标水位（对齐 Python _enqueue）。
        let frame = self.frame_samples.max(1);
        if self.q.len() + samples.len() > self.max {
            while self.q.len() > self.target {
                let n = frame.min(self.q.len());
                self.q.drain(..n);
                self.dropped_frames += 1;
            }
        }
        if self.q.len() + samples.len() > self.max {
            let excess = (self.q.len() + samples.len() - self.max).min(self.q.len());
            self.q.drain(..excess);
        }
        self.q.extend(samples.iter());
        self.track_drift();
    }

    fn pull(&mut self, data: &mut [i16], channels: usize) {
        let channels = channels.max(1);
        if !self.primed {
            if self.q.len() >= self.prefill {
                self.primed = true;
            } else {
                for s in data.iter_mut() { *s = 0; }
                return;
            }
        }
        let mut under = false;
        for frame in data.chunks_mut(channels) {
            let v = match self.q.pop_front() {
                Some(v) => v,
                None => { under = true; 0 }
            };
            for s in frame.iter_mut() { *s = v; }
        }
        if under {
            self.underruns += 1;
        }
    }
}

pub struct SinkStats {
    pub queue_ms: u32,
    pub underruns: u64,
    pub dropped_frames: u64,
    pub drift: f64,
}

pub fn stats() -> SinkStats {
    let g = queue();
    let b = g.lock().unwrap();
    SinkStats {
        queue_ms: (b.q.len() as u64 * 1000 / b.rate.max(1) as u64) as u32,
        underruns: b.underruns,
        dropped_frames: b.dropped_frames,
        drift: b.ratio,
    }
}

enum Cmd {
    Start(u32, mpsc::Sender<Result<String, String>>),
}

fn queue() -> Arc<Mutex<SinkBuffer>> {
    QUEUE.get_or_init(|| Arc::new(Mutex::new(SinkBuffer::new()))).clone()
}

/// mic_conn 收到 PCM 后调用；bytes 是 16bit 小端样本。
pub fn push_pcm(bytes: &[u8]) {
    SINK_FRAMES.fetch_add(1, Ordering::Relaxed);
    let q = queue();
    let mut g = q.lock().unwrap();
    g.push_bytes(bytes);
}

fn is_cable(name: &str) -> bool {
    let n = name.to_ascii_lowercase();
    HINTS.iter().any(|h| n.contains(h))
}

fn build_stream(rate: u32) -> Result<(String, Stream), String> {
    let host = cpal::default_host();
    let mut candidates: Vec<_> = Vec::new();
    for d in host.output_devices().map_err(|e| format!("枚举输出设备失败: {}", e))? {
        let name = d.name().unwrap_or_default();
        if is_cable(&name) {
            candidates.push((d, name));
        }
    }
    if candidates.is_empty() {
        return Err("没找到 VB-CABLE 输出设备".to_string());
    }

    let mut reasons = Vec::new();
    for (device, device_name) in candidates {
        let mut configs = Vec::new();
        match device.supported_output_configs() {
            Ok(list) => {
                for cfg in list {
                    if cfg.sample_format() == SampleFormat::I16 {
                        let min = cfg.min_sample_rate().0;
                        let max = cfg.max_sample_rate().0;
                        if rate >= min && rate <= max {
                            configs.push(cfg.with_sample_rate(cpal::SampleRate(rate)).config());
                        }
                    }
                }
            }
            Err(e) => reasons.push(format!("{}: 读配置失败 {}", device_name, e)),
        }
        for config in configs {
            let channels = config.channels as usize;
            let q_cb = queue();
            let built = device.build_output_stream(
                &config,
                move |data: &mut [i16], _: &cpal::OutputCallbackInfo| {
                    let mut g = q_cb.lock().unwrap();
                    g.pull(data, channels);
                },
                |err| eprintln!("[rust/sink] 输出回调错误: {}", err),
                None,
            );
            let stream = match built {
                Ok(s) => s,
                Err(e) => {
                    reasons.push(format!("{}: 建流失败 {}", device_name, e));
                    continue;
                }
            };
            if let Err(e) = stream.play() {
                reasons.push(format!("{}: 播放失败 {}", device_name, e));
                continue;
            }
            return Ok((device_name, stream));
        }
        if !reasons.iter().any(|r| r.starts_with(&format!("{}:", device_name))) {
            reasons.push(format!("{}: 不支持 {}Hz/I16", device_name, rate));
        }
    }
    Err(format!("所有 VB-CABLE 端点都不可用：{}", reasons.join(" | ")))
}

fn control() -> &'static Mutex<Option<mpsc::Sender<Cmd>>> {
    CONTROL.get_or_init(|| {
        let (tx, rx) = mpsc::channel::<Cmd>();
        let t = thread::Builder::new().name("rust-audio-sink".into()).spawn(move || {
            let mut keep_stream: Option<Stream> = None;
            for cmd in rx {
                match cmd {
                    Cmd::Start(rate, reply) => {
                        match build_stream(rate) {
                            Ok((name, s)) => {
                                keep_stream = Some(s);
                                let _ = reply.send(Ok(name));
                            }
                            Err(e) => {
                                keep_stream = None;
                                let _ = reply.send(Err(e));
                            }
                        }
                    }
                }
            }
            drop(keep_stream);
        });
        if let Err(e) = t {
            eprintln!("[rust/sink] 专用线程启动失败: {}", e);
        }
        Mutex::new(Some(tx))
    })
}

/// 尝试打开虚拟声卡。成功返回设备名；失败返回错误文本（不中断收流）。
/// 同一采样率再次调用 = 新手机连接：清空残留队列并重置预缓冲/漂移状态。
pub fn start(rate: u32) -> Result<String, String> {
    let started = STARTED_RATE.load(Ordering::Relaxed);
    if started == rate {
        let q = queue();
        let mut g = q.lock().unwrap();
        g.configure(rate);
        g.reset();
        return Ok(format!("rust_cable@{}Hz", rate));
    }
    if started != 0 {
        return Err(format!("sink already started at {}Hz", started));
    }
    {
        let q = queue();
        let mut g = q.lock().unwrap();
        g.configure(rate);
        g.reset();
    }
    let (reply_tx, reply_rx) = mpsc::channel();
    let sender = control().lock().unwrap().as_ref()
        .ok_or_else(|| "音频线程不可用".to_string())?.clone();
    sender.send(Cmd::Start(rate, reply_tx))
        .map_err(|_| "音频线程已退出".to_string())?;
    let res = reply_rx.recv_timeout(Duration::from_secs(10))
        .map_err(|_| "打开声卡超时".to_string())?;
    if res.is_ok() {
        STARTED_RATE.store(rate, Ordering::Relaxed);
    }
    res
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cable_name_hint() {
        assert!(is_cable("CABLE In 16 Ch (VB-Audio Virtual Cable)"));
        assert!(is_cable("扬声器 (VB-Audio Virtual Cable)"));
        assert!(!is_cable("火影游戏本扬声器 (Realtek High Definition Audio)"));
    }

    #[test]
    fn push_bytes_capped_and_drops_oldest_frames() {
        let mut b = SinkBuffer::new();
        b.configure(48000);
        b.reset();
        // 连续灌 2 秒（100 帧 × 960 样本）
        let frame = vec![1000i16; 960];
        let bytes: Vec<u8> = frame.iter().flat_map(|v| v.to_le_bytes()).collect();
        for _ in 0..100 {
            b.push_bytes(&bytes);
        }
        assert!(b.q.len() <= b.max, "queue {} > max {}", b.q.len(), b.max);
        assert!(b.dropped_frames > 0);
    }

    #[test]
    fn drift_control_keeps_latency_bounded() {
        // 模拟手机时钟比声卡快 0.56%，持续 60 秒：10ms 一个 tick。
        let mut b = SinkBuffer::new();
        b.configure(48000);
        b.reset();
        let mut out = vec![0i16; 480];
        let mut acc = 0.0f64;
        let mut sent = 0usize;
        let mut max_qms = 0usize;
        let mut min_ratio = 1.0f64;
        for _ in 0..6000 {
            acc += 480.0 * 1.0056;
            let want = acc as usize;
            let n = want - sent;
            sent = want;
            if n > 0 {
                let mut bytes = Vec::with_capacity(n * 2);
                for _ in 0..n {
                    bytes.extend_from_slice(&1234i16.to_le_bytes());
                }
                b.push_bytes(&bytes);
            }
            // 单测跑得比真实时间快：每 50 个包伪造一次「已过 5 秒」的窗口。
            if b.ln >= 50 {
                b.last_track = Some(Instant::now() - Duration::from_secs(10));
            }
            b.pull(&mut out, 1);
            let qms = b.q.len() * 1000 / 48000;
            if qms > max_qms { max_qms = qms; }
            if b.ratio < min_ratio { min_ratio = b.ratio; }
        }
        let qms = b.q.len() * 1000 / 48000;
        assert!(max_qms <= 360, "peak latency {}ms exceeds cap", max_qms);
        assert!(qms >= 40, "queue starved: {}ms", qms);
        assert!(b.underruns <= 2, "too many underruns: {}", b.underruns);
        assert!(b.dropped_frames == 0, "unexpected drops: {}", b.dropped_frames);
        assert!(min_ratio < 0.999, "drift compensation did not engage: {}", min_ratio);
    }

    #[test]
    fn new_connection_resets_state() {
        let mut b = SinkBuffer::new();
        b.configure(48000);
        b.reset();
        let bytes: Vec<u8> = vec![1000i16; 960].iter().flat_map(|v| v.to_le_bytes()).collect();
        for _ in 0..10 { b.push_bytes(&bytes); }
        assert!(!b.q.is_empty());
        b.reset();
        assert!(b.q.is_empty());
        assert!(!b.primed);
        assert_eq!(b.underruns, 0);
        assert!((b.ratio - 1.0).abs() < 1e-9);
    }
}
