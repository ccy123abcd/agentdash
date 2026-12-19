use agentdash_rust::*;
use std::io::{self, Read};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::Duration;

fn main() -> io::Result<()> {
    let arg = std::env::args().nth(1).unwrap_or_else(|| "selftest".into());
    match arg.as_str() {
        "selftest" => selftest(),
        "probe" => {
            println!("camera backend: {:?}", windows_backend::open_virtual_camera().unwrap_err().to_string());
            println!("mic backend:    {:?}", windows_backend::open_virtual_mic().unwrap_err().to_string());
            println!("ports: cam={CAM_PORT} mic={MIC_PORT} (bind loopback by default)");
            Ok(())
        }
        "serve" => serve(),
        other => {
            eprintln!("usage: agentdash-rust [selftest|probe|serve]  (got {other})");
            std::process::exit(2);
        }
    }
}

fn serve() -> io::Result<()> {
    let token = std::env::var("AGENTDASH_RUST_TOKEN").unwrap_or_default();
    if token.len() < 16 {
        eprintln!("refusing to serve: set AGENTDASH_RUST_TOKEN (>=16 chars). No unauthenticated bridge.");
        std::process::exit(2);
    }
    let bind = std::env::var("AGENTDASH_RUST_BIND").unwrap_or_else(|_| "127.0.0.1".into());
    let dir = std::env::temp_dir().join("agentdash-rust");
    std::fs::create_dir_all(&dir)?;
    let stats = Arc::new(Stats::default());
    let vsink: Arc<Mutex<dyn VideoSink>> =
        Arc::new(Mutex::new(LatestFrameFileSink { path: dir.join("latest-frame.bin"), latest: None }));
    let asink: Arc<Mutex<dyn AudioSink>> =
        Arc::new(Mutex::new(PcmFileSink { path: dir.join("mic.pcm") }));
    let cam = TcpListener::bind((bind.as_str(), CAM_PORT))?;
    let mic = TcpListener::bind((bind.as_str(), MIC_PORT))?;
    println!("listening cam {bind}:{CAM_PORT} mic {bind}:{MIC_PORT}, sinks in {}", dir.display());
    let (t, s) = (token.clone(), stats.clone());
    std::thread::spawn(move || serve_audio(mic, t, asink, s));
    serve_video(cam, token, vsink, stats);
    Ok(())
}

/// In-process end-to-end check: real TCP on ephemeral ports, auth failure,
/// auth success, frames + PCM land in the sinks, stats agree.
fn selftest() -> io::Result<()> {
    let token = "selftest-token-0123456789".to_string();
    let dir = std::env::temp_dir().join(format!("agentdash-rust-selftest-{}", std::process::id()));
    std::fs::create_dir_all(&dir)?;
    let stats = Arc::new(Stats::default());
    let vsink: Arc<Mutex<dyn VideoSink>> =
        Arc::new(Mutex::new(LatestFrameFileSink { path: dir.join("latest-frame.bin"), latest: None }));
    let asink: Arc<Mutex<dyn AudioSink>> =
        Arc::new(Mutex::new(PcmFileSink { path: dir.join("mic.pcm") }));
    let cam = TcpListener::bind("127.0.0.1:0")?;
    let mic = TcpListener::bind("127.0.0.1:0")?;
    let (cam_addr, mic_addr) = (cam.local_addr()?, mic.local_addr()?);
    {
        let (t, s) = (token.clone(), stats.clone());
        std::thread::spawn(move || serve_video(cam, t, vsink, s));
        let (t, s) = (token.clone(), stats.clone());
        std::thread::spawn(move || serve_audio(mic, t, asink, s));
    }
    // 1. Wrong token is rejected.
    {
        let mut c = TcpStream::connect(cam_addr)?;
        write_packet(&mut c, b"AUTH wrong")?;
        let reply = read_packet(&mut c, 512)?;
        assert_eq!(reply, b"ERR auth");
    }
    // 2. Good token: 30 video frames.
    {
        let mut c = TcpStream::connect(cam_addr)?;
        write_packet(&mut c, format!("AUTH {token}").as_bytes())?;
        assert_eq!(read_packet(&mut c, 512)?, b"OK");
        for i in 0..30u8 {
            write_packet(&mut c, &vec![i; 4096])?;
        }
    }
    // 3. Good token: 50 PCM chunks (20ms @48k mono s16 = 1920 bytes).
    {
        let mut c = TcpStream::connect(mic_addr)?;
        write_packet(&mut c, format!("AUTH {token}").as_bytes())?;
        assert_eq!(read_packet(&mut c, 512)?, b"OK");
        for _ in 0..50 {
            write_packet(&mut c, &vec![0u8; 1920])?;
        }
    }
    std::thread::sleep(Duration::from_millis(300));
    let (frames, fbytes, chunks, pbytes, rejected) = stats.snapshot();
    assert_eq!((frames, fbytes, chunks, pbytes, rejected), (30, 30 * 4096, 50, 50 * 1920, 1));
    // 4. Shared-frame file carries the last frame with a valid header.
    let mut raw = Vec::new();
    std::fs::File::open(dir.join("latest-frame.bin"))?.read_to_end(&mut raw)?;
    let header = SharedFrameHeader::decode(&raw)?;
    assert_eq!(header.seq, 30);
    assert_eq!(header.payload_len, 4096);
    assert_eq!(raw.len(), SharedFrameHeader::LEN + 4096);
    assert_eq!(std::fs::metadata(dir.join("mic.pcm"))?.len(), 50 * 1920);
    println!("SELFTEST PASS frames={frames} pcm_chunks={chunks} rejected={rejected} shared_header_seq={}", header.seq);
    Ok(())
}
