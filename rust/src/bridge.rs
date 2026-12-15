//! 音视频桥（r0.05）：融合 Hermes 原型核心 + 现有 APK 协议握手。
//!
//! 复用 Hermes：长度前缀分包、帧上限校验、constant-time token 比较、
//!              VideoSink/AudioSink trait、SharedFrameHeader(ADRS)、Stats、selftest 思路。
//! 按现有协议重写握手：
//!   - 首行 `AGENTAUTH <token>\n`（新 APK）或老 APK 二进制首帧（窗口内放行）。
//!   - 麦克风：握手后 20 字节 `AGENTMIC`+rate(4)+ch(2)+bits(2)+frameMs(4) 大端头。
//!   - 摄像头：握手后直接 4 字节大端长度 + JPEG。
//! 详见 rust/HERMES-RISK.md 与 dashboard/bridge_auth.py / mic_bridge.py。
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::sync::atomic::{AtomicU64, Ordering};
use std::thread::sleep;
use std::time::{Duration, Instant};

pub const MAGIC: &[u8] = b"AGENTAUTH ";
pub const MIC_HEADER_MAGIC: &[u8] = b"AGENTMIC";
pub const MAX_AUTH_LINE: usize = 512;
pub const MAX_FRAME: usize = 8 * 1024 * 1024;
pub const MAX_PCM_CHUNK: usize = 256 * 1024;

// ---- 分包（复用 Hermes）----
pub fn write_packet(w: &mut impl Write, payload: &[u8]) -> io::Result<()> {
    w.write_all(&(payload.len() as u32).to_be_bytes())?;
    w.write_all(payload)?;
    w.flush()
}

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg.to_string())
}

pub fn read_packet(r: &mut impl Read, max: usize) -> io::Result<Vec<u8>> {
    let mut len = [0u8; 4];
    r.read_exact(&mut len)?;
    let n = u32::from_be_bytes(len) as usize;
    if n == 0 || n > max {
        return Err(invalid("packet length out of range"));
    }
    let mut buf = vec![0u8; n];
    r.read_exact(&mut buf)?;
    Ok(buf)
}

// ---- constant-time token 比较（复用 Hermes）----
pub fn token_ok(expected: &str, got: &str) -> bool {
    let (a, b) = (expected.as_bytes(), got.as_bytes());
    let mut diff = a.len() ^ b.len();
    for i in 0..a.len().max(b.len()) {
        diff |= (a.get(i).copied().unwrap_or(0) ^ b.get(i).copied().unwrap_or(0)) as usize;
    }
    diff == 0 && !expected.is_empty()
}

/// 握手结果：认证成功 + 首行之后已经读到的字节（老 APK 的首帧要还回去）。
#[derive(Debug)]
pub struct Handshake {
    pub legacy: bool,
    pub prefix: Vec<u8>,   // 已读但不能丢的字节（老 APK 首帧）
}

/// 现有协议握手：只「偷看」不消费，判定首行是不是 AGENTAUTH。
///
/// 对应 v1.63 的事故：老 APK 第一包是二进制帧（cam 的 4 字节长度 / mic 的
/// 20 字节 AGENTMIC 头），如果先 read_exact 再判断，就会把首帧吃掉，桥必然失步。
/// 这里用 TcpStream::peek 对齐 Python 的 MSG_PEEK：
///   - 新 APK：确认是 "AGENTAUTH " 后，才真正消费这一行并校验 token。
///   - 老 APK：一个字节都不读走，prefix 保持空；只在 allow_legacy 时放行。
///     （Python 还要求配对窗口开着；完整窗口逻辑留到 r0.04。）
pub fn authenticate(stream: &mut TcpStream, expected: &str, allow_legacy: bool)
    -> io::Result<Handshake>
{
    const TIMEOUT: Duration = Duration::from_secs(6);
    stream.set_read_timeout(Some(TIMEOUT))?;
    let deadline = Instant::now() + TIMEOUT;
    let mut peek_buf = [0u8; MAX_AUTH_LINE];

    let is_new = loop {
        match stream.peek(&mut peek_buf) {
            Ok(0) => {
                if Instant::now() >= deadline {
                    return Err(invalid("auth timeout"));
                }
                sleep(Duration::from_millis(20));
            }
            Ok(n) => {
                let m = n.min(MAGIC.len());
                if peek_buf[..m] != MAGIC[..m] {
                    break false;             // 老协议：一个字节都没消费
                }
                if n >= MAGIC.len() {
                    break true;              // 确定是 AGENTAUTH
                }
                // 只来了半行 "AGENT..."：继续等，绝不吞字节
                if Instant::now() >= deadline {
                    return Err(invalid("auth timeout"));
                }
                sleep(Duration::from_millis(20));
            }
            Err(e) if e.kind() == io::ErrorKind::WouldBlock
                   || e.kind() == io::ErrorKind::TimedOut => {
                if Instant::now() >= deadline {
                    return Err(invalid("auth timeout"));
                }
                sleep(Duration::from_millis(20));
            }
            Err(e) => return Err(e),
        }
    };

    if !is_new {
        if !allow_legacy {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "legacy not allowed"));
        }
        // 交给调用方设置帧读超时（cam 15s / mic 另有节奏），这里给个保守值。
        stream.set_read_timeout(Some(Duration::from_secs(15)))?;
        return Ok(Handshake { legacy: true, prefix: Vec::new() });
    }

    // 已确认是自己人的行，放心消费（最多 MAX_AUTH_LINE 字节）。
    let mut line = Vec::with_capacity(MAX_AUTH_LINE);
    let mut one = [0u8; 1];
    while line.len() < MAX_AUTH_LINE {
        stream.read_exact(&mut one)?;
        line.push(one[0]);
        if one[0] == b'\n' {
            break;
        }
    }
    if line.last() != Some(&b'\n') {
        return Err(invalid("auth line too long"));
    }
    let text = String::from_utf8_lossy(&line);
    let got = text.strip_prefix("AGENTAUTH ").unwrap_or("").trim();
    if !token_ok(expected, got) {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied, "bad token"));
    }
    stream.set_read_timeout(Some(Duration::from_secs(15)))?;
    Ok(Handshake { legacy: false, prefix: Vec::new() })
}

