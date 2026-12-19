//! AgentDash Rust PC core prototype.
//!
//! Scope: authenticated TCP ingest (camera 8868 / mic 8869, same ports as the
//! current product) -> latest-frame / PCM ring -> virtual-device sink trait.
//! The Windows virtual camera/mic device itself is behind `VideoSink` /
//! `AudioSink`; see RISK.md for the backend options and why the device DLL
//! is the risky part, not this core.

use std::io::{self, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

pub const CAM_PORT: u16 = 8868;
pub const MIC_PORT: u16 = 8869;
pub const MAX_FRAME: usize = 8 * 1024 * 1024;
pub const MAX_PCM_CHUNK: usize = 256 * 1024;
/// Shared-frame file header magic: a Windows DirectShow/MF source DLL reads
/// this layout from shared memory / a memory-mapped file.
pub const SHARED_MAGIC: u32 = 0x4144_5253; // "ADRS"

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SharedFrameHeader {
    pub seq: u64,
    pub width: u32,
    pub height: u32,
    /// 1 = JPEG, 2 = H.264 Annex-B, 3 = NV12 raw, 4 = RGBA raw
    pub format: u32,
    pub payload_len: u32,
}

impl SharedFrameHeader {
    pub const LEN: usize = 4 + 8 + 4 + 4 + 4 + 4;
    pub fn encode(&self) -> [u8; Self::LEN] {
        let mut b = [0u8; Self::LEN];
        b[0..4].copy_from_slice(&SHARED_MAGIC.to_le_bytes());
        b[4..12].copy_from_slice(&self.seq.to_le_bytes());
        b[12..16].copy_from_slice(&self.width.to_le_bytes());
        b[16..20].copy_from_slice(&self.height.to_le_bytes());
        b[20..24].copy_from_slice(&self.format.to_le_bytes());
        b[24..28].copy_from_slice(&self.payload_len.to_le_bytes());
        b
    }
    pub fn decode(b: &[u8]) -> io::Result<Self> {
        if b.len() < Self::LEN {
            return Err(invalid("shared header too short"));
        }
        let magic = u32::from_le_bytes(b[0..4].try_into().unwrap());
        if magic != SHARED_MAGIC {
            return Err(invalid("bad shared magic"));
        }
        Ok(Self {
            seq: u64::from_le_bytes(b[4..12].try_into().unwrap()),
            width: u32::from_le_bytes(b[12..16].try_into().unwrap()),
            height: u32::from_le_bytes(b[16..20].try_into().unwrap()),
            format: u32::from_le_bytes(b[20..24].try_into().unwrap()),
            payload_len: u32::from_le_bytes(b[24..28].try_into().unwrap()),
        })
    }
}

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg.to_string())
}

/// Length-prefixed packet: u32 big-endian length + payload.
pub fn write_packet(w: &mut impl Write, payload: &[u8]) -> io::Result<()> {
    w.write_all(&(payload.len() as u32).to_be_bytes())?;
    w.write_all(payload)?;
    w.flush()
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

/// Constant-time-ish token compare (lengths may leak, contents do not early-exit).
pub fn token_ok(expected: &str, got: &str) -> bool {
    let (a, b) = (expected.as_bytes(), got.as_bytes());
    let mut diff = (a.len() ^ b.len()) as u8;
    for i in 0..a.len().max(b.len()) {
        diff |= a.get(i).copied().unwrap_or(0) ^ b.get(i).copied().unwrap_or(0);
    }
    diff == 0 && !expected.is_empty()
}

/// First packet on every connection must be `AUTH <token>`.
/// (The v1.60 audit found the current bridges accept LAN pushes with no
/// token check; the Rust core does not repeat that.)
pub fn authenticate(stream: &mut TcpStream, expected: &str) -> io::Result<()> {
    stream.set_read_timeout(Some(Duration::from_secs(5)))?;
    let pkt = read_packet(stream, 512)?;
    let text = String::from_utf8_lossy(&pkt);
    let got = text.strip_prefix("AUTH ").unwrap_or("").trim();
    if !token_ok(expected, got) {
        let _ = write_packet(stream, b"ERR auth");
        return Err(io::Error::new(io::ErrorKind::PermissionDenied, "bad token"));
    }
    write_packet(stream, b"OK")?;
    stream.set_read_timeout(None)?;
    Ok(())
}

pub trait VideoSink: Send {
    fn push_frame(&mut self, seq: u64, payload: &[u8]) -> io::Result<()>;
}
pub trait AudioSink: Send {
    /// PCM s16le, sample rate/channels negotiated out of band (default 48k mono).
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
        (
            self.frames.load(Ordering::Relaxed),
            self.frame_bytes.load(Ordering::Relaxed),
            self.pcm_chunks.load(Ordering::Relaxed),
            self.pcm_bytes.load(Ordering::Relaxed),
            self.rejected.load(Ordering::Relaxed),
        )
    }
}

