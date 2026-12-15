//! r0.05：把手机 PCM 渲染进 VB-CABLE（WASAPI，cpal）。
//!
//! 不做自研虚拟声卡驱动（签名周期以月计），沿用现版 VB-CABLE 路线；
//! 只负责把 16bit 单声道 PCM 送进 "CABLE In" / "VB-Audio Virtual Cable" 输出端点。
//! 设备找不到 / 采样率不支持时 fail-soft：mic 收流继续，sink_ok 保持 false。
//!
//! cpal 0.15 的 WASAPI Stream 既不是 Send 也不是 Sync，所以设备枚举/建流/播放
//! 全部放在一条专用线程里，主线程只通过 mpsc 发 Start 命令；Stream 存在该线程
//! 的局部变量里，活到进程退出。
use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use cpal::{SampleFormat, Stream};
use std::collections::VecDeque;
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex, OnceLock};
use std::thread;
use std::time::Duration;

const HINTS: [&str; 4] = ["virtual cable", "vb-audio", "cable input", "cable in"];
const QUEUE_CAP: usize = 48000 * 2;     // 最多 2 秒，防止手机断流后积压
const PREFILL: usize = 4800;            // 100ms 抖动缓冲，和 Python 的 8 帧同量级

static QUEUE: OnceLock<Arc<Mutex<VecDeque<i16>>>> = OnceLock::new();
static CONTROL: OnceLock<Mutex<Option<mpsc::Sender<Cmd>>>> = OnceLock::new();
static STARTED_RATE: AtomicU32 = AtomicU32::new(0);
static SINK_FRAMES: AtomicU64 = AtomicU64::new(0);

/// gate 可回读：已经推进渲染队列的 PCM 帧数。
pub fn frames_pushed() -> u64 { SINK_FRAMES.load(Ordering::Relaxed) }

enum Cmd {
    Start(u32, mpsc::Sender<Result<String, String>>),
}

fn queue() -> Arc<Mutex<VecDeque<i16>>> {
    QUEUE.get_or_init(|| Arc::new(Mutex::new(VecDeque::with_capacity(QUEUE_CAP)))).clone()
}

/// mic_conn 收到 PCM 后调用；bytes 是 16bit 小端样本。
pub fn push_pcm(bytes: &[u8]) {
    SINK_FRAMES.fetch_add(1, Ordering::Relaxed);
    let mut samples = Vec::with_capacity(bytes.len() / 2);
    for chunk in bytes.chunks_exact(2) {
        samples.push(i16::from_le_bytes([chunk[0], chunk[1]]));
    }
    let q = queue();
    let mut g = q.lock().unwrap();
    for s in samples {
        if g.len() >= QUEUE_CAP {
            g.pop_front();
        }
        g.push_back(s);
    }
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
                    for frame in data.chunks_mut(channels) {
                        if g.len() >= PREFILL {
                            let v = g.pop_front().unwrap_or(0);
                            for s in frame.iter_mut() { *s = v; }
                        } else {
                            for s in frame.iter_mut() { *s = 0; }
                        }
                    }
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
pub fn start(rate: u32) -> Result<String, String> {
    let started = STARTED_RATE.load(Ordering::Relaxed);
    if started == rate {
        return Ok(format!("rust_cable@{}Hz", rate));
    }
    if started != 0 {
        return Err(format!("sink already started at {}Hz", started));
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
    fn push_pcm_bounded() {
        let q = queue();
        q.lock().unwrap().clear();
        let mut bytes = Vec::new();
        for _ in 0..QUEUE_CAP + 100 {
            bytes.extend_from_slice(&1000i16.to_le_bytes());
        }
        push_pcm(&bytes);
        assert_eq!(q.lock().unwrap().len(), QUEUE_CAP);
        q.lock().unwrap().clear();
    }
}