// ---- Sink trait（复用 Hermes）----
pub trait VideoSink: Send {
    fn push_frame(&mut self, seq: u64, payload: &[u8]) -> io::Result<()>;
}
pub trait AudioSink: Send {
    fn push_pcm(&mut self, pcm: &[u8]) -> io::Result<()>;
}

#[derive(Default)]
pub struct Stats {
    pub frames: AtomicU64,
    pub frame_bytes: AtomicU64,
    pub pcm_chunks: AtomicU64,
    pub pcm_bytes: AtomicU64,
    pub rejected: AtomicU64,
}
impl Stats {
    pub fn snapshot(&self) -> (u64, u64, u64, u64, u64) {
        (self.frames.load(Ordering::Relaxed), self.frame_bytes.load(Ordering::Relaxed),
         self.pcm_chunks.load(Ordering::Relaxed), self.pcm_bytes.load(Ordering::Relaxed),
         self.rejected.load(Ordering::Relaxed))
    }
}

/// 共享帧头（复用 Hermes 的 ADRS 布局，给未来虚拟摄像头 DLL 用）
pub const SHARED_MAGIC: u32 = 0x4144_5253;
pub struct SharedFrameHeader {
    pub seq: u64,
    pub width: u32,
    pub height: u32,
    pub format: u32,
    pub payload_len: u32,
}
impl SharedFrameHeader {
    pub const LEN: usize = 28;
    pub fn encode(&self) -> [u8; Self::LEN] {
        let mut b = [0u8; 28];
        b[0..4].copy_from_slice(&SHARED_MAGIC.to_le_bytes());
        b[4..12].copy_from_slice(&self.seq.to_le_bytes());
        b[12..16].copy_from_slice(&self.width.to_le_bytes());
        b[16..20].copy_from_slice(&self.height.to_le_bytes());
        b[20..24].copy_from_slice(&self.format.to_le_bytes());
        b[24..28].copy_from_slice(&self.payload_len.to_le_bytes());
        b
    }
}

