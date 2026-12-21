//! r0.24：/setup、/desktop、/homescreen 三个说明页。
//!
//! 不重写 Python 的页面模板：包里带 runtime/python + 原 dashboard 页面模块，
//! 这里只把当前语言、token、端口、网卡列表通过 stdin 交给 render_page.py，
//! 拿回 HTML。token 绝不写进命令行，也不写进日志；非本机且没带正确 ?k= 时
//! 调用方传空 token，页面只显示说明不显示凭证。

use std::env;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};

use crate::config;
use crate::http::Response;

fn python_path() -> Option<PathBuf> {
    if let Ok(p) = env::var("AGENTDASH_PYTHON") {
        let pb = PathBuf::from(&p);
        if pb.is_file() { return Some(pb); }
    }
    let p = config::repo_root().join("runtime").join("python").join("python.exe");
    if p.is_file() { Some(p) } else { None }
}

fn render_html(page: &str, lang: &str, token: &str, host: &str) -> Option<String> {
    let py = python_path()?;
    let script = config::dashboard_dir().join("render_page.py");
    if !script.is_file() { return None; }

    let info = crate::netinfo::info();
    // render_page.py 的 ips 契约是纯 IP 字符串数组（下标 0 = USB，其余 = WiFi），
    // 由它自己包装成 [名称, IP] 对；这里若传 [名称, IP] 二元组，/setup 会崩、
    // /desktop 的手机关联地址会变成 "http://['USB', '...']:端口/"。
    let ips: Vec<String> = info.order.iter()
        .map(|ip| crate::json::escape(ip))
        .collect();
    let req = format!(
        "{{\"page\":{},\"lang\":{},\"token\":{},\"port\":{},\"host\":{},\"ips\":[{}]}}",
        crate::json::escape(page),
        crate::json::escape(lang),
        crate::json::escape(token),
        config::port(),
        crate::json::escape(host),
        ips.join(","));

    // r0.33：Windows 下 Python 子进程 stdout 默认按系统 ANSI(GBK) 编码写出，
    // 而这里按 UTF-8 读回 → 说明页中文全变菱形问号（用户实测截图）。
    // 固定子进程 IO 为 UTF-8；token 仍只走 stdin，不进命令行 / 日志。
    let mut child = Command::new(py)
        .arg(&script)
        .current_dir(config::dashboard_dir())
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    if let Some(mut input) = child.stdin.take() {
        let _ = input.write_all(req.as_bytes());
    }
    let out = child.wait_with_output().ok()?;
    if !out.status.success() { return None; }
    let html = String::from_utf8_lossy(&out.stdout).to_string();
    if html.trim().is_empty() { None } else { Some(html) }
}

fn fallback(page: &str, token: &str) -> String {
    let dash = if token.is_empty() {
        "/".to_string()
    } else {
        format!("/?k={}", crate::json::escape(token))
    };
    format!(
        "<!DOCTYPE html><html lang=\"zh\"><meta charset=\"utf-8\">\
         <title>AgentDash</title><body style=\"font-family:Segoe UI,Microsoft YaHei,sans-serif;max-width:720px;margin:40px auto\">\
         <h1>AgentDash</h1><p>AgentDash Rust · {}</p>\
         <p><a href=\"{}\">Open dashboard / 打开看板</a></p>\
         <p><a href=\"/api/apk/download\">AgentDash.apk</a></p></body></html>",
        crate::json::escape(page),
        dash)
}

/// 三个页面都免 token 打开；调用方负责决定要不要把真 token 传进来。
pub fn response(page: &str, req: &crate::http::Request, token: &str) -> Response {
    let lang = req.query_param("lang")
        .map(|s| s.to_string())
        .unwrap_or_else(config::locale);
    let host = req.header("Host").unwrap_or("").to_string();
    let html = render_html(page, &lang, token, &host).unwrap_or_else(|| fallback(page, token));
    Response::bytes(200, "text/html; charset=utf-8", html.into_bytes())
}
