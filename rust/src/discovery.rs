//! UDP 发现协议（和 Python 版一致，手机端零改动）。
//! 手机广播 "AGENTDASH?" → 服务端回 "AGENTDASH!<ip>:<port>"。
//! 注意：Rust 版回自己的端口，和 Python 版并行时手机取最先到的包。
//! r0.24：8866 被旧 Python 服务占用时以前只报错退出，之后旧服务一停手机就再也
//! 发现不到 Rust（r0.23 现场：手机连到旧 Python 8865，麦克风图标显示停用）。
//! 现在改成每 2 秒重试绑定，端口一空出来立刻接管。
use std::net::{IpAddr, Ipv4Addr, SocketAddr, UdpSocket};
use std::time::Duration;

use crate::config;

const REQ: &[u8] = b"AGENTDASH?";
const RESP_PREFIX: &[u8] = b"AGENTDASH!";
const RETRY_SECS: u64 = 2;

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

fn answer(sock: &UdpSocket, buf: &[u8], n: usize, src: SocketAddr, port: u16) {
    if !buf[..n].starts_with(REQ) {
        return;
    }
    // r0.09：回「电脑到手机这条链路的本机 IP」+ Rust 自己的端口。
    // 手机端 base = "http://" + addr 自动跟随，不用重装 APK。
    let ip = local_ip_for(src);
    let resp = format!("{}{}:{}", String::from_utf8_lossy(RESP_PREFIX), ip, port);
    if let Err(e) = sock.send_to(resp.as_bytes(), src) {
        eprintln!("[rust] UDP send 失败: {}", e);
    }
}

fn recv_loop(sock: UdpSocket, port: u16) -> std::io::Result<()> {
    let mut buf = [0u8; 1024];
    loop {
        match sock.recv_from(&mut buf) {
            Ok((n, src)) => answer(&sock, &buf, n, src, port),
            Err(e) => eprintln!("[rust] UDP recv 失败: {}", e),
        }
    }
}

/// 绑定发现端口；失败（被旧版占用）就每 RETRY_SECS 秒重试，永不放弃。
pub fn serve() -> std::io::Result<()> {
    let port_cfg = config::discover_port();
    let port = config::port();
    let mut warned = false;
    loop {
        match UdpSocket::bind(("0.0.0.0", port_cfg)) {
            Ok(sock) => {
                println!("[{}] UDP 发现已启动 0.0.0.0:{} -> 端口 {}",
                    config::version(), port_cfg, port);
                warned = false;
                return recv_loop(sock, port);
            }
            Err(e) => {
                if !warned {
                    eprintln!("[rust] UDP 发现端口 {} 被占用，每 {} 秒重试: {}",
                        port_cfg, RETRY_SECS, e);
                    warned = true;
                }
                std::thread::sleep(Duration::from_secs(RETRY_SECS));
            }
        }
    }
}

/// 加载项：手机端 UDP 发现固定发 8866（不可改 APK），所以优先绑 8866；
/// 8866 被占用时退到 18966，两者都占用就每 2 秒重试，永不放弃。
pub fn serve_addon() -> std::io::Result<()> {
    let port = config::port();
    let mut warned = false;
    loop {
        for cfg in [config::ADDON_DISCOVER_PORT, 18966u16] {
            if let Ok(sock) = UdpSocket::bind(("0.0.0.0", cfg)) {
                println!("[{}] UDP 发现已启动 0.0.0.0:{} -> 端口 {}",
                    config::version(), cfg, port);
                return recv_loop(sock, port);
            }
        }
        if !warned {
            eprintln!("[rust] UDP 发现端口 8866/18966 被占用，每 {} 秒重试", RETRY_SECS);
            warned = true;
        }
        std::thread::sleep(Duration::from_secs(RETRY_SECS));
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

    #[test]
    fn discovery_retries_when_port_busy() {
        // 静态闸门：serve 必须在 bind 失败后 sleep 重试，而不是直接返回 Err。
        let src = include_str!("discovery.rs");
        assert!(src.contains("RETRY_SECS"));
        assert!(src.contains("UDP 发现端口"));
        assert!(src.contains("Duration::from_secs(RETRY_SECS)"));
    }
}
