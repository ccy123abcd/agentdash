//! 极简 HTTP/1.1 服务（零依赖，纯标准库）。
//! 一期只需 GET + 少量 POST，够前端看板用。不做完整 HTTP 栈。
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::thread;
use std::time::{Duration, Instant};

use crate::{api, config};

/// 请求结构。
pub struct Request {
    pub method: String,
    pub path: String,      // 不含 query
    pub query: String,     // ? 之后的部分（不含 ?）
    pub headers: Vec<(String, String)>,
    pub body: String,
    pub peer: String,      // r0.04：配对限速/本机-only 需要来源 IP
}

impl Request {
    pub fn header(&self, name: &str) -> Option<&str> {
        let lower = name.to_ascii_lowercase();
        self.headers.iter().find(|(k, _)| k.eq_ignore_ascii_case(&lower))
            .map(|(_, v)| v.as_str())
    }
    /// 取 query 参数（简单 key=value，不做完整 urlencode 解码）。
    pub fn query_param(&self, key: &str) -> Option<&str> {
        for pair in self.query.split('&') {
            let mut it = pair.splitn(2, '=');
            if let Some(k) = it.next() {
                if k == key {
                    return it.next();
                }
            }
        }
        None
    }
}

/// r0.06：少数接口需要长连接推流（MJPEG），不能先攒完整 body。
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum StreamKind {
    CamMjpeg,
}

pub struct Response {
    pub status: u16,
    pub content_type: String,
    pub body: Vec<u8>,
    pub stream: Option<StreamKind>,
}

impl Response {
    pub fn json(status: u16, body: &str) -> Self {
        Self { status, content_type: "application/json; charset=utf-8".into(), body: body.as_bytes().to_vec(), stream: None }
    }
    pub fn text(status: u16, body: &str) -> Self {
        Self { status, content_type: "text/plain; charset=utf-8".into(), body: body.as_bytes().to_vec(), stream: None }
    }
    pub fn bytes(status: u16, ct: &str, body: Vec<u8>) -> Self {
        Self { status, content_type: ct.into(), body, stream: None }
    }
    /// OBS 媒体源用：multipart/x-mixed-replace，没有 Content-Length，一直推到客户端断开。
    pub fn cam_mjpeg() -> Self {
        Self {
            status: 200,
            content_type: "multipart/x-mixed-replace; boundary=frame".into(),
            body: Vec::new(),
            stream: Some(StreamKind::CamMjpeg),
        }
    }
}

fn reason(status: u16) -> &'static str {
    match status {
        200 => "OK", 204 => "No Content", 304 => "Not Modified",
        400 => "Bad Request", 403 => "Forbidden", 404 => "Not Found",
        405 => "Method Not Allowed", 500 => "Internal Server Error",
        _ => "OK",
    }
}

/// 读取并解析一个 HTTP 请求（带超时，防止慢客户端挂死线程）。
fn read_request(stream: &mut TcpStream) -> Option<Request> {
    let _ = stream.set_read_timeout(Some(std::time::Duration::from_secs(10)));
    let mut buf = Vec::new();
    let mut tmp = [0u8; 4096];
    let header_end;
    loop {
        match stream.read(&mut tmp) {
            Ok(0) => return None,
            Ok(n) => {
                buf.extend_from_slice(&tmp[..n]);
                if let Some(pos) = find_sub(&buf, b"\r\n\r\n") {
                    header_end = pos + 4;
                    break;
                }
                if buf.len() > 1024 * 1024 {
                    return None; // 请求头过大
                }
            }
            Err(_) => return None,
        }
    }
    let head = String::from_utf8_lossy(&buf[..header_end]);
    let mut lines = head.split("\r\n");
    let first = lines.next()?;
    let mut parts = first.split_whitespace();
    let method = parts.next()?.to_string();
    let target = parts.next()?.to_string();

    let mut headers = Vec::new();
    for line in lines {
        if line.is_empty() { break; }
        if let Some((k, v)) = line.split_once(':') {
            headers.push((k.trim().to_string(), v.trim().to_string()));
        }
    }

    // 读 body（POST 需要 Content-Length）
    let mut body = String::new();
    let content_len = headers.iter()
        .find(|(k, _)| k.eq_ignore_ascii_case("content-length"))
        .and_then(|(_, v)| v.parse::<usize>().ok()).unwrap_or(0);
    if content_len > 0 && content_len <= 2 * 1024 * 1024 {
        let mut have = buf.len() - header_end;
        while have < content_len {
            match stream.read(&mut tmp) {
                Ok(0) => break,
                Ok(n) => { buf.extend_from_slice(&tmp[..n]); have += n; }
                Err(_) => break,
            }
        }
        if buf.len() >= header_end + content_len {
            body = String::from_utf8_lossy(&buf[header_end..header_end + content_len]).to_string();
        }
    }

    let (path, query) = match target.find('?') {
        Some(i) => (target[..i].to_string(), target[i + 1..].to_string()),
        None => (target, String::new()),
    };

    let peer = stream.peer_addr()
        .map(|a| a.ip().to_string()).unwrap_or_default();
    Some(Request { method, path, query, headers, body, peer })
}