/// 解析麦克风 20 字节头。返回 (rate, ch, bits, frame_ms)。
pub fn parse_mic_header(buf: &[u8]) -> io::Result<(u32, u8, u16, u32)> {
    if buf.len() < 20 {
        return Err(invalid("mic header too short"));
    }
    if &buf[..8] != MIC_HEADER_MAGIC {
        return Err(invalid("not microphone stream (magic mismatch)"));
    }
    let rate = u32::from_be_bytes(buf[8..12].try_into().unwrap());
    let ch = buf[13];
    let bits = u16::from_be_bytes(buf[14..16].try_into().unwrap());
    let frame_ms = u32::from_be_bytes(buf[16..20].try_into().unwrap());
    Ok((rate, ch, bits, frame_ms))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;
    use std::net::TcpListener;
    use std::thread;

    #[test]
    fn packet_roundtrip() {
        let mut buf = Vec::new();
        write_packet(&mut buf, b"hello").unwrap();
        assert_eq!(read_packet(&mut Cursor::new(buf), 1024).unwrap(), b"hello");
    }
    #[test]
    fn oversize_rejected() {
        let buf = (999_999u32).to_be_bytes().to_vec();
        assert!(read_packet(&mut Cursor::new(buf), 1024).is_err());
    }
    #[test]
    fn token_compare() {
        assert!(token_ok("s3cret", "s3cret"));
        assert!(!token_ok("s3cret", "s3creu"));
        assert!(!token_ok("", ""));
    }
    #[test]
    fn mic_header_parse() {
        let mut h = Vec::new();
        h.extend_from_slice(MIC_HEADER_MAGIC);           // 8
        h.extend_from_slice(&48000u32.to_be_bytes());    // 4
        h.push(0); h.push(1);                            // ch(2)：[12] 保留，[13] 才是声道数
        h.extend_from_slice(&16u16.to_be_bytes());       // bits
        h.extend_from_slice(&20u32.to_be_bytes());       // frameMs
        assert_eq!(h.len(), 20);
        let (rate, ch, bits, fms) = parse_mic_header(&h).unwrap();
        assert_eq!((rate, ch, bits, fms), (48000, 1, 16, 20));
    }
    #[test]
    fn shared_header_roundtrip() {
        let h = SharedFrameHeader { seq: 42, width: 1280, height: 720, format: 1, payload_len: 99 };
        let enc = h.encode();
        assert_eq!(&enc[0..4], &SHARED_MAGIC.to_le_bytes());
        assert_eq!(u64::from_le_bytes(enc[4..12].try_into().unwrap()), 42);
    }

    // ---- 回环自测：完全按现有 APK 协议，不按 Hermes 的 AUTH 包 ----

    #[test]
    fn loopback_new_auth_then_video_frame() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut sock, _) = listener.accept().unwrap();
            let hs = authenticate(&mut sock, "tok", false).unwrap();
            assert!(!hs.legacy);
            assert!(hs.prefix.is_empty());
            let frame = read_packet(&mut sock, MAX_FRAME).unwrap();
            assert_eq!(frame, b"JPEG-BYTES");
        });
        let mut client = TcpStream::connect(addr).unwrap();
        client.write_all(b"AGENTAUTH tok\n").unwrap();
        write_packet(&mut client, b"JPEG-BYTES").unwrap();
        server.join().unwrap();
    }

    #[test]
    fn loopback_bad_token_rejected() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut sock, _) = listener.accept().unwrap();
            let err = authenticate(&mut sock, "right", false).unwrap_err();
            assert_eq!(err.kind(), io::ErrorKind::PermissionDenied);
        });
        let mut client = TcpStream::connect(addr).unwrap();
        client.write_all(b"AGENTAUTH wrong\n").unwrap();
        server.join().unwrap();
    }

    #[test]
    fn loopback_legacy_frame_not_consumed() {
        // v1.63 事故的回归闸门：老 APK 第一帧必须原样留给解析器。
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut sock, _) = listener.accept().unwrap();
            let hs = authenticate(&mut sock, "tok", true).unwrap();
            assert!(hs.legacy);
            assert!(hs.prefix.is_empty());   // peek 不消费，所以没有前缀要还
            let frame = read_packet(&mut sock, MAX_FRAME).unwrap();
            assert_eq!(frame, b"LEGACY-JPEG");
        });
        let mut client = TcpStream::connect(addr).unwrap();
        write_packet(&mut client, b"LEGACY-JPEG").unwrap();
        server.join().unwrap();
    }

    #[test]
    fn loopback_new_auth_then_mic_header_and_pcm() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        let server = thread::spawn(move || {
            let (mut sock, _) = listener.accept().unwrap();
            let hs = authenticate(&mut sock, "tok", false).unwrap();
            assert!(!hs.legacy);
            let mut head = [0u8; 20];
            sock.read_exact(&mut head).unwrap();
            assert_eq!(parse_mic_header(&head).unwrap(), (48000, 1, 16, 20));
            let pcm = read_packet(&mut sock, MAX_PCM_CHUNK).unwrap();
            assert_eq!(pcm, vec![1u8, 2, 3, 4]);
        });
        let mut head = Vec::new();
        head.extend_from_slice(MIC_HEADER_MAGIC);
        head.extend_from_slice(&48000u32.to_be_bytes());
        head.push(0);
        head.push(1);
        head.extend_from_slice(&16u16.to_be_bytes());
        head.extend_from_slice(&20u32.to_be_bytes());
        assert_eq!(head.len(), 20);
        let mut client = TcpStream::connect(addr).unwrap();
        client.write_all(b"AGENTAUTH tok\n").unwrap();
        client.write_all(&head).unwrap();
        write_packet(&mut client, &[1, 2, 3, 4]).unwrap();
        server.join().unwrap();
    }
}
