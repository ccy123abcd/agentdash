//! r0.18：通用 HTTP 客户端（系统 curl.exe，复用 quota.rs 的「头走 stdin」口径）。
//! 审批代理 / 匿名诊断 / 兑换码同步 / 更新检查共用；请求体临时文件，密钥不进命令行。
use std::fs;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};

use crate::json::{self, JVal};

static SEQ: AtomicU64 = AtomicU64::new(0);

pub struct Resp {
    pub code: u16,
    pub body: Vec<u8>,
    pub err: String,
}

impl Resp {
    pub fn json(&self) -> Option<JVal> {
        if self.body.is_empty() {
            return None;
        }
        json::parse(&String::from_utf8_lossy(&self.body))
    }
}

fn curl_bin() -> String {
    if let Ok(p) = std::env::var("AGENTDASH_RUST_CURL") {
        if !p.trim().is_empty() {
            return p;
        }
    }
    let sys = std::env::var("SystemRoot").unwrap_or_else(|_| r"C:\Windows".into());
    let p = PathBuf::from(&sys).join("System32").join("curl.exe");
    if p.is_file() {
        p.to_string_lossy().to_string()
    } else {
        "curl".into()
    }
}

fn cfg_string(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"").replace('\n', " ")
}

fn temp_file(tag: &str) -> PathBuf {
    let n = SEQ.fetch_add(1, Ordering::Relaxed);
    std::env::temp_dir().join(format!("agentdash-rust-{}-{}-{}.tmp", tag, std::process::id(), n))
}

fn build_command(method: &str, url: &str, headers: &[(&str, &str)], timeout: u64,
                 out: &PathBuf, body: Option<&[u8]>) -> Option<(Command, String, Option<PathBuf>)> {
    let mut conf = format!("url = \"{}\"\n", cfg_string(url));
    for (k, v) in headers {
        conf.push_str(&format!("header = \"{}: {}\"\n", cfg_string(k), cfg_string(v)));
    }
    let mut cmd = Command::new(curl_bin());
    cmd.args(["-sS", "-L", "--max-redirs", "5", "--max-time",
              &timeout.to_string(), "-K", "-", "-o"]);
    cmd.arg(out);
    cmd.args(["-w", "%{http_code}"]);
    if method != "GET" {
        cmd.args(["-X", method]);
    }
    let bodyfile = if let Some(b) = body {
        let p = temp_file("reqbody");
        if fs::write(&p, b).is_err() {
            return None;
        }
        cmd.arg("--data-binary");
        cmd.arg(format!("@{}", p.to_string_lossy()));
        Some(p)
    } else {
        None
    };
    cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    Some((cmd, conf, bodyfile))
}

fn finish(mut cmd: Command, conf: String, bodyfile: Option<PathBuf>, out: &PathBuf,
          read_body: bool) -> Resp {
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => return Resp { code: 0, body: Vec::new(), err: format!("curl 启动失败: {}", e) },
    };
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(conf.as_bytes());
    }
    let wait = child.wait_with_output();
    if let Some(p) = bodyfile {
        let _ = fs::remove_file(p);
    }
    let o = match wait {
        Ok(o) => o,
        Err(e) => return Resp { code: 0, body: Vec::new(), err: format!("curl 执行失败: {}", e) },
    };
    let code = String::from_utf8_lossy(&o.stdout).trim().parse::<u16>().unwrap_or(0);
    let stderr = String::from_utf8_lossy(&o.stderr).trim().to_string();
    let body = if read_body {
        let b = fs::read(out).unwrap_or_default();
        let _ = fs::remove_file(out);
        b
    } else {
        // download() 的目标文件是交付物，绝不能在这里删掉（v018 闸门踩过）。
        Vec::new()
    };
    Resp { code, body, err: if code == 0 && !stderr.is_empty() { stderr } else { String::new() } }
}

/// 通用请求：返回状态码 + 响应体字节（二进制也能拿）；0 表示网络层失败。
pub fn request(method: &str, url: &str, headers: &[(&str, &str)], body: Option<&[u8]>,
               timeout: u64) -> Resp {
    let out = temp_file("httpout");
    let (cmd, conf, bodyfile) = match build_command(method, url, headers, timeout, &out, body) {
        Some(v) => v,
        None => return Resp { code: 0, body: Vec::new(), err: "写请求体失败".into() },
    };
    finish(cmd, conf, bodyfile, &out, true)
}

/// 直接下载到目标文件（更新包用），只回状态码和错误文本。
pub fn download(url: &str, headers: &[(&str, &str)], out: &PathBuf, timeout: u64)
    -> (u16, String) {
    let (cmd, conf, bodyfile) = match build_command("GET", url, headers, timeout, out, None) {
        Some(v) => v,
        None => return (0, "构造下载失败".into()),
    };
    let r = finish(cmd, conf, bodyfile, out, false);
    (r.code, r.err)
}

pub fn http_err(code: u16, err: &str) -> String {
    if code != 0 {
        format!("http {}", code)
    } else if err.is_empty() {
        "network".into()
    } else {
        err.to_string()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn config_escaping_is_curl_safe() {
        assert_eq!(cfg_string("a\"b\\c"), "a\\\"b\\\\c");
    }
}
