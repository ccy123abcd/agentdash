//! UDP 发现协议（和 Python 版一致，手机端零改动）。
//! 手机广播 "AGENTDASH?" → 服务端回 "AGENTDASH!<ip>:<port>"。
//! 注意：Rust 版回自己的端口，和 Python 版并行时手机取最先到的包。
use std::net::{IpAddr, Ipv4Addr, SocketAddr, UdpSocket};

use crate::config;

const REQ: &[u8] = b"AGENTDASH?";
const RESP_PREFIX: &[u8] = b"AGENTDASH!";

/// 问系统：要跟 target 通信，本机走哪个地址。
/// 对齐 Python `dashboard/server.py::local_ip_for()`：UDP connect 只选路由、不发包。
/// 绝不能回 src.ip()——那是手机的 IP，手机拿去连自己会被 connection refused。
fn local_ip_for(target: SocketAddr) -> IpAddr {
    if let Ok(probe) = UdpSocket::bind("0.0.0.0:0") {
        if probe.connect(target).is_ok() {
            if let Ok(addr) = probe.local_addr() {
                let ip = addr.ip();
                if !ip.is_unspecified() {
                    return ip;
                }
            }
        }
    }
    target.ip()
}

pub fn serve() -> std::io::Result<()> {
    let port_cfg = config::discover_port();
    let sock = UdpSocket::bind(("0.0.0.0", port_cfg))?;
    let port = config::port();
    println!("[{}] UDP 发现已启动 0.0.0.0:{} -> 端口 {}", config::version(), port_cfg, port);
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
        // r0.09：回「电脑到手机这条链路的本机 IP」+ Rust 自己的端口。
        // 手机端 base = "http://" + addr 自动跟随，不用重装 APK。
        let ip = local_ip_for(src);
        let resp = format!("{}{}:{}", String::from_utf8_lossy(RESP_PREFIX), ip, port);
        if let Err(e) = sock.send_to(resp.as_bytes(), src) {
            eprintln!("[rust] UDP send 失败: {}", e);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_ip_for_loopback_is_loopback() {
        let target = SocketAddr::from(([127, 0, 0, 1], 12345));
        assert_eq!(local_ip_for(target), IpAddr::V4(Ipv4Addr::LOCALHOST));
    }
}
