//! UDP 发现协议（和 Python 版一致，手机端零改动）。
//! 手机广播 "AGENTDASH?" → 服务端回 "AGENTDASH!<ip>:<port>"。
//! 注意：Rust 版回自己的端口，和 Python 版并行时手机取最先到的包。
use std::net::UdpSocket;

use crate::config;

pub const DISCOVER_PORT: u16 = 8866;
const REQ: &[u8] = b"AGENTDASH?";
const RESP_PREFIX: &[u8] = b"AGENTDASH!";

pub fn serve() -> std::io::Result<()> {
    let sock = UdpSocket::bind(("0.0.0.0", DISCOVER_PORT))?;
    let port = config::port();
    println!("[{}] UDP 发现已启动 0.0.0.0:{} -> 端口 {}", config::VERSION, DISCOVER_PORT, port);
    let mut buf = [0u8; 1024];
    loop {
        let (n, src) = match sock.recv_from(&mut buf) {
            Ok(v) => v,
            Err(e) => {
                eprintln!("[rust] UDP recv 失败: {}", e);
                continue;
            }
        };
        if !buf[..n].starts_with(REQ) {
            continue;
        }
        // 回包用 src 的 IP；端口用 Rust 自己监听的端口。
        // 手机端 base = "http://" + addr 自动跟随，不用重装 APK。
        let ip = src.ip();
        let resp = format!("{}{}:{}", String::from_utf8_lossy(RESP_PREFIX), ip, port);
        if let Err(e) = sock.send_to(resp.as_bytes(), src) {
            eprintln!("[rust] UDP send 失败: {}", e);
        }
    }
}