fn find_sub(haystack: &[u8], needle: &[u8]) -> Option<usize> {
    if needle.is_empty() { return Some(0); }
    haystack.windows(needle.len()).position(|w| w == needle)
}

fn write_response(stream: &mut TcpStream, resp: &Response) {
    let header = if let Some(kind) = resp.stream {
        // 长连接：不能给 Content-Length，OBS/浏览器才知道这是持续流。
        let _ = kind;
        format!(
            "HTTP/1.1 {} {}\r\nContent-Type: {}\r\nConnection: close\r\nCache-Control: no-store\r\nAccess-Control-Allow-Origin: *\r\n\r\n",
            resp.status, reason(resp.status), resp.content_type
        )
    } else {
        format!(
            "HTTP/1.1 {} {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\nCache-Control: no-store\r\nAccess-Control-Allow-Origin: *\r\n\r\n",
            resp.status, reason(resp.status), resp.content_type, resp.body.len()
        )
    };
    let _ = stream.write_all(header.as_bytes());
    if let Some(kind) = resp.stream {
        match kind {
            StreamKind::CamMjpeg => write_cam_mjpeg(stream),
        }
        return;
    }
    let _ = stream.write_all(&resp.body);
    let _ = stream.flush();
}

/// 对齐 Python cam_bridge.mjpeg_iter：只在 seq 变化时推一帧；20 秒没新帧断开让 OBS 重连。
fn write_cam_mjpeg(stream: &mut TcpStream) {
    let _ = stream.set_write_timeout(Some(Duration::from_secs(10)));
    let mut last = u64::MAX;
    let mut idle_from = Instant::now();
    loop {
        let (seq, jpeg) = crate::bridge_service::cam_state().latest_with_seq();
        if seq != last {
            if let Some(jpeg) = jpeg {
                let mut part = format!(
                    "--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {}\r\n\r\n",
                    jpeg.len()).into_bytes();
                part.extend_from_slice(&jpeg);
                part.extend_from_slice(b"\r\n");
                if stream.write_all(&part).is_err() || stream.flush().is_err() {
                    return; // 客户端关了 / OBS 重连，正常现象
                }
                last = seq;
                idle_from = Instant::now();
            } else {
                thread::sleep(Duration::from_millis(20));
            }
        } else {
            thread::sleep(Duration::from_millis(20));
        }
        if idle_from.elapsed() >= Duration::from_secs(20) {
            return;
        }
    }
}

fn handle(mut stream: TcpStream) {
    let req = match read_request(&mut stream) {
        Some(r) => r,
        None => return,
    };
    let resp = api::dispatch(&req);
    write_response(&mut stream, &resp);
}

pub fn serve(port: u16) -> std::io::Result<()> {
    let listener = TcpListener::bind(("0.0.0.0", port))?;
    let ver = config::version();
    println!("[{}] HTTP 服务已启动 0.0.0.0:{}", ver, port);
    println!("[{}] 前端目录: {}", ver, config::dashboard_dir().display());
    for stream in listener.incoming() {
        match stream {
            Ok(s) => {
                thread::spawn(move || handle(s));
            }
            Err(e) => eprintln!("[rust] accept 失败: {}", e),
        }
    }
    Ok(())
}
