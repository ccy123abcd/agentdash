//! 网卡探测 + 优先级排序（对齐 Python dashboard/netinfo.py）。
//! 只做「描述关键字 + IPv4 行」的轻量解析，不认本地化网卡名；不写死任何内网地址。
//! 10 秒缓存，避免前端 3 秒轮询把 ipconfig 跑爆。

use std::process::Command;
#[cfg(windows)]
use std::os::windows::process::CommandExt;
use std::sync::Mutex;
use std::time::{Duration, Instant};

#[derive(Clone, Debug)]
pub struct Info {
    pub usb: String,
    pub wifi: String,
    pub order: Vec<String>,
    pub hosts: String,
}

impl Default for Info {
    fn default() -> Self {
        Self { usb: String::new(), wifi: String::new(), order: Vec::new(), hosts: String::new() }
    }
}

static CACHE: Mutex<Option<(Instant, Info)>> = Mutex::new(None);
const TTL: Duration = Duration::from_secs(10);
const USB_HINTS: &[&str] = &["rndis", "remote ndis", "usb ethernet", "android"];
const WIFI_HINTS: &[&str] = &["wireless", "wi-fi", "wifi", "wlan", "802.11"];
const VPN_HINTS: &[&str] = &["tailscale", "wireguard", "openvpn", "tap-", "wintun"];

pub fn info() -> Info {
    if let Ok(cache) = CACHE.lock() {
        if let Some((at, data)) = cache.as_ref() {
            if at.elapsed() < TTL {
                return data.clone();
            }
        }
    }
    let data = scan();
    if let Ok(mut cache) = CACHE.lock() {
        *cache = Some((Instant::now(), data.clone()));
    }
    data
}

/// r0.16：绕过 10 秒缓存立即重扫并刷新缓存（tether 判定用，对齐 Python netinfo.info(force=True)）。
pub fn refresh() -> Info {
    let data = scan();
    if let Ok(mut cache) = CACHE.lock() {
        *cache = Some((Instant::now(), data.clone()));
    }
    data
}

fn scan() -> Info {
    // 0x08000000 = CREATE_NO_WINDOW，和无控制台的 Python 服务口径一致，避免闪黑窗。
    let output = Command::new("ipconfig")
        .arg("/all")
        .creation_flags(0x08000000)
        .output();
    let raw = match output {
        Ok(o) => o.stdout,
        Err(_) => return Info::default(),
    };
    let text = String::from_utf8_lossy(&raw).replace("\r\n", "\n");
    let mut usb = String::new();
    let mut wifi = String::new();
    let mut items: Vec<(String, &'static str)> = Vec::new();

    for block in text.split("\n\n") {
        let low = block.to_ascii_lowercase();
        let mut ip = String::new();
        for line in block.lines() {
            if line.to_ascii_lowercase().contains("ipv4") {
                if let Some(v) = first_ipv4(line) {
                    ip = v;
                    break;
                }
            }
        }
        if ip.is_empty() || !usable(&ip) {
            continue;
        }
        let kind: &'static str = if USB_HINTS.iter().any(|h| low.contains(h)) {
            "usb"
        } else if WIFI_HINTS.iter().any(|h| low.contains(h)) {
            "wifi"
        } else if VPN_HINTS.iter().any(|h| low.contains(h)) {
            "vpn"
        } else {
            "other"
        };
        if kind == "usb" && usb.is_empty() {
            usb = ip.clone();
        }
        if kind == "wifi" && wifi.is_empty() {
            wifi = ip.clone();
        }
        items.push((ip, kind));
    }

    let mut order: Vec<String> = Vec::new();
    for ip in [&usb, &wifi].into_iter().chain(items.iter().map(|(ip, _)| ip)) {
        if !ip.is_empty() && !order.contains(ip) {
            order.push(ip.clone());
        }
    }
    let hosts = order.join(",");
    Info { usb, wifi, order, hosts }
}

fn usable(ip: &str) -> bool {
    if ip.starts_with("127.") || ip.starts_with("0.")
        || ip.starts_with("169.254.") || ip.starts_with("255.")
    {
        return false;
    }
    ip.rsplit('.').next() != Some("0") && ip.rsplit('.').next() != Some("255")
}

fn first_ipv4(line: &str) -> Option<String> {
    let mut token = String::new();
    for ch in line.chars().chain(std::iter::once(' ')) {
        if ch.is_ascii_digit() || ch == '.' {
            token.push(ch);
        } else {
            if let Some(ip) = valid_ipv4(&token) {
                return Some(ip);
            }
            token.clear();
        }
    }
    None
}

fn valid_ipv4(s: &str) -> Option<String> {
    let parts: Vec<&str> = s.split('.').collect();
    if parts.len() != 4 {
        return None;
    }
    for p in parts {
        if p.is_empty() || p.len() > 3 || p.parse::<u8>().is_err() {
            return None;
        }
    }
    Some(s.to_string())
}

/// 这个客户端地址走哪条链路，按前三段匹配（和 Python link_of_in 一致）。
pub fn link_of(ip: &str) -> &'static str {
    if ip.is_empty() {
        return "other";
    }
    let d = info();
    for (kind, base) in [("usb", d.usb.as_str()), ("wifi", d.wifi.as_str())] {
        if !base.is_empty() && subnet(ip) == subnet(base) {
            return if kind == "usb" { "usb" } else { "wifi" };
        }
    }
    "other"
}

fn subnet(ip: &str) -> String {
    match ip.rfind('.') {
        Some(i) => ip[..i].to_string(),
        None => ip.to_string(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_ipv4_line() {
        assert_eq!(first_ipv4("   IPv4 Address. . : 192.168.1.1"), Some("192.168.1.1".into()));
        assert_eq!(first_ipv4("   IPv4 Address. . : 255.255.255.255"), Some("255.255.255.255".into()));
        assert_eq!(first_ipv4("no address here"), None);
    }

    #[test]
    fn usable_filters() {
        // 全部用通用占位/协议保留地址，不写开发机网络信息
        assert!(!usable("127.0.0.1"));
        assert!(!usable("0.0.0.0"));
        assert!(!usable("255.255.255.255"));
        assert!(usable("192.168.1.1"));
    }

    #[test]
    fn link_of_empty_is_other() {
        assert_eq!(link_of(""), "other");
    }
}