/// Sink that keeps only the newest frame (what a virtual camera wants:
/// never queue stale frames) and writes the shared-frame layout to a file.
/// On Windows the same layout goes into a named shared-memory section read
/// by the DirectShow/MF source DLL.
pub struct LatestFrameFileSink {
    pub path: std::path::PathBuf,
    pub latest: Option<(u64, Vec<u8>)>,
}
impl VideoSink for LatestFrameFileSink {
    fn push_frame(&mut self, seq: u64, payload: &[u8]) -> io::Result<()> {
        let header = SharedFrameHeader {
            seq,
            width: 0, // filled by decoder stage in production
            height: 0,
            format: 1,
            payload_len: payload.len() as u32,
        };
        let tmp = self.path.with_extension("tmp");
        {
            let mut f = std::fs::File::create(&tmp)?;
            f.write_all(&header.encode())?;
            f.write_all(payload)?;
        }
        std::fs::rename(&tmp, &self.path)?;
        self.latest = Some((seq, payload.to_vec()));
        Ok(())
    }
}

pub struct PcmFileSink {
    pub path: std::path::PathBuf,
}
impl AudioSink for PcmFileSink {
    fn push_pcm(&mut self, pcm: &[u8]) -> io::Result<()> {
        let mut f = std::fs::OpenOptions::new().create(true).append(true).open(&self.path)?;
        f.write_all(pcm)
    }
}

pub fn serve_video(listener: TcpListener, token: String, sink: Arc<Mutex<dyn VideoSink>>, stats: Arc<Stats>) {
    for conn in listener.incoming() {
        let Ok(mut stream) = conn else { continue };
        let (token, sink, stats) = (token.clone(), sink.clone(), stats.clone());
        std::thread::spawn(move || {
            if authenticate(&mut stream, &token).is_err() {
                stats.rejected.fetch_add(1, Ordering::Relaxed);
                return;
            }
            let mut seq = 0u64;
            while let Ok(frame) = read_packet(&mut stream, MAX_FRAME) {
                seq += 1;
                if sink.lock().unwrap().push_frame(seq, &frame).is_err() {
                    break;
                }
                stats.frames.fetch_add(1, Ordering::Relaxed);
                stats.frame_bytes.fetch_add(frame.len() as u64, Ordering::Relaxed);
            }
        });
    }
}

pub fn serve_audio(listener: TcpListener, token: String, sink: Arc<Mutex<dyn AudioSink>>, stats: Arc<Stats>) {
    for conn in listener.incoming() {
        let Ok(mut stream) = conn else { continue };
        let (token, sink, stats) = (token.clone(), sink.clone(), stats.clone());
        std::thread::spawn(move || {
            if authenticate(&mut stream, &token).is_err() {
                stats.rejected.fetch_add(1, Ordering::Relaxed);
                return;
            }
            while let Ok(chunk) = read_packet(&mut stream, MAX_PCM_CHUNK) {
                if chunk.len() % 2 != 0 {
                    stats.rejected.fetch_add(1, Ordering::Relaxed);
                    break; // s16le must be even
                }
                if sink.lock().unwrap().push_pcm(&chunk).is_err() {
                    break;
                }
                stats.pcm_chunks.fetch_add(1, Ordering::Relaxed);
                stats.pcm_bytes.fetch_add(chunk.len() as u64, Ordering::Relaxed);
            }
        });
    }
}

/// Windows device backends. Deliberately stubs in the prototype: each returns
/// a precise "what is missing" error instead of pretending to work.
/// Production choices are analysed in RISK.md.
pub mod windows_backend {
    use std::io;
    fn unsupported(what: &str) -> io::Error {
        io::Error::new(io::ErrorKind::Unsupported, what.to_string())
    }
    /// Virtual camera: DirectShow filter (Win10+11, Zoom/Chrome/OBS) and/or
    /// MFCreateVirtualCamera source (Win11, Store apps). Needs a COM DLL
    /// registered with admin rights; frames arrive via shared memory using
    /// `SharedFrameHeader`. Reference implementations: Softcam (MIT) fork as
    /// used by Plugcam (Apache-2.0). Do NOT copy VirtualCam (AGPL) or
    /// Lenny (GPL) into the closed product.
    pub fn open_virtual_camera() -> io::Result<()> {
        Err(unsupported("virtual camera DLL not built in prototype; see RISK.md"))
    }
    /// Virtual mic: keep the current VB-CABLE route first (render PCM to
    /// "CABLE Input" via WASAPI/cpal), a custom audio driver is a signed
    /// kernel/AVStream project and is out of scope.
    pub fn open_virtual_mic() -> io::Result<()> {
        Err(unsupported("virtual mic via VB-CABLE WASAPI render not wired in prototype; see RISK.md"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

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
        assert!(!token_ok("s3cret", ""));
    }
    #[test]
    fn shared_header_roundtrip() {
        let h = SharedFrameHeader { seq: 42, width: 1280, height: 720, format: 3, payload_len: 99 };
        assert_eq!(SharedFrameHeader::decode(&h.encode()).unwrap(), h);
        assert!(SharedFrameHeader::decode(&[0u8; 28]).is_err());
    }
}
